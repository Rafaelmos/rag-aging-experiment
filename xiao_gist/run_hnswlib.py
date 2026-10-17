"""
Controle positivo: o mesmo protocolo rodando no hnswlib, como no artigo.

Reproduz o código "extream" de Xiao et al. (MN-RU) com a mesma
implementação de medição usada para o Qdrant, no mesmo dataset e na mesma
máquina. Serve para mostrar que o protocolo e as métricas DETECTAM o
fenômeno quando ele existe; sem isso, um resultado nulo no Qdrant não
distingue "o Qdrant não sofre" de "o experimento não teria visto".

Diferenças em relação ao run.py (Qdrant):
  - update no lugar: mark_deleted + add_items(replace_deleted=True);
  - inalcançáveis medidos como no código do Xiao (busca com ef = N a partir
    da 1ª consulta), contando os nós visitados por um filtro;
  - a cada STRUCT_EVERY iterações, o índice é salvo e o grafo é lido
    (definição do artigo: in-degree zero em todas as camadas; e BFS a
    partir do ponto de entrada).

Uso:
    python -m xiao_gist.run_hnswlib --run-name gist_5000
    python -m xiao_gist.run_hnswlib --run-name gist_5000 --resume
"""
from __future__ import annotations

import argparse
import json
import os
import time

import hnswlib
import numpy as np
import psutil

from . import config, datasets, hnsw_graph, metrics
from .run import CsvLog, now

STRUCT_EVERY = int(os.environ.get("XG_STRUCT_EVERY", 100))
CHECKPOINT_EVERY = int(os.environ.get("XG_HNSWLIB_CHECKPOINT_EVERY", 50))
THREADS = int(os.environ.get("XG_HNSWLIB_THREADS", -1))

FIELDS = [
    "iteration", "phase", "engine", "ts_start_iso", "ts_start_epoch", "ts_end_iso", "ts_end_epoch", "iter_wall_s",
    "n_total", "n_deleted", "n_available_pool",
    "delete_s", "insert_s", "delete_ms_per_point", "insert_ms_per_point", "update_ms_per_point", "measure_s",
    "recall_at_1", "recall_at_10", "recall_at_100", "query_time_avg_ms", "query_time_total_s",
    "reach_s", "reach_queries", "unreach_q0", "unreach_q0_rate", "unreach_union", "unreach_union_rate",
    "reach_found_min", "reach_found_max", "unreach_new", "unreach_recovered", "unreach_persistent", "unreach_ever",
    "self_n", "self_miss_top1", "self_miss_rate_top1", "self_miss_top10", "self_dup_hits", "self_s",
    "struct_n_active", "struct_n_deleted_slots", "struct_unreach_indeg0", "struct_unreach_indeg0_rate",
    "struct_unreach_bfs", "struct_unreach_bfs_rate", "struct_indeg0_mean", "struct_indeg0_p5",
    "struct_frac_indeg0_le1", "struct_outdeg0_mean", "struct_maxlevel", "struct_s",
    "client_rss_mb",
]


def knn(index, vectors, k, ef):
    index.set_ef(ef)
    t0 = time.perf_counter()
    labels, dists = index.knn_query(np.asarray(vectors, dtype=np.float32), k=k, num_threads=THREADS)
    return labels.astype(np.int64), dists, time.perf_counter() - t0


def reach_count(index, q, n):
    """Nós alcançados por uma busca com ef = N (o filtro é chamado uma vez
    para cada nó não deletado que a busca visita)."""
    seen = np.zeros(2 * n, dtype=bool)

    def visit(label):
        seen[label] = True
        return True

    index.set_ef(n)
    index.knn_query(np.asarray(q, dtype=np.float32)[None, :], k=1, num_threads=1, filter=visit)
    found = np.zeros(n, dtype=bool)
    found[np.flatnonzero(seen) % n] = True
    return found


