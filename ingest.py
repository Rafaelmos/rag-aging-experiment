"""
Cria a coleção no Qdrant (com HNSW forçado a indexar desde o início, ver config.py)
e faz a carga inicial de um diretório de PDFs.

PARTICIONAMENTO POR ARTIGO (não mais por chunk aleatório): os artigos (PDFs)
são agrupados por doc_id e divididos em três grupos:
  - sentinela  (config.SENTINEL_FRACTION)  — indexados, nunca tocados pelo churn.
  - reservatório (config.RESERVOIR_FRACTION) — embutidos aqui, mas NÃO indexados
    agora; salvos em config.RESERVOIR_FILE pro workload.py usar como fonte real
    de inserção durante o churn (ver workload.py para o porquê).
  - ativos (o restante) — indexados normalmente, sujeitos a serem removidos e
    substituídos por artigos do reservatório ao longo do experimento.

Uso:
    python ingest.py --mock          # usa embedding mock, não precisa de internet
    python ingest.py                 # usa sentence-transformers de verdade
"""
import argparse
import os
import pickle
import random
import time
import uuid
from collections import defaultdict

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, VectorParams, PointStruct,
    HnswConfigDiff, OptimizersConfigDiff,
)

import config
from pdf_utils import load_and_chunk_pdfs
from embeddings import get_embedder


def get_client() -> QdrantClient:
    return QdrantClient(host=config.QDRANT_HOST, port=config.QDRANT_PORT,
                         timeout=config.QDRANT_CLIENT_TIMEOUT_SECONDS)


def create_collection(client: QdrantClient, recreate: bool = False):
    exists = client.collection_exists(config.COLLECTION_NAME)
    if exists and recreate:
        client.delete_collection(config.COLLECTION_NAME)
        exists = False
    if not exists:
        client.create_collection(
            collection_name=config.COLLECTION_NAME,
            vectors_config=VectorParams(size=config.EMBEDDING_DIM, distance=Distance.COSINE),
            hnsw_config=HnswConfigDiff(
                full_scan_threshold=config.FORCE_HNSW_FULL_SCAN_THRESHOLD,
            ),
            optimizers_config=OptimizersConfigDiff(
                indexing_threshold=config.FORCE_HNSW_INDEXING_THRESHOLD,
                deleted_threshold=config.OPTIMIZER_DELETED_THRESHOLD,
                vacuum_min_vector_number=config.OPTIMIZER_VACUUM_MIN_VECTOR_NUMBER,
            ),
        )
        print(f"[ingest] collection '{config.COLLECTION_NAME}' created with forced HNSW settings.")
    else:
        print(f"[ingest] collection '{config.COLLECTION_NAME}' already existed; reusing it.")


