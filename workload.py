"""
Cliente: gera carga contínua de consultas (+ churn, dependendo do modo) sobre a
coleção, simulando um RAG em produção.

Três modos:

  control:    só consultas, ZERO churn. Linha de base — isola o que vem só de
              rodar consultas continuamente (sem update nenhum), pra depois
              comparar contra artificial/natural e atribuir a degradação ao
              churn especificamente, não a qualquer efeito de ficar rodando.
  artificial: churn agressivo em ciclo fixo — estressa deliberadamente o
              mecanismo de tombstone/segmento pra observar o pior caso.
  natural:    ciclo de vida mais realista — taxa de churn varia ao longo do
              tempo (proxy simples de workload shift).

CHURN REALISTA EM NÍVEL DE ARTIGO (não mais texto sintético):
Uma fração dos artigos (config.RESERVOIR_FRACTION) é embutida no ingest mas
mantida FORA do índice inicial — o "reservatório", salvo em config.RESERVOIR_FILE.
A cada ciclo de churn, o workload troca artigos: remove N artigos do corpus
ativo (todos os seus chunks) e insere N artigos do reservatório — o artigo
removido volta pro reservatório, podendo ser reinserido depois. O corpus
permanece 100% real e semântico a execução inteira, em vez de ser diluído por
texto sintético (o desenho anterior tinha meia-vida de chunk real de ~15min
sob churn agressivo — ver conversa). Vetores nunca são recomputados: o mesmo
texto sempre carrega o mesmo embedding, guardado desde o ingest.

Isso também elimina o antigo passo "scroll_candidates": como o workload já
mantém em memória qual artigo está ativo/no reservatório e quais point_ids
cada um tem no Qdrant no momento, não precisa mais perguntar ao Qdrant "quais
IDs existem" a cada ciclo — só na inicialização (ver load_state()).

Em todos os modos, cada consulta e cada operação de escrita do churn (delete,
insert) têm sua latência cronometrada e gravada em QUERY_LATENCY_CSV
(timestamp, mode, cycle, operation, query_id, n_items, latency_ms, success) —
dá pra calcular p50/p95/p99 e throughput depois, por operação e por janela de
tempo. "Eficiência de update" é uma das duas métricas centrais do artigo do
Xiao et al. (ao lado do crescimento de pontos inalcançáveis), por isso as
operações de escrita são cronometradas separadamente das consultas.

IMPORTANTE: as consultas usam um conjunto FIXO, gerado uma única vez no início
da execução e reutilizado em todos os ciclos — não são consultas novas e
aleatórias a cada rodada. Isso é proposital: tanto pra comparar a latência da
MESMA consulta ao longo do tempo (em vez de misturar consultas diferentes numa
mesma série), quanto porque a Fase 2 (knowledge drift) depende de perguntas
fixas cuja resposta correta muda com a atualização — já deixamos a estrutura
pronta pra isso. (Essas consultas ainda são texto sintético — ground truth
real de perguntas/respostas sobre os artigos é uma integração pendente,
separada desta mudança.)

Uso:
    python workload.py --mock --mode artificial --duration 300
"""
import argparse
import csv
import os
import pickle
import random
import time
import uuid
from collections import defaultdict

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