def measure(index, ds, it, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure):
    n = ds.n
    row = {}
    t0 = time.perf_counter()
    labels, _, total = knn(index, ds.queries, config.RECALL_K, config.SEARCH_EF)
    row.update(metrics.recall_at(list(labels), ds.groundtruth, n, ks=(1, 10, 100)))
    row["query_time_avg_ms"] = round(total / len(ds.queries) * 1000, 4)
    row["query_time_total_s"] = round(total, 3)

    t1 = time.perf_counter()
    found = [reach_count(index, q, n) for q in ds.queries[:config.REACH_QUERIES]]
    q0 = found[0]
    union = np.logical_or.reduce(found)
    unreach_q0 = np.flatnonzero(~q0)
    row.update({
        "reach_s": round(time.perf_counter() - t1, 3), "reach_queries": len(found),
        "unreach_q0": int(len(unreach_q0)), "unreach_q0_rate": round(len(unreach_q0) / n, 7),
        "unreach_union": int((~union).sum()), "unreach_union_rate": round(int((~union).sum()) / n, 7),
        "reach_found_min": min(int(f.sum()) for f in found), "reach_found_max": max(int(f.sum()) for f in found),
    })
    cur = ~q0
    row["unreach_new"] = int((cur & ~prev_unreach).sum())
    row["unreach_recovered"] = int((~cur & prev_unreach).sum())
    row["unreach_persistent"] = int((cur & prev_unreach).sum())
    ever_unreach |= cur
    row["unreach_ever"] = int(ever_unreach.sum())
    prev_unreach[:] = cur
    if it % config.SAVE_UNREACHABLE_EVERY == 0:
        d = os.path.join(out_dir, "unreachable_sets")
        os.makedirs(d, exist_ok=True)
        np.savez_compressed(os.path.join(d, f"it{it:05d}.npz"), q0=unreach_q0.astype(np.int32),
                            union=np.flatnonzero(~union).astype(np.int32))

    if config.SELF_SAMPLE and it % config.SELF_SAMPLE_EVERY == 0:
        t2 = time.perf_counter()
        idx = rng_measure.choice(n, size=min(config.SELF_SAMPLE, n), replace=False)
        lab, dist, _ = knn(index, ds.base[idx], 10, config.SEARCH_EF)
        hit1 = lab[:, 0] == cur_id[idx]
        dup = (~hit1) & (dist[:, 0] == 0)
        miss1 = (~hit1) & ~dup
        miss10 = miss1 & ~(lab == cur_id[idx][:, None]).any(1)
        row.update({"self_n": len(idx), "self_miss_top1": int(miss1.sum()),
                    "self_miss_rate_top1": round(float(miss1.mean()), 7), "self_miss_top10": int(miss10.sum()),
                    "self_dup_hits": int(dup.sum()), "self_s": round(time.perf_counter() - t2, 3)})

    ts, iso = now()
    if config.EF_LADDER_EVERY and it % config.EF_LADDER_EVERY == 0:
        for ef in config.EF_LADDER:
            lab, _, tt = knn(index, ds.queries, config.RECALL_K, ef)
            r = metrics.recall_at(list(lab), ds.groundtruth, n, ks=(1, 10, 100))
            ef_log.write({"iteration": it, "ts_iso": iso, "ts_epoch": ts, "ef": ef, **r,
                          "query_time_avg_ms": round(tt / len(ds.queries) * 1000, 4), "query_time_total_s": round(tt, 3)})

    if STRUCT_EVERY and it % STRUCT_EVERY == 0:
        t3 = time.perf_counter()
        tmp = os.path.join(out_dir, "struct_tmp_index.bin")
        index.save_index(tmp)
        row.update(hnsw_graph.metrics(tmp))
        os.remove(tmp)
        row["struct_s"] = round(time.perf_counter() - t3, 3)

    row["client_rss_mb"] = round(psutil.Process().memory_info().rss / 1e6, 3)
    row["measure_s"] = round(time.perf_counter() - t0, 3)
    return row, unreach_q0


