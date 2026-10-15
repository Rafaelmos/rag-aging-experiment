"""
Leitura dos arquivos TEXMEX (.fvecs / .ivecs) e verdade exata.

Formato .fvecs: cada vetor é gravado como um int32 com a dimensão d seguido de
d float32. O .ivecs é igual, com int32 no lugar de float32. Os arquivos são
mapeados em memória (np.memmap) para não duplicar os ~3,8 GB do GIST1M.
"""
from __future__ import annotations

import os
import time

import numpy as np


def _read_vecs(path: str, dtype) -> np.ndarray:
    raw = np.memmap(path, dtype=np.int32, mode="r")
    if raw.size == 0:
        raise ValueError(f"arquivo vazio: {path}")
    dim = int(raw[0])
    rows = raw.size // (dim + 1)
    mat = raw.reshape(rows, dim + 1)
    if not np.all(mat[: min(rows, 1000), 0] == dim):
        raise ValueError(f"cabeçalho inconsistente em {path}: dimensão variável")
    body = mat[:, 1:]
    return body.view(dtype) if dtype != np.int32 else body


def read_fvecs(path: str) -> np.ndarray:
    return _read_vecs(path, np.float32)


def read_ivecs(path: str) -> np.ndarray:
    return _read_vecs(path, np.int32)


def write_fvecs(path: str, data: np.ndarray) -> None:
    data = np.ascontiguousarray(data, dtype=np.float32)
    n, d = data.shape
    out = np.empty((n, d + 1), dtype=np.int32)
    out[:, 0] = d
    out[:, 1:] = data.view(np.int32)
    out.tofile(path)


def write_ivecs(path: str, data: np.ndarray) -> None:
    data = np.ascontiguousarray(data, dtype=np.int32)
    n, d = data.shape
    out = np.empty((n, d + 1), dtype=np.int32)
    out[:, 0] = d
    out[:, 1:] = data
    out.tofile(path)


def brute_force_knn(base: np.ndarray, queries: np.ndarray, k: int, chunk: int = 20_000) -> np.ndarray:
    """k vizinhos exatos (L2) de cada consulta. Usado quando N_BASE < tamanho total."""
    q = np.asarray(queries, dtype=np.float32)
    qn = (q * q).sum(1)[:, None]
    best_d = np.full((len(q), k), np.inf, dtype=np.float32)
    best_i = np.full((len(q), k), -1, dtype=np.int64)
    for start in range(0, len(base), chunk):
        b = np.asarray(base[start:start + chunk], dtype=np.float32)
        d = qn + (b * b).sum(1)[None, :] - 2.0 * q @ b.T
        cand_d = np.concatenate([best_d, d], axis=1)
        cand_i = np.concatenate([best_i, np.arange(start, start + len(b))[None, :].repeat(len(q), 0)], axis=1)
        part = np.argpartition(cand_d, k - 1, axis=1)[:, :k]
        best_d = np.take_along_axis(cand_d, part, 1)
        best_i = np.take_along_axis(cand_i, part, 1)
    order = np.argsort(best_d, axis=1)
    return np.take_along_axis(best_i, order, 1).astype(np.int32)


class Dataset:
    """Base, consultas e verdade exata, já recortados para N_BASE/N_QUERIES."""

    def __init__(self, base: np.ndarray, queries: np.ndarray, groundtruth: np.ndarray, source: dict):
        self.base = base
        self.queries = queries
        self.groundtruth = groundtruth
        self.source = source

    @property
    def n(self) -> int:
        return len(self.base)

    @property
    def dim(self) -> int:
        return self.base.shape[1]


def load(dataset_dir: str, base_file: str, query_file: str, gt_file: str,
         n_base: int = 0, n_queries: int = 0, k: int = 100) -> Dataset:
    base_path = os.path.join(dataset_dir, base_file)
    query_path = os.path.join(dataset_dir, query_file)
    gt_path = os.path.join(dataset_dir, gt_file)
    base = read_fvecs(base_path)
    queries = read_fvecs(query_path)
    full_n = len(base)
    if n_base and n_base < full_n:
        base = base[:n_base]
    if n_queries and n_queries < len(queries):
        queries = queries[:n_queries]

    source = {
        "base_path": os.path.abspath(base_path),
        "query_path": os.path.abspath(query_path),
        "n_base_file": full_n,
        "n_base_used": len(base),
        "n_queries_used": len(queries),
        "dim": int(base.shape[1]),
    }

    gt = None
    if len(base) == full_n and os.path.exists(gt_path):
        gt = read_ivecs(gt_path)[: len(queries)]
        if gt.shape[1] < k:
            raise ValueError(f"groundtruth tem só {gt.shape[1]} vizinhos; RECALL_K={k}")
        gt = np.asarray(gt[:, :k])
        source["groundtruth"] = os.path.abspath(gt_path)
    else:
        cache = os.path.join(dataset_dir, f"gt_n{len(base)}_q{len(queries)}_k{k}.ivecs")
        if os.path.exists(cache):
            gt = np.asarray(read_ivecs(cache))
            source["groundtruth"] = os.path.abspath(cache)
        else:
            t0 = time.time()
            print(f"[dataset] calculando verdade exata por força bruta ({len(queries)} consultas x {len(base)} vetores)...")
            gt = brute_force_knn(base, queries, k)
            write_ivecs(cache, gt)
            print(f"[dataset] pronto em {time.time() - t0:.1f}s -> {cache}")
            source["groundtruth"] = os.path.abspath(cache) + " (força bruta)"
    return Dataset(base, queries, gt, source)


def make_synthetic(dataset_dir: str, n: int = 20000, nq: int = 200, dim: int = 960, seed: int = 0,
                   base_file: str = "gist_base.fvecs", query_file: str = "gist_query.fvecs") -> None:
    """Gera um dataset sintético no formato TEXMEX, só para testar o pipeline.

    Vetores com estrutura de clusters (não uniforme) para que o HNSW se
    comporte de modo mais próximo de dados reais. NÃO usar como resultado.
    """
    os.makedirs(dataset_dir, exist_ok=True)
    rng = np.random.default_rng(seed)
    centers = rng.standard_normal((64, dim)).astype(np.float32) * 3
    lab = rng.integers(0, len(centers), n + nq)
    x = centers[lab] + rng.standard_normal((n + nq, dim)).astype(np.float32)
    x = np.abs(x) / 10.0  # GIST tem componentes não negativas
    write_fvecs(os.path.join(dataset_dir, base_file), x[:n])
    write_fvecs(os.path.join(dataset_dir, query_file), x[n:])
