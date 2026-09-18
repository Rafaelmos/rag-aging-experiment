"""
Cliente: gera carga contínua de consultas (+ churn, dependendo do modo) sobre a
coleção, simulando um RAG em produção.

Três modos:

  control:    só consultas, ZERO churn. Linha de base — isola o que vem só de
              rodar consultas continuamente (sem update nenhum), pra depois
              comparar contra artificial/natural e atribuir a degradação ao
              churn especificamente, não a qualquer efeito de ficar rodando.
  artificial: churn agressivo e sintético em ciclo fixo — estressa deliberadamente
              o mecanismo de tombstone/segmento pra observar o pior caso.
  natural:    ciclo de vida mais realista — taxa de churn varia ao longo do tempo,
              update = delete+insert do mesmo doc_id lógico (nova "versão").

Em todos os modos, cada consulta e cada operação de escrita do churn (busca de
candidatos, delete, insert) têm sua latência cronometrada e gravada em
QUERY_LATENCY_CSV (timestamp, mode, cycle, operation, query_id, n_items,
latency_ms) — dá pra calcular p50/p95/p99 e throughput depois, por operação e
por janela de tempo. "Eficiência de update" é uma das duas métricas centrais
do artigo do Xiao et al. (ao lado do crescimento de pontos inalcançáveis), por
isso as operações de escrita são cronometradas separadamente das consultas.

IMPORTANTE — nem toda operação registrada é "custo de update" no mesmo sentido:
  - `delete` e `insert`: métricas PRIMÁRIAS — são as chamadas que de fato alteram
    a coleção/o índice HNSW. É o que corresponde ao "update time" do Xiao et al.
  - `scroll_candidates`: métrica AUXILIAR — é o custo de ESTE workload decidir
    quais IDs deletar (uma escolha de implementação nossa, não uma operação de
    manutenção do HNSW). Útil pra saber se a seleção de candidatos fica mais cara
    com o tempo, mas não some ela com delete/insert achando que é "tempo de update
    do HNSW" — não é a mesma coisa.
  Se quiser um "custo total do ciclo de churn" agregado, é uma soma trivial em
  cima do CSV (groupby cycle, somar latency_ms das três operações) — não
  precisa de instrumentação nova pra isso, fica pra fase de análise.

IMPORTANTE: as consultas usam um conjunto FIXO, gerado uma única vez no início
da execução e reutilizado em todos os ciclos — não são consultas novas e
aleatórias a cada rodada. Isso é proposital: tanto pra comparar a latência da
MESMA consulta ao longo do tempo (em vez de misturar consultas diferentes numa
mesma série), quanto porque a Fase 2 (knowledge drift) depende de perguntas
fixas cuja resposta correta muda com a atualização — já deixamos a estrutura
pronta pra isso.

Uso:
    python workload.py --mock --mode artificial --duration 300
"""
import argparse
import csv
import os
import random
import time
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct, Filter, FieldCondition, MatchValue

import config
from embeddings import get_embedder
from resilience import retry_call, CallFailed


def get_client() -> QdrantClient:
    return QdrantClient(host=config.QDRANT_HOST, port=config.QDRANT_PORT,
                         timeout=config.QDRANT_CLIENT_TIMEOUT_SECONDS)


def random_text(n_words: int = 50) -> str:
    vocab = ["dado", "modelo", "índice", "consulta", "sistema", "vetor", "grafo",
             "memória", "latência", "throughput", "segmento", "tombstone", "aging"]
    return " ".join(random.choice(vocab) for _ in range(n_words))


def build_fixed_query_set(embedder, n: int = config.QUERY_BATCH_SIZE):
    """Gera N consultas uma única vez (texto + embedding) para reuso em todos
    os ciclos da execução — ver nota no topo do arquivo."""
    texts = [random_text() for _ in range(n)]
    vectors = embedder.encode(texts)
    return [{"query_id": i, "text": t, "vector": v} for i, (t, v) in enumerate(zip(texts, vectors))]


def _init_latency_csv(path: str):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    write_header = not os.path.exists(path)
    f = open(path, "a", newline="")
    writer = csv.DictWriter(f, fieldnames=[
        "timestamp", "mode", "cycle", "operation", "query_id", "n_items", "latency_ms", "success",
    ])
    if write_header:
        writer.writeheader()
    return f, writer


def _log_latency(writer, mode, cycle_idx, operation, latency_ms, query_id=None, n_items=1, success=True):
    writer.writerow({
        "timestamp": time.time(), "mode": mode, "cycle": cycle_idx,
        "operation": operation, "query_id": query_id, "n_items": n_items,
        "latency_ms": round(latency_ms, 3) if latency_ms is not None else None,
        "success": success,
    })


def run_queries(client, fixed_queries, latency_writer, mode: str, cycle_idx: int, k=5):
    for q in fixed_queries:
        t0 = time.perf_counter()
        try:
            retry_call(client.query_points, config.COLLECTION_NAME, query=q["vector"], limit=k,
                       label=f"query[{q['query_id']}]")
            latency_ms = (time.perf_counter() - t0) * 1000
            _log_latency(latency_writer, mode, cycle_idx, "query", latency_ms, query_id=q["query_id"])
        except CallFailed:
            # falhou mesmo após os retries — registra o erro e segue pro
            # próximo, não derruba a execução inteira por causa de 1 consulta.
            _log_latency(latency_writer, mode, cycle_idx, "query", None,
                         query_id=q["query_id"], success=False)


