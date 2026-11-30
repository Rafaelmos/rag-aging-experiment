"""
Laço principal do experimento v7: protocolo de Xiao et al. (2024) no Qdrant.

Uma execução = uma condição do otimizador (default, no_healing, no_vacuum).
Cada iteração:
  1. escolhe 5 % dos N pontos entre os que ainda eram alcançáveis;
  2. deleta esses pontos;
  3. reinsere os mesmos vetores (id alterna entre i e i+N, como no MN-RU);
  4. espera o otimizador ficar ocioso (opcional, padrão sim);
  5. mede tudo e grava uma linha em iterations.csv.

Experimento equivalente ao principal do Weaviate (ver run_q24.sh):
    --condition q_default | q_control   (Qdrant padrão sem esperar o otimizador / controle sem churn)
    --duration-hours H   roda H horas (conta do início original, inclusive após retomada)

Execução em fases (rejuvenescimento periódico, ver run_rejuv_qdrant.sh):
    --segment-hours H   roda H horas contadas do início DESTA fase
    --phase-label X     grava X na coluna `phase` das iterações desta fase
    --no-churn          só mede, sem deletar nem reinserir
    --rebuild           na retomada, apaga a coleção e recarrega os N pontos atuais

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
    "iteration", "phase", "engine", "condition", "ts_start_iso", "ts_start_epoch", "ts_end_iso", "ts_end_epoch", "iter_wall_s",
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
    p.add_argument("--duration-hours", type=float, default=0.0,
                   help="parar após este tempo desde o início da execução (0 = só pelo nº de iterações)")
    p.add_argument("--segment-hours", type=float, default=0.0,
                   help="parar após este tempo desde o início desta fase (ver --phase-label)")
    p.add_argument("--phase-label", default="", help="rótulo gravado na coluna `phase` desta fase")
    p.add_argument("--no-churn", action="store_true", help="só mede, sem deletar nem reinserir")
    p.add_argument("--rebuild", action="store_true",
                   help="na retomada, apaga a coleção e recarrega os pontos atuais; exige --resume e --phase-label")
    a = p.parse_args()
    if a.rebuild and not (a.resume and a.phase_label):
        p.error("--rebuild exige --resume e --phase-label")
    return a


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
        "profile": config.PROFILE,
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


def save_checkpoint(path, it, cur_id, available, prev_unreach, ever_unreach, rng, rng_measure,
                    run_start=None, seg_label="", seg_start=None):
    tmp = path + ".tmp.npz"
    np.savez_compressed(tmp, iteration=it, cur_id=cur_id, available=available,
                        prev_unreach=prev_unreach, ever_unreach=ever_unreach,
                        run_start_epoch=run_start if run_start is not None else time.time(),
                        segment_label=seg_label,
                        segment_start_epoch=seg_start if seg_start is not None else time.time(),
                        rng_state=json.dumps(rng.bit_generator.state),
                        rng_measure_state=json.dumps(rng_measure.bit_generator.state))
    os.replace(tmp, path)


def measure(c, ds, it, cur_id, prev_unreach, ever_unreach, tel_state, out_dir, ef_log, self_log, rng_measure):
    n = ds.n
    row = {}
    t0 = time.perf_counter()
    row.update(qdrant_ops.info(c))
    if config.SEQUENTIAL_QUERIES:
        row.update(metrics.queries_sequential(c, ds.queries, ds.groundtruth, n, config.SEARCH_EF, config.RECALL_K))
    else:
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
    cond = config.CONDITIONS[args.condition]
    no_churn = bool(cond.get("no_churn", False) or args.no_churn)
    out_dir = os.path.join(config.OUTPUT_ROOT, args.run_name, args.condition)
    config.check_profile(out_dir)  # antes de apagar ou sobrescrever qualquer coisa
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
        with np.load(ckpt_path, allow_pickle=False) as _f:  # lê tudo e fecha o arquivo antes de regravá-lo
            ck = {k: _f[k] for k in _f.files}
        start_it = int(ck["iteration"]) + 1
        cur_id = ck["cur_id"].copy()
        available = ck["available"].copy()
        prev_unreach = ck["prev_unreach"].copy()
        ever_unreach = ck["ever_unreach"].copy()
        rng.bit_generator.state = json.loads(str(ck["rng_state"]))
        rng_measure.bit_generator.state = json.loads(str(ck["rng_measure_state"]))
        run_start = float(ck["run_start_epoch"]) if "run_start_epoch" in ck else time.time()
        # mesma fase do checkpoint = retomada após queda: mantém o relógio da
        # fase e não repete a reconstrução. Fase nova: relógio começa agora.
        same_phase = "segment_label" in ck and str(ck["segment_label"]) == args.phase_label
        seg_start = float(ck["segment_start_epoch"]) if same_phase and "segment_start_epoch" in ck else None
        if args.rebuild and not same_phase:
            before = telemetry.fetch(config.QDRANT_HOST, config.QDRANT_HTTP_PORT, config.COLLECTION, None)
            before_sys = system_stats.fetch(config.QDRANT_STORAGE_DIR)
            t0 = time.time()
            qdrant_ops.create_collection(c, ds.dim, args.condition, recreate=True)  # apaga e recria vazia
            qdrant_ops.upsert(c, cur_id, ds.base, config.UPSERT_BATCH)              # mesmos vetores e ids
            idx_s, idx_ok = qdrant_ops.wait_idle(c, timeout_s=24 * 3600)            # índice pronto, como na carga inicial
            rec = {"rebuilt": True, "rebuild_s": round(time.time() - t0, 2), "rebuild_index_ok": idx_ok,
                   "seg_vectors_before": before.get("seg_vectors"),
                   "rss_mb_before": before_sys.get("qdrant_rss_mb")}
        else:
            # Uma queda no meio da iteração deixa a coleção entre dois estados
            # (delete feito, reinserção não). A iteração interrompida é refeita
            # do zero: a coleção volta ao estado do checkpoint.
            rec = qdrant_ops.reconcile(c, cur_id, ds.base, config.UPSERT_BATCH)
            if rec["reconciled_missing"] or rec["reconciled_extra"]:
                print(f"[run] coleção reconciliada com o checkpoint: {rec}")
                qdrant_ops.wait_idle(c, timeout_s=config.WAIT_OPTIMIZER_TIMEOUT_S)
        if seg_start is None:
            # fase nova: o relógio começa agora (depois da reconstrução) e o
            # início da fase vai já para o checkpoint
            seg_start = time.time()
            save_checkpoint(ckpt_path, start_it - 1, cur_id, available, prev_unreach, ever_unreach, rng,
                            rng_measure, run_start, args.phase_label, seg_start)
        if not same_phase and args.phase_label:
            after = telemetry.fetch(config.QDRANT_HOST, config.QDRANT_HTTP_PORT, config.COLLECTION, None)
            after_sys = system_stats.fetch(config.QDRANT_STORAGE_DIR)
            with open(os.path.join(out_dir, "phase_events.jsonl"), "a") as f:
                f.write(json.dumps({"phase": args.phase_label, "first_iteration": start_it,
                                    "at": datetime.now(timezone.utc).isoformat(), "epoch": time.time(),
                                    "no_churn": no_churn, "segment_hours": args.segment_hours, **rec,
                                    "seg_vectors_at_start": after.get("seg_vectors"),
                                    "rss_mb_at_start": after_sys.get("qdrant_rss_mb"),
                                    "points_at_start": qdrant_ops.info(c).get("coll_points")}, default=str) + "\n")
        print(f"[run] retomando na iteração {start_it} fase={args.phase_label or '-'} {rec}")
        telemetry.fetch(config.QDRANT_HOST, config.QDRANT_HTTP_PORT, config.COLLECTION, tel_state)
        write_metadata(out_dir, args, ds, None, {"resumed_at_iteration": start_it, **rec})
    else:
        run_start = seg_start = time.time()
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
                                                     "initial_index_ok": ok, "engine": "qdrant",
                                                     "duration_hours_requested": args.duration_hours or None,
                                                     "sequential_queries": config.SEQUENTIAL_QUERIES,
                                                     "wait_optimizer": config.WAIT_OPTIMIZER and cond.get("wait_optimizer", True)})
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
        row.update({"iteration": 0, "phase": "baseline", "engine": "qdrant", "condition": args.condition,
                    "ts_start_iso": iso, "ts_start_epoch": ts,
                    "ts_end_iso": isoe, "ts_end_epoch": te, "iter_wall_s": round(te - ts, 3),
                    "n_total": n, "n_deleted": 0, "n_available_pool": int(available.sum())})
        it_log.write(row)
        save_checkpoint(ckpt_path, 0, cur_id, available, prev_unreach, ever_unreach, rng, rng_measure,
                        run_start, args.phase_label, seg_start)
        start_it = 1

    n_del_target = int(n * config.DELETE_FRACTION)
    done_reason = "iterations"
    last_it = start_it - 1
    for it in range(start_it, args.iterations + 1):
        if args.duration_hours and time.time() - run_start >= args.duration_hours * 3600:
            done_reason = "duration"
            break
        if args.segment_hours and time.time() - seg_start >= args.segment_hours * 3600:
            done_reason = "segment"
            break
        ts, iso = now()
        pool = np.flatnonzero(available)
        n_del = 0 if no_churn else min(n_del_target, len(pool))
        if n_del == 0 and not no_churn:
            print("[run] nenhum ponto alcançável restante; encerrando")
            done_reason = "pool_exhausted"
            break
        delete_s = insert_s = None
        if not no_churn:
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
        if config.WAIT_OPTIMIZER and cond.get("wait_optimizer", True):
            wait_s, wait_ok = qdrant_ops.wait_idle(c, timeout_s=config.WAIT_OPTIMIZER_TIMEOUT_S)

        row, unreach_q0 = measure(c, ds, it, cur_id, prev_unreach, ever_unreach, tel_state, out_dir,
                                  ef_log, self_log, rng_measure)
        if unreach_q0 is not None:
            # [Xiao, código extream] pontos não encontrados saem do conjunto
            # elegível para deleção e não voltam a ele.
            available[unreach_q0] = False
        te, isoe = now()
        row.update({
            "iteration": it, "phase": args.phase_label or ("control" if no_churn else "churn"),
            "engine": "qdrant", "condition": args.condition, "ts_start_iso": iso, "ts_start_epoch": ts,
            "ts_end_iso": isoe, "ts_end_epoch": te, "iter_wall_s": round(te - ts, 3),
            "n_total": n, "n_deleted": n_del, "n_available_pool": int(available.sum()),
            "delete_s": None if no_churn else round(delete_s, 4),
            "insert_s": None if no_churn else round(insert_s, 4),
            "delete_ms_per_point": None if no_churn else round(delete_s / n_del * 1000, 5),
            "insert_ms_per_point": None if no_churn else round(insert_s / n_del * 1000, 5),
            "update_ms_per_point": None if no_churn else round((delete_s + insert_s) / n_del * 1000, 5),
            "wait_optimizer_s": round(wait_s, 3), "wait_optimizer_ok": wait_ok,
        })
        it_log.write(row)
        save_checkpoint(ckpt_path, it, cur_id, available, prev_unreach, ever_unreach, rng, rng_measure,
                        run_start, args.phase_label, seg_start)
        last_it = it
        print(f"[run] it {it}{'' if args.duration_hours else '/' + str(args.iterations)}  "
              f"t={(time.time() - run_start) / 3600:.2f}h  recall@{config.RECALL_K}={row.get(f'recall_at_{config.RECALL_K}')}  "
              f"unreach_q0={row.get('unreach_q0')}  update={row['update_ms_per_point']}ms/pt  "
              f"seg_vectors={row.get('seg_vectors')}  rss={row.get('qdrant_rss_mb')}MB  "
              f"wait={row['wait_optimizer_s']}s  wall={row['iter_wall_s']}s", flush=True)

    # marca de conclusão: os scripts de automação usam para saber se a
    # condição (ou a fase) terminou ou precisa ser retomada
    with open(os.path.join(out_dir, "done.json"), "w") as f:
        json.dump({"reason": done_reason, "phase": args.phase_label or None, "last_iteration": last_it,
                   "elapsed_hours": round((time.time() - run_start) / 3600, 3),
                   "finished_at": datetime.now(timezone.utc).isoformat()}, f, indent=2)
    print(f"[run] concluído: {done_reason}, última iteração {last_it}, "
          f"{(time.time() - run_start) / 3600:.2f} h", flush=True)
    it_log.close()
    ef_log.close()
    self_log.close()


if __name__ == "__main__":
    main()
