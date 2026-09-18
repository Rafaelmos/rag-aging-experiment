"""
Coletor: faz polling periódico da telemetria e grava série temporal em CSV.

Quatro frentes, coletadas juntas a cada rodada:
  - sistema:  RSS de memória, CPU%, disco usado pela pasta de storage do Qdrant
  - índice:   points_count, indexed_vectors_count, segments_count, optimizer_status
  - qualidade: recall@k comparando busca exata (exact=True) vs. aproximada (HNSW)
               usando o próprio parâmetro "exact" do Qdrant como ground truth —
               não precisa reimplementar k-NN força-bruta à parte.
  - auto-alcançabilidade: proxy do "unreachable points phenomenon" descrito em
               Xiao et al. (arXiv:2407.07871) — pontos podem ficar estrutural-
               mente presos no grafo HNSW como dano colateral de updates em
               pontos vizinhos. Testamos uma amostra de sentinelas (pontos
               nunca tocados pelo churn, ver config.SENTINEL_FRACTION e
               workload.get_deletable_ids) buscando cada uma pelo próprio
               vetor — se o ponto não retorna a si mesmo no top-1 (distância
               zero, deveria ser trivial), contamos como inalcançável.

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


def get_client() -> QdrantClient:
    return QdrantClient(host=config.QDRANT_HOST, port=config.QDRANT_PORT)


def dir_size_bytes(path: str) -> int:
    p = Path(path)
    if not p.exists():
        return 0
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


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
        exact = client.query_points(
            config.COLLECTION_NAME, query=vec, limit=k,
            search_params=SearchParams(exact=True),
        ).points
        approx = client.query_points(
            config.COLLECTION_NAME, query=vec, limit=k,
            search_params=SearchParams(exact=False),
        ).points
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
        points, next_offset = client.scroll(
            config.COLLECTION_NAME, limit=1000, offset=next_offset,
            scroll_filter=is_sentinel, with_payload=False, with_vectors=True,
        )
        sentinels.extend([(p.id, p.vector) for p in points])
        if next_offset is None:
            break
    return sentinels


def measure_unreachable(client, sentinels, sample_size=config.UNREACHABLE_CHECK_SAMPLE_SIZE):
    """Fração de sentinelas amostradas que NÃO se auto-encontram no top-1 de
    uma busca aproximada (HNSW) pelo próprio vetor — proxy de pontos presos."""
    if not sentinels:
        return None, 0
    sample = random.sample(sentinels, min(sample_size, len(sentinels)))
    failures = 0
    for pid, vec in sample:
        result = client.query_points(
            config.COLLECTION_NAME, query=vec, limit=1,
            search_params=SearchParams(exact=False),
        ).points
        if not result or result[0].id != pid:
            failures += 1
    return failures / len(sample), len(sample)


def poll_once(client, embedder, storage_dir: str, do_recall: bool, sentinels, do_unreachable: bool):
    info = client.get_collection(config.COLLECTION_NAME)
    qproc = find_qdrant_process()
    unreachable_fraction, unreachable_n = (
        measure_unreachable(client, sentinels) if do_unreachable else (None, 0)
    )
    row = {
        "timestamp": time.time(),
        "points_count": info.points_count,
        "indexed_vectors_count": info.indexed_vectors_count,
        "segments_count": info.segments_count,
        "status": str(info.status),
        "optimizer_status": str(info.optimizer_status),
        "qdrant_rss_mb": (qproc.info["memory_info"].rss / 1e6) if qproc else None,
        "storage_disk_mb": dir_size_bytes(storage_dir) / 1e6,
        "system_cpu_pct": psutil.cpu_percent(interval=0.5),
        "system_mem_used_pct": psutil.virtual_memory().percent,
        "recall_at_k": measure_recall(client, embedder) if do_recall else None,
        "unreachable_fraction": unreachable_fraction,
        "unreachable_sample_size": unreachable_n,
    }
    return row


def run(duration_seconds: float, use_mock: bool, storage_dir: str, out_csv: str):
    client = get_client()
    embedder = get_embedder(use_mock=use_mock)
    os.makedirs(os.path.dirname(out_csv) or ".", exist_ok=True)

    sentinels = load_sentinels(client)
    if not sentinels:
        print("[collector] AVISO: nenhuma sentinela encontrada (rode ingest.py "
              "com SENTINEL_FRACTION > 0 antes) — unreachable_fraction ficará vazio.")
    else:
        print(f"[collector] {len(sentinels)} sentinelas carregadas para o teste "
              f"de auto-alcançabilidade.")

    fieldnames = ["timestamp", "points_count", "indexed_vectors_count", "segments_count",
                  "status", "optimizer_status", "qdrant_rss_mb", "storage_disk_mb",
                  "system_cpu_pct", "system_mem_used_pct", "recall_at_k",
                  "unreachable_fraction", "unreachable_sample_size"]
    write_header = not os.path.exists(out_csv)

    with open(out_csv, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()

        start = time.time()
        poll_idx = 0
        while time.time() - start < duration_seconds:
            do_recall = (poll_idx % config.RECALL_CHECK_EVERY_N_POLLS == 0)
            do_unreachable = (poll_idx % config.UNREACHABLE_CHECK_EVERY_N_POLLS == 0)
            row = poll_once(client, embedder, storage_dir, do_recall, sentinels, do_unreachable)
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
