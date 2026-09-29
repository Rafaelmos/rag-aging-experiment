"""
Coletor de telemetria: polling periódico, gravando série temporal em CSV.

Quatro frentes, coletadas juntas a cada rodada:

  - sistema: RSS do processo Qdrant, CPU%, memória do host, uso de disco da
    pasta de storage (esta última com cadência própria, ver nota no fim).

  - índice: points_count, indexed_vectors_count, indexed_vector_excess,
    segments_count, status, optimizer_status.
    `indexed_vector_excess = indexed_vectors_count - points_count` é gravado
    como coluna própria porque foi o sinal mais limpo das execuções de 6h
    (zero e constante sem churn; crescente e persistente sob churn).

    VALIDADO EMPIRICAMENTE (smoke test de 2026-09-19, C2, 54 polls): o excess
    foi comparado poll a poll com `num_deleted_vectors` somado por segmento,
    lido do /telemetry. Pearson r = 0,9976; valores IDÊNTICOS em 38 dos 54
    polls (70%); ajuste sem intercepto deleted = 1,0149 x excess. As diferenças
    residuais (mediana 0, máximo +53, quase sempre positivas) são defasagem de
    amostragem: get_collection e /telemetry são chamadas HTTP separadas e o
    churn continua entre elas — ~28 vetores por ciclo de 2s, que é exatamente
    a ordem de grandeza observada.

    Ou seja: o excess NÃO é apenas um indicador operacional plausível, é a
    contagem de vetores deletados ainda residentes nos segmentos. E, como é
    derivado da API PÚBLICA, dá o mesmo sinal sem depender do /telemetry, que
    não é uma API estável entre versões do Qdrant.

  - qualidade da recuperação: recall@k comparando busca exata (exact=True) com
    aproximada (HNSW), usando o próprio Qdrant como ground truth.

  - sentinel_retrieval_failure_rate: PROXY COMPORTAMENTAL do "unreachable
    points phenomenon" de Xiao et al. (arXiv:2407.07871). No artigo, o ponto
    inalcançável é definido estruturalmente (in-degree zero em todas as camadas
    do grafo, verificado por acesso direto ao HNSW). Aqui não há acesso ao
    grafo interno do Qdrant: medimos se uma sentinela (artigo nunca tocado pelo
    churn) deixa de se auto-encontrar no top-1 de uma busca aproximada pelo
    próprio vetor. É relacionado, não idêntico — manter a distinção no texto.

MUDANÇA DO v6 — recall medido com consultas de domínio:
No v5 o recall usava texto sintético aleatório (vocabulário de 13 palavras em
português) contra um corpus de artigos científicos em inglês. Um embedding de
texto aleatório cai numa região arbitrária do espaço vetorial, e o top-k
devolvido é praticamente insensível ao estado do índice — o que ajuda a
explicar o recall saturado em 1,0 por horas. Agora as consultas vêm de
data/queries.json (as mesmas famílias usadas pelo workload), e são
RECALL_QUERY_COUNT por checagem em vez de 5.

ALINHAMENTO COM query_latency.csv:
Este processo roda independente do workload, com intervalo próprio. Por isso
grava `poll_idx` (contagem própria) e NÃO um "cycle" — não haveria
correspondência real com o cycle do workload. A junção correta entre os dois
CSVs é por `timestamp`, via pandas.merge_asof(..., direction="nearest").

Uso:
    python collector.py --scenario c2_steady_churn --duration 86400 \
        --qdrant-storage-dir "$HOME/servicos/qdrant-aging/storage"
"""
import argparse
import csv
import os
import random
import time
from pathlib import Path

import psutil
from qdrant_client import QdrantClient
from qdrant_client.models import SearchParams, Filter, FieldCondition, MatchValue

import config
import container_stats
import qdrant_telemetry
import run_metadata
import scenarios
from embeddings import get_embedder
from queryset import build_query_set
from resilience import retry_call, CallFailed


