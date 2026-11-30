"""
Métricas de busca, alinhadas às de Xiao et al. (2024).

| Métrica aqui              | Em Xiao et al.                                   |
|---------------------------|--------------------------------------------------|
| recall@k (k=100, ef=800)  | util::recall_score, mesma fórmula |G∩L| / (nq·k)  |
| tempo médio de consulta   | avg Query Time (tempo total / nº de consultas)   |
| inalcançáveis (q0)        | N − |searchKnn(q0, k=N, ef=N)|  (código extream) |
| inalcançáveis (união)     | idem, união de várias consultas (extensão nossa) |
| auto-busca K=1            | §V-E: dataset inteiro como consulta, K = 1       |
| curva recall × tempo (ef) | Fig. 10 e 11                                     |

Ids: no modo "alternate" o ponto de índice original i vive com id i ou i+N,
como o index_map do código dos autores. `orig = id % N` recupera o índice
original para comparar com a verdade exata.
"""
from __future__ import annotations

import time

import numpy as np
from qdrant_client import QdrantClient, models

from . import config
from .qdrant_ops import is_self_match


def _requests(vectors, k, ef):
    return [
        models.QueryRequest(
            query=np.asarray(v, dtype=np.float32).tolist(),
            limit=k,
            params=models.SearchParams(hnsw_ef=ef),
            with_payload=False,
            with_vector=False,
        )
        for v in vectors
    ]


def search_batch(c: QdrantClient, vectors: np.ndarray, k: int, ef: int, batch: int):
    """Devolve (lista de arrays de ids, lista de arrays de scores, segundos totais)."""
    ids, scores = [], []
    t0 = time.perf_counter()
    for i in range(0, len(vectors), batch):
        res = c.query_batch_points(config.COLLECTION, requests=_requests(vectors[i:i + batch], k, ef))
        for r in res:
            ids.append(np.fromiter((p.id for p in r.points), dtype=np.int64, count=len(r.points)))
            scores.append(np.fromiter((p.score for p in r.points), dtype=np.float64, count=len(r.points)))
    return ids, scores, time.perf_counter() - t0


def recall_at(ids_list, gt: np.ndarray, n: int, ks=(1, 10, 100)) -> dict:
    out = {}
    for k in ks:
        if k > gt.shape[1]:
            continue
        hits = 0
        for row, g in zip(ids_list, gt):
            pred = set((row[:k] % n).tolist())
            hits += len(pred.intersection(g[:k].tolist()))
        out[f"recall_at_{k}"] = round(hits / (len(gt) * k), 6)
    return out


def recall_and_time(c: QdrantClient, queries, gt, n, ef, k) -> dict:
    ids, _, total = search_batch(c, queries, k, ef, config.QUERY_BATCH)
    out = recall_at(ids, gt, n, ks=tuple(x for x in (1, 10, 100, k) if x <= k))
    out["query_time_avg_ms"] = round(total / len(queries) * 1000, 4)
    out["query_time_total_s"] = round(total, 3)
    return out


def latency_sample(c: QdrantClient, queries, ef, k, n_sample) -> dict:
    """Latência individual (uma consulta por chamada) para p50/p95/p99."""
    lat = []
    for v in queries[:n_sample]:
        t0 = time.perf_counter()
        c.query_points(config.COLLECTION, query=np.asarray(v, dtype=np.float32).tolist(), limit=k,
                       search_params=models.SearchParams(hnsw_ef=ef), with_payload=False)
        lat.append((time.perf_counter() - t0) * 1000)
    a = np.array(lat)
    return {
        "lat_n": len(a),
        "lat_mean_ms": round(float(a.mean()), 4),
        "lat_p50_ms": round(float(np.percentile(a, 50)), 4),
        "lat_p95_ms": round(float(np.percentile(a, 95)), 4),
        "lat_p99_ms": round(float(np.percentile(a, 99)), 4),
        "lat_max_ms": round(float(a.max()), 4),
    }


