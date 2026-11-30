"""
Operações no Qdrant: criação da coleção, carga, delete/reinserção e espera
pelo otimizador. Carga e buscas usam gRPC (vetores de 960 floats em JSON
inflam ~4x o tráfego); telemetria usa REST.
"""
from __future__ import annotations

import time

import numpy as np
from qdrant_client import QdrantClient, models

from . import config


def client() -> QdrantClient:
    return QdrantClient(
        host=config.QDRANT_HOST,
        port=config.QDRANT_HTTP_PORT,
        grpc_port=config.QDRANT_GRPC_PORT,
        prefer_grpc=True,
        timeout=config.QDRANT_TIMEOUT_S,
    )


def create_collection(c: QdrantClient, dim: int, condition: str, recreate: bool = True) -> dict:
    cond = config.CONDITIONS[condition]
    if c.collection_exists(config.COLLECTION):
        if not recreate:
            raise RuntimeError(f"coleção {config.COLLECTION} já existe (use --recreate)")
        c.delete_collection(config.COLLECTION)
    # Campos None não são enviados: o Qdrant usa o próprio padrão (perfil padrao).
    hnsw = models.HnswConfigDiff(
        m=config.HNSW_M,
        ef_construct=config.HNSW_EF_CONSTRUCT,
        full_scan_threshold=config.HNSW_FULL_SCAN_THRESHOLD_KB,
    )
    opt = models.OptimizersConfigDiff(
        deleted_threshold=cond["optimizers"]["deleted_threshold"],
        vacuum_min_vector_number=cond["optimizers"]["vacuum_min_vector_number"],
        # 1 KB: indexa praticamente todo segmento, para que (quase) todos os
        # pontos vivam num grafo HNSW, como no hnswlib. Pontos em segmento
        # "plain" são achados por força bruta e nunca ficariam inalcançáveis.
        # a condição pode trocar o limiar (q_default_thr10k usa o padrão do Qdrant)
        indexing_threshold=cond.get("indexing_threshold_kb", config.INDEXING_THRESHOLD_KB),
        default_segment_number=config.DEFAULT_SEGMENT_NUMBER,
    )
    distance = models.Distance.EUCLID if config.DISTANCE_METRIC == "l2" else models.Distance.COSINE
    c.create_collection(
        config.COLLECTION,
        vectors_config=models.VectorParams(size=dim, distance=distance),
        hnsw_config=hnsw,
        optimizers_config=opt,
    )
    out = {"profile": config.PROFILE, "distance": distance.value,
           "hnsw": hnsw.model_dump(exclude_none=True), "optimizers": opt.model_dump(exclude_none=True)}
    try:  # configuração efetiva, com os padrões que o servidor preencheu
        cc = c.get_collection(config.COLLECTION).config
        out["effective"] = {"hnsw": cc.hnsw_config.model_dump(), "optimizers": cc.optimizer_config.model_dump()}
    except Exception as exc:  # a medição não depende disto
        out["effective"] = {"error": str(exc)[:200]}
    return out


def is_self_match(score: float) -> bool:
    """O resultado é o próprio vetor (distância 0)? Com Euclid o score é a
    distância (0); com Cosine é a similaridade (1)."""
    if config.DISTANCE_METRIC == "l2":
        return score == 0.0  # como sempre foi medido na campanha xiao
    return score >= 1 - 1e-6  # cosseno em float32 raramente dá exatamente 1


def upsert(c: QdrantClient, ids: np.ndarray, vectors: np.ndarray, batch: int) -> None:
    for i in range(0, len(ids), batch):
        c.upsert(
            config.COLLECTION,
            points=models.Batch(
                ids=[int(x) for x in ids[i:i + batch]],
                vectors=np.asarray(vectors[i:i + batch], dtype=np.float32).tolist(),
            ),
            wait=True,
        )


def delete(c: QdrantClient, ids: np.ndarray, batch: int) -> None:
    for i in range(0, len(ids), batch):
        c.delete(
            config.COLLECTION,
            points_selector=models.PointIdsList(points=[int(x) for x in ids[i:i + batch]]),
            wait=True,
        )


def info(c: QdrantClient) -> dict:
    ci = c.get_collection(config.COLLECTION)
    return {
        "coll_status": str(getattr(ci.status, "value", ci.status)),
        "coll_optimizer_status": str(ci.optimizer_status if not hasattr(ci.optimizer_status, "value") else ci.optimizer_status.value),
        "coll_points": ci.points_count,
        "coll_indexed_vectors": ci.indexed_vectors_count,
        "coll_segments": ci.segments_count,
    }


def wait_idle(c: QdrantClient, timeout_s: float, poll_s: float = 1.0, stable_reads: int = 2) -> tuple[float, bool]:
    """Espera o otimizador ficar ocioso (status green em `stable_reads` leituras
    seguidas). Devolve (segundos esperados, atingiu?).

    Não se usa indexed_vectors_count >= N como critério porque essa contagem
    inclui vetores deletados que ainda estão nos segmentos indexados (na
    condição no_vacuum ela seria satisfeita com pontos novos ainda sem índice).
    Com indexing_threshold = 1 KB, qualquer segmento plain não vazio dispara
    indexação e deixa a coleção yellow, então green estável basta.
    """
    t0 = time.time()
    greens = 0
    while True:
        ci = c.get_collection(config.COLLECTION)
        status = getattr(ci.status, "value", ci.status)
        greens = greens + 1 if status == "green" else 0
        if greens >= stable_reads:
            return time.time() - t0, True
        if time.time() - t0 > timeout_s:
            return time.time() - t0, False
        time.sleep(poll_s)


def existing_ids(c: QdrantClient, batch: int = 20000) -> np.ndarray:
    ids, offset = [], None
    while True:
        pts, offset = c.scroll(config.COLLECTION, limit=batch, offset=offset, with_payload=False, with_vectors=False)
        ids.extend(int(p.id) for p in pts)
        if offset is None:
            break
    return np.array(ids, dtype=np.int64)


def reconcile(c: QdrantClient, cur_id: np.ndarray, base: np.ndarray, batch: int) -> dict:
    """Deixa a coleção igual ao checkpoint depois de uma queda no meio de uma
    iteração: reinsere os ids esperados que faltam e apaga os que sobram."""
    present = existing_ids(c)
    expected = set(cur_id.tolist())
    pos = {int(v): i for i, v in enumerate(cur_id)}
    missing = np.array(sorted(expected.difference(present.tolist())), dtype=np.int64)
    extra = np.array(sorted(set(present.tolist()).difference(expected)), dtype=np.int64)
    if len(extra):
        delete(c, extra, batch)
    if len(missing):
        upsert(c, missing, base[np.array([pos[int(m)] for m in missing])], batch)
    return {"reconciled_missing": int(len(missing)), "reconciled_extra": int(len(extra))}


def freeze(c: QdrantClient) -> None:
    """Desliga todas as otimizações (indexação, merge, vacuum, healing)."""
    c.update_collection(config.COLLECTION,
                        optimizers_config=models.OptimizersConfigDiff(max_optimization_threads=0))
