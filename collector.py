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
    IMPORTANTE: é um INDICADOR OPERACIONAL DE ESTADO INTERNO, não uma contagem
    de tombstones. A API do Qdrant não expõe tombstones; o que se observa é que
    o serviço reporta mais vetores indexados do que pontos vivos. A leitura de
    que o excedente corresponde a versões antigas aguardando compactação é
    plausível (e compatível com o padrão de subida gradual + quedas abruptas
    quando o otimizador passa), mas é interpretação, não medição direta.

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


def measure_recall(client, recall_queries, k=config.RECALL_K):
    """recall@k = sobreposição média entre top-k exato e top-k aproximado.

    Usa o conjunto fixo de consultas de domínio (mesmo arquivo do workload),
    não texto aleatório — ver nota no topo do módulo.
    """
    recalls = []
    for q in recall_queries:
        try:
            exact = retry_call(client.query_points, config.COLLECTION_NAME, query=q["vector"],
                               limit=k, search_params=SearchParams(exact=True),
                               label="recall.exact").points
            approx = retry_call(client.query_points, config.COLLECTION_NAME, query=q["vector"],
                                limit=k, search_params=SearchParams(exact=False),
                                label="recall.approx").points
        except CallFailed:
            continue
        exact_ids = {p.id for p in exact}
        approx_ids = {p.id for p in approx}
        if exact_ids:
            recalls.append(len(exact_ids & approx_ids) / len(exact_ids))
    return sum(recalls) / len(recalls) if recalls else None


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
                                limit=1, search_params=SearchParams(exact=False),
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
              + qdrant_telemetry.FIELDS)


def poll_once(client, scenario, recall_queries, storage_dir, do_recall, sentinels,
              do_sentinel_check, do_storage_check, last_storage_mb, poll_idx, rng):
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
        "recall_at_k": measure_recall(client, recall_queries) if do_recall else None,
        "sentinel_retrieval_failure_rate": failure_rate,
        "sentinel_sample_size": sample_n,
    }
    # Estado interno por segmento (num_deleted_vectors, total_optimized_points,
    # segmentos plain vs indexed). É a medição que permite TESTAR a leitura de
    # indexed_vector_excess como resíduo, em vez de assumi-la — ver
    # qdrant_telemetry.py. Falha em silêncio (campos vazios) se o formato do
    # endpoint mudar numa versão futura do Qdrant.
    row.update(qdrant_telemetry.fetch())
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
        print("[collector] AVISO: nenhuma sentinela encontrada (rode ingest.py com "
              "SENTINEL_FRACTION > 0) — sentinel_retrieval_failure_rate ficará vazio.")
    else:
        print(f"[collector] {len(sentinels)} sentinelas carregadas (proxy de unreachable points).")
    print(f"[collector] cenário: {scenario} | {len(recall_queries)} consultas de domínio para recall")
    print(f"[collector] storage monitorado: {storage_dir} | metadados: {meta_path}")

    write_header = not os.path.exists(out_csv)
    with open(out_csv, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if write_header:
            writer.writeheader()

        start = time.time()
        poll_idx = 0
        last_storage_mb = None
        try:
            while time.time() - start < duration_seconds:
                do_recall = (poll_idx % config.RECALL_CHECK_EVERY_N_POLLS == 0)
                do_sentinel = (poll_idx % config.SENTINEL_CHECK_EVERY_N_POLLS == 0)
                do_storage = (poll_idx % config.STORAGE_CHECK_EVERY_N_POLLS == 0)
                row, last_storage_mb = poll_once(
                    client, scenario, recall_queries, storage_dir, do_recall, sentinels,
                    do_sentinel, do_storage, last_storage_mb, poll_idx, rng)
                writer.writerow(row)
                f.flush()
                print(f"[collector] poll {poll_idx}: points={row['points_count']} "
                      f"excess={row['indexed_vector_excess']} seg={row['segments_count']} "
                      f"status={row['status']} recall={row['recall_at_k']}")
                poll_idx += 1
                time.sleep(config.COLLECTOR_POLL_INTERVAL_SECONDS)
        finally:
            run_metadata.finalize(meta_path, polls_executed=poll_idx,
                                  actual_duration_seconds=round(time.time() - start, 1))
    print(f"[collector] finalizado: {poll_idx} polls.")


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