def load_state(client):
    """Reconstrói o estado de churn em memória: quais artigos estão ativos no
    Qdrant agora (fonte da verdade: um scroll único na inicialização, não a
    cada ciclo) e quais estão no reservatório (do arquivo salvo pelo ingest.py
    OU pela própria run() anterior — ver save_reservoir()). Cada chunk carrega
    seu texto e vetor já calculados — nunca recomputamos embedding de um
    artigo que já foi visto antes, só id novo ao reinserir."""
    reservoir = {}
    if os.path.exists(config.RESERVOIR_FILE):
        with open(config.RESERVOIR_FILE, "rb") as f:
            raw = pickle.load(f)
        for doc_id, chunks in raw.items():
            reservoir[doc_id] = [dict(c, point_id=None) for c in chunks]

    active = defaultdict(list)
    not_sentinel = Filter(must_not=[FieldCondition(key="sentinel", match=MatchValue(value=True))])
    next_offset = None
    while True:
        points, next_offset = retry_call(
            client.scroll, config.COLLECTION_NAME, limit=1000, offset=next_offset,
            scroll_filter=not_sentinel, with_payload=True, with_vectors=True,
            label="load_state.scroll",
        )
        for p in points:
            active[p.payload["doc_id"]].append({
                "chunk_id": p.payload["chunk_id"], "text": p.payload["text"],
                "source": p.payload["source"], "vector": p.vector, "point_id": p.id,
            })
        if next_offset is None:
            break

    # ATENÇÃO — desincronização entre reservoir.pkl e o Qdrant: se este processo
    # for reiniciado após uma interrupção (ex.: o PC desligar no meio de uma
    # execução), reservoir.pkl pode listar como "reservatório" um artigo que na
    # verdade já foi admitido pra dentro do índice numa execução anterior deste
    # mesmo workload.py — o scroll acima é a fonte da verdade sobre o que está
    # de fato ativo, então removemos do reservatório carregado qualquer doc_id
    # que já apareça como ativo, evitando reinserir conteúdo duplicado.
    dup = set(reservoir) & set(active)
    if dup:
        print(f"[workload] AVISO: {len(dup)} artigo(s) apareciam tanto no reservatório salvo "
              f"quanto já ativos no Qdrant (provável retomada após interrupção) — "
              f"removendo do reservatório pra não duplicar.")
        for doc_id in dup:
            del reservoir[doc_id]

    return {"active": dict(active), "reservoir": reservoir}


def save_reservoir(state):
    """Persiste o reservatório atual em disco, sobrescrevendo o que o
    ingest.py salvou originalmente. Chamado a cada ciclo — se o processo for
    interrompido e reiniciado, load_state() vai ler o estado correto mais
    recente, não o estado original do ingest."""
    to_save = {
        doc_id: [{"chunk_id": c["chunk_id"], "text": c["text"], "source": c["source"], "vector": c["vector"]}
                  for c in chunks]
        for doc_id, chunks in state["reservoir"].items()
    }
    tmp_path = config.RESERVOIR_FILE + ".tmp"
    with open(tmp_path, "wb") as f:
        pickle.dump(to_save, f)
    os.replace(tmp_path, config.RESERVOIR_FILE)  # troca atômica, evita arquivo truncado se cair no meio


def _stochastic_round(x: float) -> int:
    """Arredonda x pra baixo ou pra cima com probabilidade igual à parte
    fracionária — ex.: 1,7 vira 2 em 70% das vezes, 1 nos outros 30%. Sem
    isso, int() sempre trunca pra baixo, e com uma base pequena (1 artigo)
    qualquer fator abaixo de 2,0 fica sempre igual a 1 — a variação do modo
    natural desaparecia sob a base de artigo, mesmo existindo no cálculo do
    fator (foi exatamente esse bug que ficou visível na prática)."""
    base = int(x)
    return base + (1 if random.random() < (x - base) else 0)