def queries_sequential(c: QdrantClient, queries, gt, n, ef, k) -> dict:
    """Recall, tempo médio e latências num único laço, uma consulta por chamada.

    É a mesma forma de medir do run_weaviate.py (queries_with_latency): o
    tempo médio de consulta e os percentis vêm das mesmas chamadas, então os
    números dos dois motores são comparáveis."""
    ids, lat = [], []
    t_all = time.perf_counter()
    for v in queries:
        t0 = time.perf_counter()
        r = c.query_points(config.COLLECTION, query=np.asarray(v, dtype=np.float32).tolist(), limit=k,
                           search_params=models.SearchParams(hnsw_ef=ef), with_payload=False)
        lat.append((time.perf_counter() - t0) * 1000)
        ids.append(np.fromiter((p.id for p in r.points), dtype=np.int64, count=len(r.points)))
    total = time.perf_counter() - t_all
    out = recall_at(ids, gt, n, ks=tuple(x for x in (1, 10, 100, k) if x <= k))
    a = np.array(lat)
    out.update({
        "query_time_avg_ms": round(total / len(queries) * 1000, 4), "query_time_total_s": round(total, 3),
        "lat_n": len(a), "lat_mean_ms": round(float(a.mean()), 4),
        "lat_p50_ms": round(float(np.percentile(a, 50)), 4),
        "lat_p95_ms": round(float(np.percentile(a, 95)), 4),
        "lat_p99_ms": round(float(np.percentile(a, 99)), 4),
        "lat_max_ms": round(float(a.max()), 4),
    })
    return out


def reachability(c: QdrantClient, queries, n: int, n_queries: int):
    """Busca exaustiva (ef = limit = N), como no código de Xiao et al.

    Devolve (métricas, ids originais inalcançáveis a partir de q0,
    ids inalcançáveis na união das consultas).
    """
    t0 = time.perf_counter()
    found_sets = []
    for v in queries[:n_queries]:
        r = c.query_points(config.COLLECTION, query=np.asarray(v, dtype=np.float32).tolist(), limit=n,
                           search_params=models.SearchParams(hnsw_ef=n), with_payload=False)
        found = np.zeros(n, dtype=bool)
        ids = np.fromiter((p.id for p in r.points), dtype=np.int64, count=len(r.points))
        found[ids % n] = True
        found_sets.append(found)
    elapsed = time.perf_counter() - t0
    q0 = found_sets[0]
    union = np.logical_or.reduce(found_sets)
    counts = [int(f.sum()) for f in found_sets]
    unreach_q0 = np.flatnonzero(~q0)
    unreach_union = np.flatnonzero(~union)
    m = {
        "reach_s": round(elapsed, 3),
        "reach_queries": len(found_sets),
        "unreach_q0": int(len(unreach_q0)),
        "unreach_q0_rate": round(len(unreach_q0) / n, 7),
        "unreach_union": int(len(unreach_union)),
        "unreach_union_rate": round(len(unreach_union) / n, 7),
        "reach_found_min": min(counts),
        "reach_found_max": max(counts),
    }
    return m, unreach_q0, unreach_union


def self_search(c: QdrantClient, base, idx: np.ndarray, cur_id: np.ndarray, n: int, ef: int, k: int = 10):
    """Cada ponto procura o próprio vetor. Falha top-1 = o próprio id não é o
    1º resultado; um resultado a distância 0 com outro id conta como
    duplicata (não como falha), porque o GIST tem vetores repetidos.
    """
    t0 = time.perf_counter()
    miss1 = miss_k = dup = 0
    failed = []
    for i in range(0, len(idx), config.QUERY_BATCH):
        chunk = idx[i:i + config.QUERY_BATCH]
        ids, scores, _ = search_batch(c, base[chunk], k, ef, config.QUERY_BATCH)
        for j, row, sc in zip(chunk, ids, scores):
            target = cur_id[j]
            if len(row) and row[0] == target:
                continue
            if len(row) and is_self_match(sc[0]):
                dup += 1
                continue
            miss1 += 1
            failed.append(int(j))
            if target not in row:
                miss_k += 1
    n_q = len(idx)
    return {
        "self_n": n_q,
        "self_miss_top1": miss1,
        "self_miss_rate_top1": round(miss1 / n_q, 7) if n_q else None,
        f"self_miss_top{k}": miss_k,
        "self_dup_hits": dup,
        "self_s": round(time.perf_counter() - t0, 3),
    }, np.array(failed, dtype=np.int64)


def ef_ladder(c: QdrantClient, queries, gt, n, efs, k) -> list[dict]:
    rows = []
    for ef in efs:
        r = recall_and_time(c, queries, gt, n, ef, k)
        r["ef"] = ef
        rows.append(r)
    return rows
