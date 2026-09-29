"""
Gerador de carga: executa um dos quatro cenários experimentais (ver scenarios.py).

    C0 — c0_idle          sem consultas, sem atualizações
    C1 — c1_stable        consultas fixas, sem atualizações
    C2 — c2_steady_churn  consultas fixas + churn regular (k docs/ciclo)
    C3 — c3_bursty_churn  consultas fixas + churn em rajada (mesma média de C2)

CHURN EM NÍVEL DE ARTIGO, COM CORPUS 100% REAL:
Uma fração dos artigos (config.RESERVOIR_FRACTION) é embutida no ingest mas
mantida FORA do índice inicial — o "reservatório", salvo em
config.RESERVOIR_FILE. Em C2/C3, cada ciclo de churn troca artigos inteiros:
remove N artigos do corpus ativo (todos os seus chunks) e admite N artigos do
reservatório; o artigo removido volta ao reservatório e pode ser readmitido
depois. O corpus permanece real e semântico a execução inteira, em vez de ser
diluído por texto sintético.

Vetores nunca são recomputados: o mesmo texto sempre carrega o mesmo embedding,
guardado desde o ingest. Só o point_id muda ao reinserir — é exatamente o par
delete+insert que se quer estressar no índice HNSW.

O que é registrado em QUERY_LATENCY_CSV:
    timestamp, scenario, cycle, operation, query_id, n_items, latency_ms, success
com operation ∈ {query, delete, insert}. `delete` e `insert` são as métricas
PRIMÁRIAS de custo de atualização (o "update time" de Xiao et al.); `n_items`
é o número de CHUNKS envolvidos, necessário para normalizar latência por item
quando o tamanho do lote varia (C3).

Uso:
    python workload.py --scenario c2_steady_churn --duration 86400
    python workload.py --scenario c0_idle --duration 86400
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
from qdrant_client.models import (PointStruct, Filter, FieldCondition, MatchValue,
                                  SearchParams)

import config
import run_metadata
import scenarios
from embeddings import get_embedder
from queryset import build_query_set
from resilience import retry_call, CallFailed


def get_client() -> QdrantClient:
    return QdrantClient(host=config.QDRANT_HOST, port=config.QDRANT_PORT,
                        timeout=config.QDRANT_CLIENT_TIMEOUT_SECONDS)


def _init_latency_csv(path: str):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    write_header = not os.path.exists(path)
    f = open(path, "a", newline="")
    writer = csv.DictWriter(f, fieldnames=[
        "timestamp", "scenario", "cycle", "operation", "query_id",
        "n_items", "latency_ms", "success",
    ])
    if write_header:
        writer.writeheader()
    return f, writer


def _log_latency(writer, scenario, cycle_idx, operation, latency_ms,
                 query_id=None, n_items=1, success=True):
    writer.writerow({
        "timestamp": time.time(), "scenario": scenario, "cycle": cycle_idx,
        "operation": operation, "query_id": query_id, "n_items": n_items,
        "latency_ms": round(latency_ms, 3) if latency_ms is not None else None,
        "success": success,
    })


def run_queries(client, fixed_queries, latency_writer, scenario: str, cycle_idx: int, k=5):
    for q in fixed_queries:
        t0 = time.perf_counter()
        try:
            # ef explícito: sem ele o Qdrant usa um ef muito maior que k, que
            # mascara dano no grafo e não corresponde a um ponto de operação
            # realista de produção. Mesmo valor usado pelo recall_at_k.
            retry_call(client.query_points, config.COLLECTION_NAME, query=q["vector"],
                       limit=k,
                       search_params=SearchParams(exact=False,
                                                  hnsw_ef=config.SEARCH_HNSW_EF),
                       label=f"query[{q['query_id']}]")
            latency_ms = (time.perf_counter() - t0) * 1000
            _log_latency(latency_writer, scenario, cycle_idx, "query", latency_ms,
                         query_id=q["query_id"])
        except CallFailed:
            # falhou mesmo após os retries — registra e segue para a próxima,
            # não derruba uma execução de 24h por causa de uma consulta.
            _log_latency(latency_writer, scenario, cycle_idx, "query", None,
                         query_id=q["query_id"], success=False)


def load_state(client):
    """Reconstrói o estado de churn em memória: quais artigos estão ativos no
    Qdrant agora (fonte da verdade: um scroll único na inicialização, não a
    cada ciclo) e quais estão no reservatório (do arquivo salvo pelo ingest.py
    ou por uma execução anterior — ver save_reservoir())."""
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

    # Desincronização entre reservoir.pkl e o Qdrant: se este processo for
    # reiniciado após uma interrupção, o arquivo pode listar como "reservatório"
    # um artigo que já foi admitido ao índice. O scroll acima é a fonte da
    # verdade, então removemos do reservatório o que já está ativo.
    dup = set(reservoir) & set(active)
    if dup:
        print(f"[workload] WARNING: {len(dup)} article(s) appeared both in the saved reservoir "
              f"and already active in Qdrant (likely a resume after interruption) - "
              f"removing them from the reservoir to avoid duplication.")
        for doc_id in dup:
            del reservoir[doc_id]

    return {"active": dict(active), "reservoir": reservoir}


def save_reservoir(state):
    """Persiste o reservatório a cada ciclo (escrita atômica), para que uma
    retomada após interrupção leia o estado correto, e não o estado do ingest."""
    to_save = {
        doc_id: [{"chunk_id": c["chunk_id"], "text": c["text"],
                  "source": c["source"], "vector": c["vector"]} for c in chunks]
        for doc_id, chunks in state["reservoir"].items()
    }
    tmp_path = config.RESERVOIR_FILE + ".tmp"
    with open(tmp_path, "wb") as f:
        pickle.dump(to_save, f)
    os.replace(tmp_path, config.RESERVOIR_FILE)


def churn_cycle(state, client, policy, cycle_idx: int, latency_writer, rng):
    """Troca `policy.docs_for_cycle(cycle_idx)` artigos entre o índice e o
    reservatório. Retorna contagens de artigos e de chunks efetivamente movidos."""
    scenario = policy.scenario
    n_docs = policy.docs_for_cycle(cycle_idx)
    if n_docs <= 0:
        # ciclo ocioso — legítimo em C3, onde o padrão de rajada tem vales.
        return {"deleted": 0, "inserted": 0, "docs_deleted": 0, "docs_inserted": 0,
                "docs_planned": 0, "truncated": 0}

    active_ids = list(state["active"].keys())
    reservoir_ids = list(state["reservoir"].keys())
    to_evict = rng.sample(active_ids, min(n_docs, len(active_ids))) if active_ids else []
    to_admit = rng.sample(reservoir_ids, min(n_docs, len(reservoir_ids))) if reservoir_ids else []

    # Truncamento silencioso destruiria a comparabilidade entre C2 e C3: se o
    # reservatório não tem artigos suficientes para uma rajada, C3 acaba
    # executando MENOS churn total que C2 e a diferença entre os cenários
    # deixa de ser só a distribuição temporal. Contabilizamos para que isso
    # apareça no log e nos metadados, em vez de passar despercebido.
    truncated = max(0, n_docs - len(to_admit)) + max(0, n_docs - len(to_evict))
    if truncated:
        print(f"[workload] WARNING cycle {cycle_idx}: batch truncated "
              f"(requested {n_docs} doc(s), available {len(to_admit)} in reservoir / "
              f"{len(to_evict)} active). Churn volume below plan.")

    # --- delete: remove artigos inteiros do índice; voltam ao reservatório ---
    point_ids_to_delete = [c["point_id"] for doc_id in to_evict for c in state["active"][doc_id]]
    n_deleted = 0
    if point_ids_to_delete:
        try:
            t0 = time.perf_counter()
            retry_call(client.delete, config.COLLECTION_NAME,
                       points_selector=point_ids_to_delete, label="delete")
            _log_latency(latency_writer, scenario, cycle_idx, "delete",
                         (time.perf_counter() - t0) * 1000, n_items=len(point_ids_to_delete))
            n_deleted = len(point_ids_to_delete)
        except CallFailed:
            _log_latency(latency_writer, scenario, cycle_idx, "delete", None,
                         n_items=len(point_ids_to_delete), success=False)
    for doc_id in to_evict:
        chunks = state["active"].pop(doc_id)
        for c in chunks:
            c["point_id"] = None
        state["reservoir"][doc_id] = chunks

    # --- insert: admite artigos do reservatório, reaproveitando os vetores ---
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
            retry_call(client.upsert, config.COLLECTION_NAME, points=points,
                       wait=True, label="insert")
            _log_latency(latency_writer, scenario, cycle_idx, "insert",
                         (time.perf_counter() - t0) * 1000, n_items=len(points))
            n_inserted = len(points)
        except CallFailed:
            _log_latency(latency_writer, scenario, cycle_idx, "insert", None,
                         n_items=len(points), success=False)
    for doc_id in to_admit:
        state["active"][doc_id] = state["reservoir"].pop(doc_id)

    return {"deleted": n_deleted, "inserted": n_inserted,
            "docs_deleted": len(to_evict), "docs_inserted": len(to_admit),
            "docs_planned": n_docs, "truncated": truncated}


def run(scenario: str, duration_seconds: float, use_mock: bool, latency_csv: str):
    scenario = scenarios.resolve_scenario(scenario)
    policy = scenarios.ChurnPolicy(scenario, config.CHURN_DOCS_PER_CYCLE,
                                   config.CHURN_BURST_PATTERN)
    rng = random.Random(config.CHURN_RANDOM_SEED)

    client = get_client()
    meta_path = run_metadata.write(run_metadata.collect(
        scenario, "workload", duration_seconds, client,
        extra={"latency_csv": latency_csv, "use_mock": use_mock}))

    print(f"[workload] {policy.describe()}")
    print(f"[workload] duration: {duration_seconds}s | metadata: {meta_path}")

    fixed_queries = []
    state = {"active": {}, "reservoir": {}}
    if policy.does_queries:
        embedder = get_embedder(use_mock=use_mock)
        fixed_queries = build_query_set(embedder, config.QUERY_BATCH_SIZE)
        print(f"[workload] {len(fixed_queries)} fixed domain queries loaded")
    if policy.does_churn:
        state = load_state(client)
        print(f"[workload] initial state: {len(state['active'])} active articles, "
              f"{len(state['reservoir'])} in reservoir")
        # O reservatório precisa comportar o maior lote do cenário; senão as
        # rajadas de C3 são truncadas e o volume total deixa de bater com C2.
        max_batch = (max(config.CHURN_BURST_PATTERN) if policy.scenario == scenarios.C3_BURSTY
                     else config.CHURN_DOCS_PER_CYCLE)
        if len(state["reservoir"]) < max_batch:
            print(f"[workload] WARNING: reservoir holds {len(state['reservoir'])} article(s), "
                  f"but the largest batch in this scenario is {max_batch}. Batches will be "
                  f"truncated and total churn volume will fall below plan - increase "
                  f"RESERVOIR_FRACTION or use a larger corpus before a valid run.")

    lat_file, lat_writer = _init_latency_csv(latency_csv)
    start = time.time()
    cycle_idx = 0
    total_docs_churned = 0
    total_docs_planned = 0
    total_truncated = 0
    try:
        while time.time() - start < duration_seconds:
            if policy.does_queries:
                run_queries(client, fixed_queries, lat_writer, scenario, cycle_idx)
                lat_file.flush()
            if policy.does_churn:
                stats = churn_cycle(state, client, policy, cycle_idx, lat_writer, rng)
                lat_file.flush()
                save_reservoir(state)
                total_docs_churned += stats["docs_inserted"]
                total_docs_planned += stats["docs_planned"]
                total_truncated += stats["truncated"]
                print(f"[workload] cycle {cycle_idx}: +{stats['docs_inserted']} article(s) "
                      f"({stats['inserted']} chunks) -{stats['docs_deleted']} article(s) "
                      f"({stats['deleted']} chunks)")
            elif policy.does_queries:
                print(f"[workload] cycle {cycle_idx}: {len(fixed_queries)} queries, no churn")
            cycle_idx += 1
            time.sleep(config.CYCLE_INTERVAL_SECONDS)
    finally:
        lat_file.close()
        run_metadata.finalize(meta_path, cycles_executed=cycle_idx,
                              total_docs_churned=total_docs_churned,
                              total_docs_planned=total_docs_planned,
                              truncated_batches=total_truncated,
                              actual_duration_seconds=round(time.time() - start, 1))

    print(f"[workload] finished: {cycle_idx} cycles, {total_docs_churned} article(s) churned"
          f"{f' (planned: {total_docs_planned})' if policy.does_churn else ''}.")
    if total_truncated:
        print(f"[workload] WARNING: {total_truncated} batch(es) truncated due to an "
              f"insufficient reservoir - churn volume does not match the plan, which "
              f"compromises the C2 vs C3 comparison. Review RESERVOIR_FRACTION before "
              f"using this data.")
    if policy.does_churn:
        print(f"[workload] final state: {len(state['active'])} active articles, "
              f"{len(state['reservoir'])} in reservoir.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Gerador de carga dos cenários C0..C3 de software aging em RAG.")
    parser.add_argument("--mock", action="store_true",
                        help="embedding mock (offline), só para validar a mecânica")
    parser.add_argument("--scenario", "--mode", dest="scenario",
                        default=scenarios.C2_STEADY,
                        help=f"cenário: {', '.join(scenarios.ALL_SCENARIOS)} "
                             f"(aliases do v5 aceitos com aviso)")
    parser.add_argument("--duration", type=float, default=120.0, help="duração em segundos")
    parser.add_argument("--latency-out", default=config.QUERY_LATENCY_CSV)
    args = parser.parse_args()
    run(args.scenario, args.duration, args.mock, args.latency_out)