def get_client() -> QdrantClient:
    return QdrantClient(host=config.QDRANT_HOST, port=config.QDRANT_PORT,
                        timeout=config.QDRANT_CLIENT_TIMEOUT_SECONDS)


def dir_size_bytes(path: str) -> int:
    """Soma o tamanho dos arquivos da pasta de storage.

    A pasta está sendo escrita ativamente pelo Qdrant (o otimizador cria e
    apaga arquivos temporários de segmento o tempo todo), então um arquivo
    pode sumir entre o rglob() e o stat() — caso ignorado silenciosamente.
    """
    p = Path(path)
    if not p.exists():
        return 0
    total = 0
    for f in p.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except (FileNotFoundError, OSError):
            continue
    return total


def find_qdrant_process():
    for proc in psutil.process_iter(["name", "memory_info"]):
        if "qdrant" in (proc.info["name"] or "").lower():
            return proc
    return None


EF_LADDER = sorted(set(config.RECALL_EF_LADDER) | {config.SEARCH_HNSW_EF})
RECALL_EF_FIELDS = [f"recall_ef_{ef}" for ef in EF_LADDER]


def measure_recall(client, recall_queries, k=config.RECALL_K):
    """recall@k por ponto de operação: {ef: sobreposição média exato vs. aproximado}.

    A busca exata é feita UMA vez por consulta e serve de ground truth para
    todos os ef — além de economizar chamadas, garante que os ef sejam
    comparados contra exatamente o mesmo conjunto verdadeiro.

    POR QUE VÁRIOS ef: com ef muito maior que k a busca varre grafo suficiente
    para achar os vizinhos certos mesmo com o índice degradado, e o recall fica
    saturado em 1,0 (observado no smoke test). Medir ao longo de uma escada de
    ef mostra se a degradação existe e em que ponto de operação ela aparece,
    em vez de depender de um ef escolhido a posteriori.
    """
    sums = {ef: 0.0 for ef in EF_LADDER}
    counts = {ef: 0 for ef in EF_LADDER}
    for q in recall_queries:
        try:
            exact = retry_call(client.query_points, config.COLLECTION_NAME, query=q["vector"],
                               limit=k, search_params=SearchParams(exact=True),
                               label="recall.exact").points
        except CallFailed:
            continue
        exact_ids = {p.id for p in exact}
        if not exact_ids:
            continue
        for ef in EF_LADDER:
            try:
                approx = retry_call(
                    client.query_points, config.COLLECTION_NAME, query=q["vector"],
                    limit=k, search_params=SearchParams(exact=False, hnsw_ef=ef),
                    label=f"recall.approx.ef{ef}").points
            except CallFailed:
                continue
            sums[ef] += len(exact_ids & {p.id for p in approx}) / len(exact_ids)
            counts[ef] += 1
    return {ef: (sums[ef] / counts[ef] if counts[ef] else None) for ef in EF_LADDER}


def load_sentinels(client):
    """Carrega (id, vetor) de todos os pontos sentinela — chamado uma única vez,
    já que sentinelas não mudam durante a execução, por definição."""
    is_sentinel = Filter(must=[FieldCondition(key="sentinel", match=MatchValue(value=True))])
    sentinels = []
    next_offset = None
    while True:
        points, next_offset = retry_call(
            client.scroll, config.COLLECTION_NAME, limit=1000, offset=next_offset,
            scroll_filter=is_sentinel, with_payload=False, with_vectors=True,
            label="load_sentinels.scroll",
        )
        sentinels.extend([(p.id, p.vector) for p in points])
        if next_offset is None:
            break
    return sentinels


