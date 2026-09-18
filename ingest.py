"""
Cria a coleção no Qdrant (com HNSW forçado a indexar desde o início, ver config.py)
e faz a carga inicial de um diretório de PDFs.

Uso:
    python ingest.py --mock          # usa embedding mock, não precisa de internet
    python ingest.py                 # usa sentence-transformers de verdade
"""
import argparse
import random
import time
import uuid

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
        print(f"[ingest] coleção '{config.COLLECTION_NAME}' criada com HNSW forçado.")
    else:
        print(f"[ingest] coleção '{config.COLLECTION_NAME}' já existia, reaproveitando.")


def initial_load(client: QdrantClient, embedder, pdf_dir: str, batch_size: int = 64):
    records = load_and_chunk_pdfs(pdf_dir)
    print(f"[ingest] {len(records)} chunks extraídos de PDFs em '{pdf_dir}'.")
    if not records:
        print("[ingest] nenhum chunk encontrado — confira se há PDFs no diretório.")
        return []

    all_ids = []
    n_sentinels = 0
    n_skipped = 0
    for i in range(0, len(records), batch_size):
        batch = records[i:i + batch_size]
        try:
            vectors = embedder.encode([r["text"] for r in batch])
        except Exception as e:
            # sanitize_text() já deveria prevenir isso, mas se algum chunk ainda
            # assim quebrar o tokenizer, isola culpado(s) em vez de perder o
            # lote inteiro (ou pior, o ingest inteiro faltando poucas centenas
            # de chunks pro fim).
            print(f"[ingest] AVISO: lote {i}-{i+len(batch)} falhou no embedding "
                  f"({e}) — tentando um por um pra isolar o(s) chunk(s) problemático(s).")
            batch, vectors = [], []
            for r in records[i:i + batch_size]:
                try:
                    vectors.append(embedder.encode([r["text"]])[0])
                    batch.append(r)
                except Exception as e2:
                    n_skipped += 1
                    print(f"[ingest]   pulando chunk {r['source']}#{r['chunk_id']} "
                          f"— ainda falha isolado: {e2}")

        points = []
        for r, v in zip(batch, vectors):
            pid = str(uuid.uuid4())
            all_ids.append(pid)
            is_sentinel = random.random() < config.SENTINEL_FRACTION
            n_sentinels += int(is_sentinel)
            points.append(PointStruct(
                id=pid,
                vector=v,
                payload={
                    "doc_id": r["doc_id"],
                    "chunk_id": r["chunk_id"],
                    "source": r["source"],
                    "text": r["text"],
                    "inserted_at": time.time(),
                    "sentinel": is_sentinel,
                },
            ))
        if points:
            client.upsert(config.COLLECTION_NAME, points=points, wait=True)
        print(f"[ingest] carregados {min(i + batch_size, len(records))}/{len(records)} chunks")

    print(f"[ingest] {n_sentinels}/{len(all_ids)} pontos marcados como sentinela "
          f"(nunca serão deletados pelo churn — usados no teste de auto-alcançabilidade).")
    if n_skipped:
        print(f"[ingest] AVISO: {n_skipped} chunk(s) pulado(s) por erro de encoding "
              f"irrecuperável — corpus final tem {len(all_ids)} pontos, não {len(records)}.")
    return all_ids


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="usa embedding mock (offline)")
    parser.add_argument("--recreate", action="store_true", help="recria a coleção do zero")
    parser.add_argument("--pdf-dir", default=config.PDF_DIR)
    args = parser.parse_args()

    client = get_client()
    create_collection(client, recreate=args.recreate)
    embedder = get_embedder(use_mock=args.mock)
    ids = initial_load(client, embedder, args.pdf_dir)

    info = client.get_collection(config.COLLECTION_NAME)
    print(f"[ingest] estado final: points_count={info.points_count} "
          f"indexed_vectors_count={info.indexed_vectors_count} "
          f"segments_count={info.segments_count} status={info.status}")