def main():
    ap = argparse.ArgumentParser(description="Controle positivo: protocolo de Xiao et al. no hnswlib")
    ap.add_argument("--run-name", default="gist")
    ap.add_argument("--iterations", type=int, default=config.ITERATIONS)
    ap.add_argument("--n-base", type=int, default=config.N_BASE)
    ap.add_argument("--n-queries", type=int, default=config.N_QUERIES)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    out_dir = os.path.join(config.OUTPUT_ROOT, args.run_name, "hnswlib")
    os.makedirs(out_dir, exist_ok=True)
    ckpt = os.path.join(out_dir, "checkpoint.npz")
    idx_path = os.path.join(out_dir, "checkpoint_index.bin")
    if not args.resume and os.path.exists(ckpt):
        raise SystemExit(f"{out_dir} já tem uma execução; use --resume ou outro --run-name")
    if not args.resume:
        for f in ("iterations.csv", "ef_ladder.csv"):
            if os.path.exists(os.path.join(out_dir, f)):
                os.remove(os.path.join(out_dir, f))

    ds = datasets.load(config.DATASET_DIR, config.BASE_FILE, config.QUERY_FILE, config.GROUNDTRUTH_FILE,
                       args.n_base, args.n_queries, config.RECALL_K)
    n = ds.n
    print(f"[hnswlib] N={n}, dim={ds.dim}, consultas={len(ds.queries)}, iterações={args.iterations}")
    it_log = CsvLog(os.path.join(out_dir, "iterations.csv"), FIELDS)
    ef_log = CsvLog(os.path.join(out_dir, "ef_ladder.csv"),
                    ["iteration", "ts_iso", "ts_epoch", "ef", "recall_at_1", "recall_at_10", "recall_at_100",
                     "query_time_avg_ms", "query_time_total_s"])
    rng = np.random.default_rng(config.RANDOM_SEED)
    rng_measure = np.random.default_rng(config.RANDOM_SEED + 1)
    index = hnswlib.Index(space="l2", dim=ds.dim)

    if args.resume and os.path.exists(ckpt):
        ck = np.load(ckpt)
        start = int(ck["iteration"]) + 1
        cur_id, available = ck["cur_id"].copy(), ck["available"].copy()
        prev_unreach, ever_unreach = ck["prev_unreach"].copy(), ck["ever_unreach"].copy()
        rng.bit_generator.state = json.loads(str(ck["rng_state"]))
        rng_measure.bit_generator.state = json.loads(str(ck["rng_measure_state"]))
        index.load_index(idx_path, max_elements=n, allow_replace_deleted=True)
        print(f"[hnswlib] retomando na iteração {start}")
    else:
        index.init_index(max_elements=n, M=config.HNSW_M, ef_construction=config.HNSW_EF_CONSTRUCT,
                         random_seed=config.RANDOM_SEED, allow_replace_deleted=True)
        t0 = time.time()
        index.add_items(np.asarray(ds.base, dtype=np.float32), np.arange(n), num_threads=THREADS)
        build_s = time.time() - t0
        with open(os.path.join(out_dir, "run_metadata.json"), "w") as f:
            json.dump({"engine": "hnswlib", "hnswlib_version": getattr(hnswlib, "__version__", None),
                       "dataset": ds.source, "initial_build_s": build_s,
                       "params": {k: getattr(config, k) for k in dir(config) if k.isupper() and k != "CONDITIONS"},
                       "threads": THREADS, "struct_every": STRUCT_EVERY}, f, indent=2, default=str)
        print(f"[hnswlib] construção {build_s:.1f}s")
        cur_id = np.arange(n, dtype=np.int64)
        available = np.ones(n, dtype=bool)
        prev_unreach = np.zeros(n, dtype=bool)
        ever_unreach = np.zeros(n, dtype=bool)
        ts, iso = now()
        row, uq0 = measure(index, ds, 0, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure)
        available[uq0] = False
        te, isoe = now()
        row.update({"iteration": 0, "phase": "baseline", "engine": "hnswlib", "ts_start_iso": iso,
                    "ts_start_epoch": ts, "ts_end_iso": isoe, "ts_end_epoch": te, "iter_wall_s": round(te - ts, 3),
                    "n_total": n, "n_deleted": 0, "n_available_pool": int(available.sum())})
        it_log.write(row)
        start = 1

    def checkpoint(it):
        index.save_index(idx_path + ".tmp")
        os.replace(idx_path + ".tmp", idx_path)
        np.savez_compressed(ckpt + ".tmp.npz", iteration=it, cur_id=cur_id, available=available,
                            prev_unreach=prev_unreach, ever_unreach=ever_unreach,
                            rng_state=json.dumps(rng.bit_generator.state),
                            rng_measure_state=json.dumps(rng_measure.bit_generator.state))
        os.replace(ckpt + ".tmp.npz", ckpt)

    if start == 1:
        checkpoint(0)
    n_del_target = int(n * config.DELETE_FRACTION)
    for it in range(start, args.iterations + 1):
        ts, iso = now()
        pool = np.flatnonzero(available)
        n_del = min(n_del_target, len(pool))
        if n_del == 0:
            break
        sel = rng.choice(pool, size=n_del, replace=False)
        old_ids = cur_id[sel]
        new_ids = np.where(old_ids < n, old_ids + n, old_ids - n)
        t0 = time.perf_counter()
        for lab in old_ids:
            index.mark_deleted(int(lab))
        delete_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        index.add_items(np.asarray(ds.base[sel], dtype=np.float32), new_ids, num_threads=THREADS, replace_deleted=True)
        insert_s = time.perf_counter() - t0
        cur_id[sel] = new_ids
        row, uq0 = measure(index, ds, it, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure)
        available[uq0] = False
        te, isoe = now()
        row.update({
            "iteration": it, "phase": "churn", "engine": "hnswlib", "ts_start_iso": iso, "ts_start_epoch": ts,
            "ts_end_iso": isoe, "ts_end_epoch": te, "iter_wall_s": round(te - ts, 3),
            "n_total": n, "n_deleted": n_del, "n_available_pool": int(available.sum()),
            "delete_s": round(delete_s, 4), "insert_s": round(insert_s, 4),
            "delete_ms_per_point": round(delete_s / n_del * 1000, 5),
            "insert_ms_per_point": round(insert_s / n_del * 1000, 5),
            "update_ms_per_point": round((delete_s + insert_s) / n_del * 1000, 5),
        })
        it_log.write(row)
        if it % CHECKPOINT_EVERY == 0 or it == args.iterations:
            checkpoint(it)
        print(f"[hnswlib] it {it}/{args.iterations}  recall@{config.RECALL_K}={row.get(f'recall_at_{config.RECALL_K}')}  "
              f"unreach_q0={row['unreach_q0']}  struct_bfs={row.get('struct_unreach_bfs')}  "
              f"wall={row['iter_wall_s']}s", flush=True)


if __name__ == "__main__":
    main()