def _embed_all(records, embedder, batch_size=64):
    """Embute todos os chunks em lotes (cruzando fronteiras de artigo pra manter
    eficiência), isolando e pulando individualmente qualquer chunk que ainda
    quebre o tokenizer mesmo após sanitize_text(). Retorna dict
    (doc_id, chunk_id) -> vetor."""
    vectors = {}
    n_skipped = 0
    # ~20 linhas de progresso com ETA, em vez de uma por lote (que dava 110
    # linhas por ingest e, em 4 cenários de 24h, vira ruído no log).
    n_total = len(records)
    step_records = max(batch_size, (n_total // 20 // batch_size + 1) * batch_size)
    t0 = time.time()
    print(f"[ingest] gerando embeddings de {n_total} chunks...", flush=True)
    for i in range(0, len(records), batch_size):
        batch = records[i:i + batch_size]
        try:
            vecs = embedder.encode([r["text"] for r in batch])
            for r, v in zip(batch, vecs):
                vectors[(r["doc_id"], r["chunk_id"])] = v
        except Exception as e:
            print(f"[ingest] WARNING: batch {i}-{i+len(batch)} failed during embedding "
                  f"({e}) - retrying one by one to isolate the offending chunk(s).")
            for r in batch:
                try:
                    vectors[(r["doc_id"], r["chunk_id"])] = embedder.encode([r["text"]])[0]
                except Exception as e2:
                    n_skipped += 1
                    print(f"[ingest]   skipping chunk {r['source']}#{r['chunk_id']} "
                          f"- still fails in isolation: {e2}")
        done = min(i + batch_size, n_total)
        if done % step_records < batch_size or done == n_total:
            elapsed = time.time() - t0
            eta = (elapsed / done) * (n_total - done) if done else 0
            print(f"[ingest]   {done}/{n_total} chunks  "
                  f"({elapsed:.0f}s decorridos, ~{eta:.0f}s restantes)", flush=True)
    return vectors, n_skipped


def partition_documents(records):
    """Agrupa os chunks por doc_id (artigo) e sorteia a partição
    sentinela / reservatório / ativos, no nível de artigo.

    Usa uma seed fixa (config.PARTITION_RANDOM_SEED) só pra esse sorteio —
    assim, control/natural/artificial partem exatamente da MESMA partição
    (mesmos artigos sentinela/reservatório/ativos) mesmo rodando
    `ingest.py --recreate` de novo entre um cenário e outro. Isola o
    comportamento do churn como a única diferença real entre os três, em vez
    de misturar isso com "qual artigo caiu em qual grupo por sorte". Não usa
    essa seed pra mais nada — as escolhas de churn em si (workload.py)
    continuam aleatórias e diferem entre execuções, como devem ser."""
    by_doc = defaultdict(list)
    doc_order = []
    for r in records:
        if r["doc_id"] not in by_doc:
            doc_order.append(r["doc_id"])
        by_doc[r["doc_id"]].append(r)

    doc_ids = list(doc_order)
    partition_rng = random.Random(config.PARTITION_RANDOM_SEED)
    partition_rng.shuffle(doc_ids)
    n_docs = len(doc_ids)
    n_sentinel = int(n_docs * config.SENTINEL_FRACTION)
    n_reservoir = int(n_docs * config.RESERVOIR_FRACTION)
    sentinel_set = set(doc_ids[:n_sentinel])
    reservoir_set = set(doc_ids[n_sentinel:n_sentinel + n_reservoir])
    active_set = set(doc_ids[n_sentinel + n_reservoir:])
    return by_doc, doc_ids, sentinel_set, reservoir_set, active_set


def initial_load(client: QdrantClient, embedder, pdf_dir: str, batch_size: int = 64):
    records = load_and_chunk_pdfs(pdf_dir)
    print(f"[ingest] {len(records)} chunks extracted from PDFs in '{pdf_dir}'.")
    if not records:
        print("[ingest] no chunks found - check that the directory contains PDFs.")
        return []

    by_doc, doc_ids, sentinel_set, reservoir_set, active_set = partition_documents(records)
    print(f"[ingest] {len(doc_ids)} articles: {len(sentinel_set)} sentinel, "
          f"{len(reservoir_set)} reservoir (held out of the initial index), "
          f"{len(active_set)} active.")

    vectors, n_skipped = _embed_all(records, embedder, batch_size)

    all_ids = []
    reservoir_data = {}
    for doc_id in doc_ids:
        chunks = [c for c in by_doc[doc_id] if (doc_id, c["chunk_id"]) in vectors]
        if not chunks:
            continue

        if doc_id in reservoir_set:
            # embutido, mas NÃO indexado agora — fica esperando o workload.py
            # trocá-lo pra dentro do corpus ativo em algum ciclo de churn.
            reservoir_data[doc_id] = [
                {"chunk_id": c["chunk_id"], "text": c["text"], "source": c["source"],
                 "vector": vectors[(doc_id, c["chunk_id"])]}
                for c in chunks
            ]
            continue

        is_sentinel = doc_id in sentinel_set
        points = []
        for c in chunks:
            pid = str(uuid.uuid4())
            all_ids.append(pid)
            points.append(PointStruct(
                id=pid,
                vector=vectors[(doc_id, c["chunk_id"])],
                payload={
                    "doc_id": doc_id,
                    "chunk_id": c["chunk_id"],
                    "source": c["source"],
                    "text": c["text"],
                    "inserted_at": time.time(),
                    "sentinel": is_sentinel,
                },
            ))
        if points:
            client.upsert(config.COLLECTION_NAME, points=points, wait=True)

    os.makedirs(os.path.dirname(config.RESERVOIR_FILE) or ".", exist_ok=True)
    with open(config.RESERVOIR_FILE, "wb") as f:
        pickle.dump(reservoir_data, f)
    n_reservoir_chunks = sum(len(v) for v in reservoir_data.values())

    print(f"[ingest] {len(sentinel_set)} article(s) marked as sentinel "
          f"(never deleted by churn - used for the self-reachability test).")
    print(f"[ingest] reservoir saved to {config.RESERVOIR_FILE}: "
          f"{len(reservoir_data)} articles, {n_reservoir_chunks} chunks, "
          f"held out of the initial index - admitted during churn by {'workload.py'}.")
    if n_skipped:
        print(f"[ingest] WARNING: {n_skipped} chunk(s) skipped due to unrecoverable "
              f"encoding errors.")
    print(f"[ingest] initial index: {len(all_ids)} points indexed "
          f"({len(active_set)} active articles + {len(sentinel_set)} sentinel).")
    return all_ids


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="use mock embeddings (offline)")
    parser.add_argument("--recreate", action="store_true", help="recreate the collection from scratch")
    parser.add_argument("--pdf-dir", default=config.PDF_DIR)
    args = parser.parse_args()

    client = get_client()
    create_collection(client, recreate=args.recreate)
    embedder = get_embedder(use_mock=args.mock)
    ids = initial_load(client, embedder, args.pdf_dir)

    info = client.get_collection(config.COLLECTION_NAME)
    print(f"[ingest] final state: points_count={info.points_count} "
          f"indexed_vectors_count={info.indexed_vectors_count} "
          f"segments_count={info.segments_count} status={info.status}")