def measure_sentinel_retrieval_failure(client, sentinels, rng,
                                       sample_size=config.SENTINEL_CHECK_SAMPLE_SIZE):
    """Fração das sentinelas amostradas que NÃO se auto-encontram no top-1 de
    uma busca aproximada pelo próprio vetor — proxy comportamental, não a
    métrica estrutural de Xiao et al. (ver nota no topo do módulo)."""
    if not sentinels:
        return None, 0
    sample = rng.sample(sentinels, min(sample_size, len(sentinels)))
    failures = 0
    checked = 0
    for pid, vec in sample:
        try:
            result = retry_call(client.query_points, config.COLLECTION_NAME, query=vec,
                                limit=1,
                                search_params=SearchParams(exact=False,
                                                           hnsw_ef=config.SEARCH_HNSW_EF),
                                label="sentinel_check").points
        except CallFailed:
            continue
        checked += 1
        if not result or result[0].id != pid:
            failures += 1
    return (failures / checked if checked else None), checked


FIELDNAMES = (["timestamp", "poll_idx", "scenario", "points_count", "indexed_vectors_count",
               "indexed_vector_excess", "segments_count", "status", "optimizer_status",
               "qdrant_rss_mb", "storage_disk_mb", "system_cpu_pct", "system_mem_used_pct",
               "recall_at_k", "sentinel_retrieval_failure_rate", "sentinel_sample_size"]
              + RECALL_EF_FIELDS
              + qdrant_telemetry.FIELDS
              + container_stats.FIELDS)


def poll_once(client, scenario, recall_queries, storage_dir, do_recall, sentinels,
              do_sentinel_check, do_storage_check, last_storage_mb, poll_idx, rng,
              telemetry_state=None):
    try:
        info = retry_call(client.get_collection, config.COLLECTION_NAME, label="get_collection")
    except CallFailed:
        # sem nem a info básica da coleção após retries — registra uma linha de
        # erro com timestamp, em vez de matar o processo no meio de 24h.
        row = {k: None for k in FIELDNAMES}
        row.update({"timestamp": time.time(), "poll_idx": poll_idx, "scenario": scenario,
                    "status": "error", "optimizer_status": "error", "sentinel_sample_size": 0})
        return row, last_storage_mb

    qproc = find_qdrant_process()
    failure_rate, sample_n = (
        measure_sentinel_retrieval_failure(client, sentinels, rng)
        if do_sentinel_check else (None, 0)
    )
    storage_mb = (dir_size_bytes(storage_dir) / 1e6) if do_storage_check else last_storage_mb
    excess = None
    if info.indexed_vectors_count is not None and info.points_count is not None:
        excess = info.indexed_vectors_count - info.points_count

    row = {
        "timestamp": time.time(),
        "poll_idx": poll_idx,
        "scenario": scenario,
        "points_count": info.points_count,
        "indexed_vectors_count": info.indexed_vectors_count,
        "indexed_vector_excess": excess,
        "segments_count": info.segments_count,
        "status": str(info.status),
        "optimizer_status": str(info.optimizer_status),
        "qdrant_rss_mb": (qproc.info["memory_info"].rss / 1e6) if qproc else None,
        "storage_disk_mb": storage_mb,
        "system_cpu_pct": psutil.cpu_percent(interval=0.5),
        "system_mem_used_pct": psutil.virtual_memory().percent,
        "sentinel_retrieval_failure_rate": failure_rate,
        "sentinel_sample_size": sample_n,
    }

    # recall_at_k permanece como a coluna principal e vale no ponto de operação
    # do workload (SEARCH_HNSW_EF); as colunas recall_ef_<N> dão a escada.
    recall_by_ef = measure_recall(client, recall_queries) if do_recall else {}
    row["recall_at_k"] = recall_by_ef.get(config.SEARCH_HNSW_EF)
    for ef in EF_LADDER:
        row[f"recall_ef_{ef}"] = recall_by_ef.get(ef)
    # Estado interno por segmento (num_deleted_vectors, total_optimized_points,
    # segmentos plain vs indexed). É a medição que permite TESTAR a leitura de
    # indexed_vector_excess como resíduo, em vez de assumi-la — ver
    # qdrant_telemetry.py. Falha em silêncio (campos vazios) se o formato do
    # endpoint mudar numa versão futura do Qdrant.
    row.update(qdrant_telemetry.fetch(state=telemetry_state))

    # Consumo real do container via cgroup. Necessário porque o Qdrant usa
    # mmap para payloads: o RSS do processo não capta bem o page cache dos
    # arquivos mapeados, e o cgroup separa memória anônima de cache. Também
    # dá CPU e I/O DO QDRANT, separados do cliente — que system_cpu_pct não
    # consegue separar. Mesma fonte do `podman stats`, sem o custo de criar
    # um processo filho a cada poll.
    row.update(container_stats.fetch(qproc.pid if qproc else None))
    return row, storage_mb


