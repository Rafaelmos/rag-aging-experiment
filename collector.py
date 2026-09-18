"""
Coletor: faz polling periódico da telemetria e grava série temporal em CSV.

Quatro frentes, coletadas juntas a cada rodada:
  - sistema:  RSS de memória, CPU%, disco usado pela pasta de storage do Qdrant
              (a varredura de disco roda com frequência PRÓPRIA, mais espaçada
              que o poll principal — ver STORAGE_CHECK_EVERY_N_POLLS abaixo)
  - índice:   points_count, indexed_vectors_count, segments_count, optimizer_status
              (indexed_vectors_count é diagnóstico do processo de indexação, não
              evidência direta de aging por si só — cruzar com segments/storage/
              latência antes de interpretar como sinal de degradação)
  - qualidade: recall@k comparando busca exata (exact=True) vs. aproximada (HNSW)
               usando o próprio parâmetro "exact" do Qdrant como ground truth —
               não precisa reimplementar k-NN força-bruta à parte. É o efeito na
               RECUPERAÇÃO, não o mesmo fenômeno que sentinel_retrieval_failure_rate
               (estado interno) — não tratar como equivalentes.
  - sentinel_retrieval_failure_rate: PROXY comportamental do "unreachable points
               phenomenon" de Xiao et al. (arXiv:2407.07871). IMPORTANTE: no Xiao,
               unreachable é definido estruturalmente (nó com in-degree=0 em todas
               as camadas do grafo, verificado por acesso direto ao grafo HNSW).
               Aqui não temos acesso ao grafo interno do Qdrant — medimos algo
               relacionado mas não idêntico: se uma sentinela (ponto nunca tocado
               pelo churn, ver config.SENTINEL_FRACTION) deixa de se auto-encontrar
               no top-1 de uma busca aproximada pelo próprio vetor. É um proxy
               comportamental, não a métrica estrutural original — mantenha essa
               distinção explícita na análise/artigo.

NOTA SOBRE ALINHAMENTO COM query_latency.csv: este coletor roda como processo
independente do workload.py, com intervalo próprio (COLLECTOR_POLL_INTERVAL_SECONDS,
tipicamente 5s) diferente do intervalo de ciclo do workload (CYCLE_INTERVAL_SECONDS,
tipicamente 2s). Por isso NÃO gravamos aqui um número de "cycle" — não haveria
correspondência real com o cycle do workload.py, e uma coluna com esse nome
sugeriria um alinhamento que não existe. A chave de junção correta entre os dois
CSVs é `timestamp` (ambos gravam time.time()), combinada por proximidade — em
pandas: `pd.merge_asof(metrics_df.sort_values('timestamp'),
query_latency_df.sort_values('timestamp'), on='timestamp', direction='nearest')`.

NOTA SOBRE O CONFUNDIDOR DE WINDOWS ENCONTRADO EM EXECUÇÃO REAL: numa rodada de
6h, dir_size_bytes() (que varre a pasta de storage a cada poll) colidiu com o
próprio otimizador do Qdrant tentando renomear um arquivo de segmento durante
merge — no Windows, ao contrário do Linux, não é permitido renomear um arquivo
que outro processo tem aberto no momento, e isso gerou ~468 erros reais do
Qdrant ("Failed to remove segment... Acesso negado") concentrados no fim da
execução, inflando artificialmente o crescimento de storage_disk_mb observado
naquele trecho. Por isso a varredura de disco agora roda numa cadência própria
e mais espaçada (STORAGE_CHECK_EVERY_N_POLLS, não a cada poll), reduzindo a
janela de colisão — o valor é mantido (carry-forward) nos polls entre uma
varredura e outra, então a coluna storage_disk_mb continua preenchida em toda
linha, só atualiza com menos frequência.

Uso:
    python collector.py --mock --qdrant-storage-dir ./qdrant-bin/storage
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
from embeddings import get_embedder
from workload import random_text
from resilience import retry_call, CallFailed


def get_client() -> QdrantClient:
    return QdrantClient(host=config.QDRANT_HOST, port=config.QDRANT_PORT,
                         timeout=config.QDRANT_CLIENT_TIMEOUT_SECONDS)


def dir_size_bytes(path: str) -> int:
    """Soma o tamanho dos arquivos na pasta. Escaneia uma pasta que o Qdrant
    está escrevendo ativamente (otimizador cria/apaga arquivos temporários de
    segmento o tempo todo) — um arquivo pode sumir entre o rglob() e o stat(),
    então ignoramos silenciosamente esse caso específico de corrida."""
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


def measure_recall(client, embedder, k=config.RECALL_K, n_queries=5):
    """recall@k = sobreposição média entre top-k exato e top-k aproximado (HNSW)."""
    recalls = []
    for _ in range(n_queries):
        vec = embedder.encode([random_text()])[0]
        try:
            exact = retry_call(client.query_points, config.COLLECTION_NAME, query=vec, limit=k,
                                search_params=SearchParams(exact=True), label="recall.exact").points
            approx = retry_call(client.query_points, config.COLLECTION_NAME, query=vec, limit=k,
                                 search_params=SearchParams(exact=False), label="recall.approx").points
        except CallFailed:
            continue
        exact_ids = {p.id for p in exact}
        approx_ids = {p.id for p in approx}
        if exact_ids:
            recalls.append(len(exact_ids & approx_ids) / len(exact_ids))
    return sum(recalls) / len(recalls) if recalls else None


def load_sentinels(client):
    """Carrega (id, vetor) de todos os pontos marcados como sentinela. Chamado
    uma única vez — sentinelas nunca mudam durante a execução, por definição."""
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


def measure_sentinel_retrieval_failure(client, sentinels, sample_size=config.SENTINEL_CHECK_SAMPLE_SIZE):
    """Fração de sentinelas amostradas que NÃO se auto-encontram no top-1 de
    uma busca aproximada (HNSW) pelo próprio vetor — PROXY comportamental do
    "unreachable points phenomenon" de Xiao et al., não a métrica estrutural
    original (ver nota no topo do arquivo)."""
    if not sentinels:
        return None, 0
    sample = random.sample(sentinels, min(sample_size, len(sentinels)))
    failures = 0
    checked = 0
    for pid, vec in sample:
        try:
            result = retry_call(client.query_points, config.COLLECTION_NAME, query=vec, limit=1,
                                 search_params=SearchParams(exact=False), label="sentinel_check").points
        except CallFailed:
            continue
        checked += 1
        if not result or result[0].id != pid:
            failures += 1
    return (failures / checked if checked else None), checked


def poll_once(client, embedder, storage_dir: str, do_recall: bool, sentinels, do_sentinel_check: bool,
              do_storage_check: bool, last_storage_mb, poll_idx: int):
    try:
        info = retry_call(client.get_collection, config.COLLECTION_NAME, label="get_collection")
    except CallFailed:
        # não conseguimos nem a info básica da coleção após retries — registra
        # uma linha "vazia" com timestamp, em vez de matar o processo inteiro.
        return {"timestamp": time.time(), "poll_idx": poll_idx, "points_count": None,
                "indexed_vectors_count": None, "segments_count": None, "status": "error",
                "optimizer_status": "error", "qdrant_rss_mb": None, "storage_disk_mb": None,
                "system_cpu_pct": None, "system_mem_used_pct": None, "recall_at_k": None,
                "sentinel_retrieval_failure_rate": None, "sentinel_sample_size": 0}, last_storage_mb

    qproc = find_qdrant_process()
    failure_rate, sample_n = (
        measure_sentinel_retrieval_failure(client, sentinels) if do_sentinel_check else (None, 0)
    )
    storage_mb = (dir_size_bytes(storage_dir) / 1e6) if do_storage_check else last_storage_mb
    row = {
        "timestamp": time.time(),
        "poll_idx": poll_idx,
        "points_count": info.points_count,
        "indexed_vectors_count": info.indexed_vectors_count,
        "segments_count": info.segments_count,
        "status": str(info.status),
        "optimizer_status": str(info.optimizer_status),
        "qdrant_rss_mb": (qproc.info["memory_info"].rss / 1e6) if qproc else None,
        "storage_disk_mb": storage_mb,
        "system_cpu_pct": psutil.cpu_percent(interval=0.5),
        "system_mem_used_pct": psutil.virtual_memory().percent,
        "recall_at_k": measure_recall(client, embedder) if do_recall else None,
        "sentinel_retrieval_failure_rate": failure_rate,
        "sentinel_sample_size": sample_n,
    }
    return row, storage_mb


def run(duration_seconds: float, use_mock: bool, storage_dir: str, out_csv: str):
    client = get_client()
    embedder = get_embedder(use_mock=use_mock)
    os.makedirs(os.path.dirname(out_csv) or ".", exist_ok=True)

    sentinels = load_sentinels(client)
    if not sentinels:
        print("[collector] AVISO: nenhuma sentinela encontrada (rode ingest.py "
              "com SENTINEL_FRACTION > 0 antes) — sentinel_retrieval_failure_rate ficará vazio.")
    else:
        print(f"[collector] {len(sentinels)} sentinelas carregadas para o teste "
              f"de auto-alcançabilidade (proxy de unreachable points).")

    fieldnames = ["timestamp", "poll_idx", "points_count", "indexed_vectors_count",
                  "segments_count", "status", "optimizer_status", "qdrant_rss_mb",
                  "storage_disk_mb", "system_cpu_pct", "system_mem_used_pct", "recall_at_k",
                  "sentinel_retrieval_failure_rate", "sentinel_sample_size"]
    write_header = not os.path.exists(out_csv)

    with open(out_csv, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()

        start = time.time()
        poll_idx = 0
        last_storage_mb = None
        while time.time() - start < duration_seconds:
            do_recall = (poll_idx % config.RECALL_CHECK_EVERY_N_POLLS == 0)
            do_sentinel_check = (poll_idx % config.SENTINEL_CHECK_EVERY_N_POLLS == 0)
            do_storage_check = (poll_idx % config.STORAGE_CHECK_EVERY_N_POLLS == 0)
            row, last_storage_mb = poll_once(client, embedder, storage_dir, do_recall, sentinels,
                                              do_sentinel_check, do_storage_check, last_storage_mb, poll_idx)
            writer.writerow(row)
            f.flush()
            print(f"[collector] {row}")
            poll_idx += 1
            time.sleep(config.COLLECTOR_POLL_INTERVAL_SECONDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--duration", type=float, default=120.0)
    parser.add_argument("--qdrant-storage-dir", default="./qdrant-bin/storage")
    parser.add_argument("--out", default=config.METRICS_CSV)
    args = parser.parse_args()
    run(args.duration, args.mock, args.qdrant_storage_dir, args.out)