def get_deletable_ids(client, limit=10000):
    """Como get_all_ids, mas exclui pontos marcados como sentinela — eles nunca
    podem ser escolhidos pro churn (ver config.SENTINEL_FRACTION)."""
    ids = []
    next_offset = None
    not_sentinel = Filter(must_not=[FieldCondition(key="sentinel", match=MatchValue(value=True))])
    while True:
        points, next_offset = retry_call(
            client.scroll, config.COLLECTION_NAME, limit=1000, offset=next_offset,
            scroll_filter=not_sentinel, with_payload=False, with_vectors=False,
            label="get_deletable_ids.scroll",
        )
        ids.extend([p.id for p in points])
        if next_offset is None or len(ids) >= limit:
            break
    return ids


def churn_cycle(client, embedder, mode: str, cycle_idx: int, latency_writer):
    if mode == "control":
        # execução de controle: nenhuma escrita, só existe pra ter a mesma
        # estrutura de retorno que os outros modos.
        return {"deleted": 0, "inserted": 0}

    n_insert = config.CHURN_INSERT_PER_CYCLE
    n_delete = config.CHURN_DELETE_PER_CYCLE

    if mode == "natural":
        # taxa de churn varia ao longo do tempo (proxy simples de workload shift)
        factor = 1.0 + 0.5 * (1 + random.random()) * (cycle_idx % 20) / 20
        n_insert = max(1, int(n_insert * factor))
        n_delete = max(1, int(n_delete * factor))

    # --- delete (ou update = delete+insert do "mesmo" doc) ---
    # nunca deleta sentinelas — elas ficam intactas do início ao fim, servindo
    # de referência pro teste de auto-alcançabilidade no collector.py.
    try:
        t0 = time.perf_counter()
        existing_ids = get_deletable_ids(client, limit=5000)
        _log_latency(latency_writer, mode, cycle_idx, "scroll_candidates",
                     (time.perf_counter() - t0) * 1000, n_items=len(existing_ids))
    except CallFailed:
        _log_latency(latency_writer, mode, cycle_idx, "scroll_candidates", None, n_items=0, success=False)
        existing_ids = []

    to_delete = random.sample(existing_ids, min(n_delete, len(existing_ids))) if existing_ids else []
    n_deleted = 0
    if to_delete:
        try:
            t0 = time.perf_counter()
            retry_call(client.delete, config.COLLECTION_NAME, points_selector=to_delete, label="delete")
            _log_latency(latency_writer, mode, cycle_idx, "delete",
                         (time.perf_counter() - t0) * 1000, n_items=len(to_delete))
            n_deleted = len(to_delete)
        except CallFailed:
            _log_latency(latency_writer, mode, cycle_idx, "delete", None, n_items=len(to_delete), success=False)

    # --- insert (documentos "novos", entrando no corpus) ---
    texts = [random_text() for _ in range(n_insert)]
    vectors = embedder.encode(texts)
    points = [
        PointStruct(
            id=str(uuid.uuid4()),
            vector=v,
            payload={"doc_id": f"synthetic_{cycle_idx}_{i}", "chunk_id": 0,
                     "source": "workload", "text": t, "inserted_at": time.time(),
                     "sentinel": False},
        )
        for i, (t, v) in enumerate(zip(texts, vectors))
    ]
    n_inserted = 0
    try:
        t0 = time.perf_counter()
        retry_call(client.upsert, config.COLLECTION_NAME, points=points, wait=True, label="insert")
        _log_latency(latency_writer, mode, cycle_idx, "insert",
                     (time.perf_counter() - t0) * 1000, n_items=len(points))
        n_inserted = len(points)
    except CallFailed:
        _log_latency(latency_writer, mode, cycle_idx, "insert", None, n_items=len(points), success=False)

    return {"deleted": n_deleted, "inserted": n_inserted}


def run(mode: str, duration_seconds: float, use_mock: bool, latency_csv: str):
    client = get_client()
    embedder = get_embedder(use_mock=use_mock)
    fixed_queries = build_fixed_query_set(embedder)
    lat_file, lat_writer = _init_latency_csv(latency_csv)
    start = time.time()
    cycle_idx = 0
    print(f"[workload] iniciando modo='{mode}' por {duration_seconds}s "
          f"com {len(fixed_queries)} consultas fixas")
    try:
        while time.time() - start < duration_seconds:
            run_queries(client, fixed_queries, lat_writer, mode, cycle_idx)
            lat_file.flush()
            stats = churn_cycle(client, embedder, mode, cycle_idx, lat_writer)
            lat_file.flush()
            print(f"[workload] ciclo {cycle_idx}: +{stats['inserted']} -{stats['deleted']}")
            cycle_idx += 1
            time.sleep(config.CYCLE_INTERVAL_SECONDS)
    finally:
        lat_file.close()
    print("[workload] finalizado.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--mode", choices=["control", "artificial", "natural"], default="artificial")
    parser.add_argument("--duration", type=float, default=120.0, help="duração em segundos")
    parser.add_argument("--latency-out", default=config.QUERY_LATENCY_CSV)
    args = parser.parse_args()
    run(args.mode, args.duration, args.mock, args.latency_out)