def run(scenario: str, duration_seconds: float, use_mock: bool, storage_dir: str, out_csv: str):
    scenario = scenarios.resolve_scenario(scenario)
    client = get_client()
    embedder = get_embedder(use_mock=use_mock)
    recall_queries = build_query_set(embedder, config.RECALL_QUERY_COUNT)
    rng = random.Random(config.CHURN_RANDOM_SEED)
    os.makedirs(os.path.dirname(out_csv) or ".", exist_ok=True)

    meta_path = run_metadata.write(run_metadata.collect(
        scenario, "collector", duration_seconds, client,
        extra={"metrics_csv": out_csv, "storage_dir": storage_dir, "use_mock": use_mock}))

    sentinels = load_sentinels(client)
    if not sentinels:
        print("[collector] WARNING: no sentinels found (run ingest.py with "
              "SENTINEL_FRACTION > 0) - sentinel_retrieval_failure_rate will be empty.")
    else:
        print(f"[collector] {len(sentinels)} sentinels loaded (proxy for unreachable points).")
    print(f"[collector] scenario: {scenario} | {len(recall_queries)} domain queries for recall")
    print(f"[collector] storage monitored: {storage_dir} | metadata: {meta_path}")

    write_header = not os.path.exists(out_csv)
    with open(out_csv, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if write_header:
            writer.writeheader()

        start = time.time()
        poll_idx = 0
        last_storage_mb = None
        # Guarda o timestamp do último evento do otimizador visto, para que
        # cada poll conte quantos vacuum/indexing ocorreram NA JANELA, em vez
        # de só reportar contadores cumulativos.
        telemetry_state = qdrant_telemetry.new_state()
        try:
            while time.time() - start < duration_seconds:
                do_recall = (poll_idx % config.RECALL_CHECK_EVERY_N_POLLS == 0)
                do_sentinel = (poll_idx % config.SENTINEL_CHECK_EVERY_N_POLLS == 0)
                do_storage = (poll_idx % config.STORAGE_CHECK_EVERY_N_POLLS == 0)
                row, last_storage_mb = poll_once(
                    client, scenario, recall_queries, storage_dir, do_recall, sentinels,
                    do_sentinel, do_storage, last_storage_mb, poll_idx, rng,
                    telemetry_state=telemetry_state)
                writer.writerow(row)
                f.flush()
                print(f"[collector] poll {poll_idx}: points={row['points_count']} "
                      f"excess={row['indexed_vector_excess']} seg={row['segments_count']} "
                      f"status={row['status']} recall={row['recall_at_k']} "
                      f"vacuum={row['opt_new_vacuum']} "
                      f"opt_fail={row['opt_fail_ratio']}")
                poll_idx += 1
                time.sleep(config.COLLECTOR_POLL_INTERVAL_SECONDS)
        finally:
            run_metadata.finalize(meta_path, polls_executed=poll_idx,
                                  actual_duration_seconds=round(time.time() - start, 1))
    print(f"[collector] finished: {poll_idx} polls.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Coletor de telemetria dos cenários C0..C3.")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--scenario", "--mode", dest="scenario", default=scenarios.C2_STEADY,
                        help=f"cenário: {', '.join(scenarios.ALL_SCENARIOS)}")
    parser.add_argument("--duration", type=float, default=120.0)
    parser.add_argument("--qdrant-storage-dir", default=config.QDRANT_STORAGE_DIR)
    parser.add_argument("--out", default=config.METRICS_CSV)
    args = parser.parse_args()
    run(args.scenario, args.duration, args.mock, args.qdrant_storage_dir, args.out)