def churn_cycle(state, client, mode: str, cycle_idx: int, latency_writer):
    if mode == "control":
        return {"deleted": 0, "inserted": 0, "docs_deleted": 0, "docs_inserted": 0}

    n_delete = config.CHURN_DELETE_PER_CYCLE
    n_insert = config.CHURN_INSERT_PER_CYCLE

    if mode == "natural":
        # taxa de churn oscila ao longo do tempo (proxy simples de workload
        # shift) — cresce e some a cada janela de 20 ciclos. Amplitude maior
        # que antes (ver config.NATURAL_CHURN_AMPLITUDE): com base de 1
        # artigo/ciclo, uma amplitude pequena não gera variação visível.
        factor = 1.0 + config.NATURAL_CHURN_AMPLITUDE * 0.5 * (1 + random.random()) * (cycle_idx % 20) / 20
        n_delete = max(1, _stochastic_round(n_delete * factor))
        n_insert = max(1, _stochastic_round(n_insert * factor))

    active_ids = list(state["active"].keys())
    reservoir_ids = list(state["reservoir"].keys())
    to_evict = random.sample(active_ids, min(n_delete, len(active_ids))) if active_ids else []
    to_admit = random.sample(reservoir_ids, min(n_insert, len(reservoir_ids))) if reservoir_ids else []

    # --- delete: remove artigos inteiros do corpus ativo, volta pro reservatório ---
    point_ids_to_delete = [c["point_id"] for doc_id in to_evict for c in state["active"][doc_id]]
    n_deleted = 0
    if point_ids_to_delete:
        try:
            t0 = time.perf_counter()
            retry_call(client.delete, config.COLLECTION_NAME,
                       points_selector=point_ids_to_delete, label="delete")
            _log_latency(latency_writer, mode, cycle_idx, "delete",
                         (time.perf_counter() - t0) * 1000, n_items=len(point_ids_to_delete))
            n_deleted = len(point_ids_to_delete)
        except CallFailed:
            _log_latency(latency_writer, mode, cycle_idx, "delete", None,
                         n_items=len(point_ids_to_delete), success=False)
    for doc_id in to_evict:
        chunks = state["active"].pop(doc_id)
        for c in chunks:
            c["point_id"] = None
        state["reservoir"][doc_id] = chunks

    # --- insert: admite artigos do reservatório, vetores reaproveitados do ingest ---
    points = []
    for doc_id in to_admit:
        for c in state["reservoir"][doc_id]:
            pid = str(uuid.uuid4())
            c["point_id"] = pid
            points.append(PointStruct(
                id=pid, vector=c["vector"],
                payload={"doc_id": doc_id, "chunk_id": c["chunk_id"], "source": c["source"],
                         "text": c["text"], "inserted_at": time.time(), "sentinel": False},
            ))
    n_inserted = 0
    if points:
        try:
            t0 = time.perf_counter()
            retry_call(client.upsert, config.COLLECTION_NAME, points=points, wait=True, label="insert")
            _log_latency(latency_writer, mode, cycle_idx, "insert",
                         (time.perf_counter() - t0) * 1000, n_items=len(points))
            n_inserted = len(points)
        except CallFailed:
            _log_latency(latency_writer, mode, cycle_idx, "insert", None,
                         n_items=len(points), success=False)
    for doc_id in to_admit:
        state["active"][doc_id] = state["reservoir"].pop(doc_id)

    return {"deleted": n_deleted, "inserted": n_inserted,
            "docs_deleted": len(to_evict), "docs_inserted": len(to_admit)}


def run(mode: str, duration_seconds: float, use_mock: bool, latency_csv: str):
    client = get_client()
    embedder = get_embedder(use_mock=use_mock)
    fixed_queries = build_fixed_query_set(embedder)
    state = load_state(client)
    lat_file, lat_writer = _init_latency_csv(latency_csv)
    start = time.time()
    cycle_idx = 0
    print(f"[workload] iniciando modo='{mode}' por {duration_seconds}s "
          f"com {len(fixed_queries)} consultas fixas")
    print(f"[workload] estado inicial: {len(state['active'])} artigos ativos, "
          f"{len(state['reservoir'])} artigos no reservatório")
    try:
        while time.time() - start < duration_seconds:
            run_queries(client, fixed_queries, lat_writer, mode, cycle_idx)
            lat_file.flush()
            stats = churn_cycle(state, client, mode, cycle_idx, lat_writer)
            lat_file.flush()
            if mode != "control":
                save_reservoir(state)
            print(f"[workload] ciclo {cycle_idx}: +{stats['docs_inserted']} artigo(s) "
                  f"({stats['inserted']} chunks) -{stats['docs_deleted']} artigo(s) "
                  f"({stats['deleted']} chunks)")
            cycle_idx += 1
            time.sleep(config.CYCLE_INTERVAL_SECONDS)
    finally:
        lat_file.close()
    print(f"[workload] finalizado. estado final: {len(state['active'])} artigos ativos, "
          f"{len(state['reservoir'])} artigos no reservatório.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--mode", choices=["control", "artificial", "natural"], default="artificial")
    parser.add_argument("--duration", type=float, default=120.0, help="duração em segundos")
    parser.add_argument("--latency-out", default=config.QUERY_LATENCY_CSV)
    args = parser.parse_args()
    run(args.mode, args.duration, args.mock, args.latency_out)
