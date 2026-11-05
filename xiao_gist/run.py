"""
Laço principal do experimento v7: protocolo de Xiao et al. (2024) no Qdrant.

Uma execução = uma condição do otimizador (default, no_healing, no_vacuum).
Cada iteração:
  1. escolhe 5 % dos N pontos entre os que ainda eram alcançáveis;
  2. deleta esses pontos;
  3. reinsere os mesmos vetores (id alterna entre i e i+N, como no MN-RU);
  4. espera o otimizador ficar ocioso (opcional, padrão sim);
  5. mede tudo e grava uma linha em iterations.csv.

Uso:
    python -m xiao_gist.run --condition default --run-name gist_5000
    python -m xiao_gist.run --condition default --run-name gist_5000 --resume
    python -m xiao_gist.run --condition default --run-name smoke --n-base 20000 --iterations 20

Saída em data/xiao_gist/<run-name>/<condition>/.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

import numpy as np

from . import config, datasets, metrics, qdrant_ops, system_stats, telemetry

CORE_FIELDS = [
    "iteration", "phase", "ts_start_iso", "ts_start_epoch", "ts_end_iso", "ts_end_epoch", "iter_wall_s",
    "n_total", "n_deleted", "n_available_pool",
    "delete_s", "insert_s", "delete_ms_per_point", "insert_ms_per_point", "update_ms_per_point",
    "wait_optimizer_s", "wait_optimizer_ok", "measure_s",
    "recall_at_1", "recall_at_10", "recall_at_100", "query_time_avg_ms", "query_time_total_s",
    "lat_n", "lat_mean_ms", "lat_p50_ms", "lat_p95_ms", "lat_p99_ms", "lat_max_ms",
    "reach_s", "reach_queries", "unreach_q0", "unreach_q0_rate", "unreach_union", "unreach_union_rate",
    "reach_found_min", "reach_found_max",
    "unreach_new", "unreach_recovered", "unreach_persistent", "unreach_ever",
    "self_n", "self_miss_top1", "self_miss_rate_top1", "self_miss_top10", "self_dup_hits", "self_s",
    "coll_status", "coll_optimizer_status", "coll_points", "coll_indexed_vectors", "coll_segments",
]
FIELDS = CORE_FIELDS + telemetry.FIELDS + system_stats.FIELDS + ["telemetry_error", "metrics_error"]


def now():
    t = time.time()
    return t, datetime.fromtimestamp(t, timezone.utc).isoformat()


class CsvLog:
    def __init__(self, path, fields):
        new = not os.path.exists(path)
        self.f = open(path, "a", newline="")
        self.w = csv.DictWriter(self.f, fieldnames=fields, extrasaction="ignore")
        if new:
            self.w.writeheader()

    def write(self, row):
        self.w.writerow(row)
        self.f.flush()
        os.fsync(self.f.fileno())

    def close(self):
        if not self.f.closed:
            self.f.close()


def parse_args():
    p = argparse.ArgumentParser(description="Protocolo de Xiao et al. no Qdrant (GIST1M)")
    p.add_argument("--condition", required=True, choices=sorted(config.CONDITIONS))
    p.add_argument("--run-name", default="gist")
    p.add_argument("--iterations", type=int, default=config.ITERATIONS)
    p.add_argument("--n-base", type=int, default=config.N_BASE)
    p.add_argument("--n-queries", type=int, default=config.N_QUERIES)
    p.add_argument("--resume", action="store_true", help="continua do último checkpoint")
    p.add_argument("--no-wait-optimizer", action="store_true")
    return p.parse_args()


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    except Exception:
        return None


def server_info():
    try:
        with urllib.request.urlopen(f"http://{config.QDRANT_HOST}:{config.QDRANT_HTTP_PORT}/", timeout=10) as r:
            root = json.load(r)
        with urllib.request.urlopen(f"http://{config.QDRANT_HOST}:{config.QDRANT_HTTP_PORT}/telemetry", timeout=10) as r:
            app = json.load(r)["result"].get("app", {})
        return {"root": root, "app": app}
    except Exception as exc:
        return {"error": str(exc)}


def write_metadata(out_dir, args, ds, coll_cfg, extra):
    import psutil
    meta = {
        "experiment": "v7 xiao_gist",
        "condition": args.condition,
        "condition_spec": config.CONDITIONS[args.condition],
        "collection_config": coll_cfg,
        "dataset": ds.source,
        "params": {k: getattr(config, k) for k in dir(config) if k.isupper() and k != "CONDITIONS"},
        "iterations_requested": args.iterations,
        "server": server_info(),
        "host": {
            "platform": platform.platform(),
            "python": sys.version,
            "cpu_logical": psutil.cpu_count(),
            "cpu_physical": psutil.cpu_count(logical=False),
            "ram_gb": round(psutil.virtual_memory().total / 1e9, 2),
        },
        "git_commit": git_commit(),
        "written_at": datetime.now(timezone.utc).isoformat(),
    }
    meta.update(extra)
    path = os.path.join(out_dir, "run_metadata.json")
    old = {}
    if os.path.exists(path):
        with open(path) as f:
            old = json.load(f)
        for key in ("collection_config", "initial_load_s", "initial_index_s", "initial_index_ok"):
            if meta.get(key) is None and key in old:
                meta[key] = old[key]  # retomada: preserva o que foi medido na 1ª sessão
        meta["previous_sessions"] = old.get("previous_sessions", []) + [
            {k: old.get(k) for k in ("written_at", "iterations_requested", "git_commit")}]
    with open(path, "w") as f:
        json.dump(meta, f, indent=2, default=str)


def save_checkpoint(path, it, cur_id, available, prev_unreach, ever_unreach, rng, rng_measure):
    tmp = path + ".tmp.npz"
    np.savez_compressed(tmp, iteration=it, cur_id=cur_id, available=available,
                        prev_unreach=prev_unreach, ever_unreach=ever_unreach,
                        rng_state=json.dumps(rng.bit_generator.state),
                        rng_measure_state=json.dumps(rng_measure.bit_generator.state))
    os.replace(tmp, path)


def measure(c, ds, it, cur_id, prev_unreach, ever_unreach, tel_state, out_dir, ef_log, self_log, rng_measure):
    n = ds.n
    row = {}
    t0 = time.perf_counter()
    row.update(qdrant_ops.info(c))
    row.update(metrics.recall_and_time(c, ds.queries, ds.groundtruth, n, config.SEARCH_EF, config.RECALL_K))
    row.update(metrics.latency_sample(c, ds.queries, config.SEARCH_EF, config.RECALL_K, config.LATENCY_SAMPLE))

    unreach_q0 = None
    if it % config.REACH_EVERY == 0:
        m, unreach_q0, unreach_union = metrics.reachability(c, ds.queries, n, config.REACH_QUERIES)
        row.update(m)
        cur = np.zeros(n, dtype=bool)
        cur[unreach_q0] = True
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
                                union=unreach_union.astype(np.int32))

    if config.SELF_SAMPLE and it % config.SELF_SAMPLE_EVERY == 0:
        idx = rng_measure.choice(n, size=min(config.SELF_SAMPLE, n), replace=False)
        m, _ = metrics.self_search(c, ds.base, idx, cur_id, n, config.SEARCH_EF)
        row.update(m)

    ts, iso = now()
    if config.SELF_FULL_EVERY and it % config.SELF_FULL_EVERY == 0:
        m, failed = metrics.self_search(c, ds.base, np.arange(n), cur_id, n, config.SEARCH_EF)
        self_log.write({"iteration": it, "ts_iso": iso, "ts_epoch": ts, **m})
        d = os.path.join(out_dir, "self_search_failures")
        os.makedirs(d, exist_ok=True)
        np.save(os.path.join(d, f"it{it:05d}.npy"), failed.astype(np.int32))

    if config.EF_LADDER_EVERY and it % config.EF_LADDER_EVERY == 0:
        for r in metrics.ef_ladder(c, ds.queries, ds.groundtruth, n, config.EF_LADDER, config.RECALL_K):
            ef_log.write({"iteration": it, "ts_iso": iso, "ts_epoch": ts, **r})

    row.update(telemetry.fetch(config.QDRANT_HOST, config.QDRANT_HTTP_PORT, config.COLLECTION, tel_state))
    row.update(system_stats.fetch(config.QDRANT_STORAGE_DIR))
    row["measure_s"] = round(time.perf_counter() - t0, 3)
    return row, unreach_q0


def main():
    args = parse_args()
    if args.no_wait_optimizer:
        config.WAIT_OPTIMIZER = False
    out_dir = os.path.join(config.OUTPUT_ROOT, args.run_name, args.condition)
    os.makedirs(out_dir, exist_ok=True)
    ckpt_path = os.path.join(out_dir, "checkpoint.npz")

    ds = datasets.load(config.DATASET_DIR, config.BASE_FILE, config.QUERY_FILE, config.GROUNDTRUTH_FILE,
                       args.n_base, args.n_queries, config.RECALL_K)
    n = ds.n
    print(f"[run] {args.condition}: N={n}, dim={ds.dim}, consultas={len(ds.queries)}, iterações={args.iterations}")

    if not args.resume and os.path.exists(ckpt_path):
        sys.exit(f"[run] {out_dir} já tem uma execução; use --resume ou outro --run-name")
    if not args.resume:
        for f in ("iterations.csv", "ef_ladder.csv", "self_search_full.csv"):
            if os.path.exists(os.path.join(out_dir, f)):
                os.remove(os.path.join(out_dir, f))  # sobra de uma tentativa que não passou do baseline

    c = qdrant_ops.client()
    tel_state = telemetry.new_state()
    it_log = CsvLog(os.path.join(out_dir, "iterations.csv"), FIELDS)
    ef_log = CsvLog(os.path.join(out_dir, "ef_ladder.csv"),
                    ["iteration", "ts_iso", "ts_epoch", "ef", "recall_at_1", "recall_at_10", "recall_at_100",
                     "query_time_avg_ms", "query_time_total_s"])
    self_log = CsvLog(os.path.join(out_dir, "self_search_full.csv"),
                      ["iteration", "ts_iso", "ts_epoch", "self_n", "self_miss_top1", "self_miss_rate_top1",
                       "self_miss_top10", "self_dup_hits", "self_s"])

    # Geradores separados: a sequência de deleções não depende das opções de
    # medição (amostra da auto-busca), então duas execuções com medições
    # diferentes deletam exatamente os mesmos pontos.
    rng = np.random.default_rng(config.RANDOM_SEED)
    rng_measure = np.random.default_rng(config.RANDOM_SEED + 1)
    if args.resume and os.path.exists(ckpt_path):
        ck = np.load(ckpt_path, allow_pickle=False)
        start_it = int(ck["iteration"]) + 1
        cur_id = ck["cur_id"].copy()
        available = ck["available"].copy()
        prev_unreach = ck["prev_unreach"].copy()
        ever_unreach = ck["ever_unreach"].copy()
        rng.bit_generator.state = json.loads(str(ck["rng_state"]))
        rng_measure.bit_generator.state = json.loads(str(ck["rng_measure_state"]))
        # Uma queda no meio da iteração deixa a coleção entre dois estados
        # (delete feito, reinserção não). A iteração interrompida é refeita
        # do zero: a coleção volta ao estado do checkpoint.
        rec = qdrant_ops.reconcile(c, cur_id, ds.base, config.UPSERT_BATCH)
        if rec["reconciled_missing"] or rec["reconciled_extra"]:
            print(f"[run] coleção reconciliada com o checkpoint: {rec}")
            qdrant_ops.wait_idle(c, timeout_s=config.WAIT_OPTIMIZER_TIMEOUT_S)
        print(f"[run] retomando na iteração {start_it}")
        telemetry.fetch(config.QDRANT_HOST, config.QDRANT_HTTP_PORT, config.COLLECTION, tel_state)
        write_metadata(out_dir, args, ds, None, {"resumed_at_iteration": start_it, **rec})
    else:
        coll_cfg = qdrant_ops.create_collection(c, ds.dim, args.condition, recreate=True)
        telemetry.fetch(config.QDRANT_HOST, config.QDRANT_HTTP_PORT, config.COLLECTION, tel_state)
        t0 = time.time()
        qdrant_ops.upsert(c, np.arange(n), ds.base, config.UPSERT_BATCH)
        load_s = time.time() - t0
        build_s, ok = qdrant_ops.wait_idle(c, timeout_s=24 * 3600)
        print(f"[run] carga {load_s:.1f}s, indexação {build_s:.1f}s (ok={ok})")
        if config.CONDITIONS[args.condition].get("freeze_after_build"):
            qdrant_ops.freeze(c)
            coll_cfg["frozen_after_build"] = True
            print("[run] otimizações desligadas (max_optimization_threads = 0)")
        write_metadata(out_dir, args, ds, coll_cfg, {"initial_load_s": load_s, "initial_index_s": build_s,
                                                     "initial_index_ok": ok})
        cur_id = np.arange(n, dtype=np.int64)
        available = np.ones(n, dtype=bool)
        prev_unreach = np.zeros(n, dtype=bool)
        ever_unreach = np.zeros(n, dtype=bool)
        ts, iso = now()
        row, unreach_q0 = measure(c, ds, 0, cur_id, prev_unreach, ever_unreach, tel_state, out_dir,
                                  ef_log, self_log, rng_measure)
        if unreach_q0 is not None:
            available[unreach_q0] = False
        te, isoe = now()
        row.update({"iteration": 0, "phase": "baseline", "ts_start_iso": iso, "ts_start_epoch": ts,
                    "ts_end_iso": isoe, "ts_end_epoch": te, "iter_wall_s": round(te - ts, 3),
                    "n_total": n, "n_deleted": 0, "n_available_pool": int(available.sum())})
        it_log.write(row)
        save_checkpoint(ckpt_path, 0, cur_id, available, prev_unreach, ever_unreach, rng, rng_measure)
        start_it = 1

    n_del_target = int(n * config.DELETE_FRACTION)
    for it in range(start_it, args.iterations + 1):
        ts, iso = now()
        pool = np.flatnonzero(available)
        n_del = min(n_del_target, len(pool))
        if n_del == 0:
            print("[run] nenhum ponto alcançável restante; encerrando")
            break
        sel = rng.choice(pool, size=n_del, replace=False)
        old_ids = cur_id[sel]
        if config.ID_MODE == "alternate":
            new_ids = np.where(old_ids < n, old_ids + n, old_ids - n)
        else:
            new_ids = old_ids.copy()

        t0 = time.perf_counter()
        qdrant_ops.delete(c, old_ids, config.DELETE_BATCH)
        delete_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        qdrant_ops.upsert(c, new_ids, ds.base[sel], config.UPSERT_BATCH)
        insert_s = time.perf_counter() - t0
        cur_id[sel] = new_ids

        wait_s, wait_ok = (0.0, None)
        if config.WAIT_OPTIMIZER and config.CONDITIONS[args.condition].get("wait_optimizer", True):
            wait_s, wait_ok = qdrant_ops.wait_idle(c, timeout_s=config.WAIT_OPTIMIZER_TIMEOUT_S)

        row, unreach_q0 = measure(c, ds, it, cur_id, prev_unreach, ever_unreach, tel_state, out_dir,
                                  ef_log, self_log, rng_measure)
        if unreach_q0 is not None:
            # [Xiao, código extream] pontos não encontrados saem do conjunto
            # elegível para deleção e não voltam a ele.
            available[unreach_q0] = False
        te, isoe = now()
        row.update({
            "iteration": it, "phase": "churn", "ts_start_iso": iso, "ts_start_epoch": ts,
            "ts_end_iso": isoe, "ts_end_epoch": te, "iter_wall_s": round(te - ts, 3),
            "n_total": n, "n_deleted": n_del, "n_available_pool": int(available.sum()),
            "delete_s": round(delete_s, 4), "insert_s": round(insert_s, 4),
            "delete_ms_per_point": round(delete_s / n_del * 1000, 5),
            "insert_ms_per_point": round(insert_s / n_del * 1000, 5),
            "update_ms_per_point": round((delete_s + insert_s) / n_del * 1000, 5),
            "wait_optimizer_s": round(wait_s, 3), "wait_optimizer_ok": wait_ok,
        })
        it_log.write(row)
        save_checkpoint(ckpt_path, it, cur_id, available, prev_unreach, ever_unreach, rng, rng_measure)
        print(f"[run] it {it}/{args.iterations}  recall@{config.RECALL_K}={row.get(f'recall_at_{config.RECALL_K}')}  "
              f"unreach_q0={row.get('unreach_q0')}  update={row['update_ms_per_point']}ms/pt  "
              f"wait={row['wait_optimizer_s']}s  wall={row['iter_wall_s']}s", flush=True)


if __name__ == "__main__":
    main()
