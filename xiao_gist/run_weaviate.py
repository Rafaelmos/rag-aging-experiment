"""
Protocolo de Xiao et al. no Weaviate (v8).

Mesmo laço de run.py (Qdrant) e run_hnswlib.py: a cada iteração, 5 % dos
pontos ainda alcançáveis são deletados e reinseridos com o mesmo vetor (id
alternando entre i e i+N), e tudo é medido com o sistema quieto.

Condições (config.WEAVIATE_CONDITIONS):
    w_cleanup     limpeza de tombstones a cada 1 s; espera os tombstones
                  zerarem antes de medir (grafo reparado a cada iteração)
    w_default     limpeza a cada 300 s (padrão), sem esperar
    w_no_cleanup  limpeza praticamente desligada

Serve para os dois datasets:
    GIST1M (o do artigo):   XG_DATASET_DIR=data/datasets/gist
    corpus de PDFs (o seu): XG_DATASET_DIR=data/datasets/pdfs  (prepare_pdf_dataset.py)

Uso:
    python -m xiao_gist.run_weaviate --condition w_cleanup --run-name gist_w
    python -m xiao_gist.run_weaviate --condition w_cleanup --run-name gist_w --resume

Execução em fases (experimento de rejuvenescimento, ver run_rejuv.sh):
    --segment-hours H   roda H horas contadas do início DESTA fase
    --phase-label X     grava X na coluna `phase` das iterações desta fase
    --no-churn          só mede (sem deletar nem reinserir), em qualquer condição
    --rebuild           na retomada, apaga a coleção e recarrega os N pontos
                        atuais antes de continuar (rejuvenescimento por reconstrução)
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from datetime import datetime, timezone

import numpy as np
import psutil

from . import config, datasets, metrics, system_stats
from . import weaviate_ops as W
from .run import CsvLog, now

SERVER_FIELDS = [f.replace("qdrant_", "server_") for f in system_stats.FIELDS]
FIELDS = [
    "iteration", "phase", "engine", "condition", "ts_start_iso", "ts_start_epoch", "ts_end_iso", "ts_end_epoch",
    "iter_wall_s", "n_total", "n_deleted", "n_available_pool",
    "delete_s", "insert_s", "delete_ms_per_point", "insert_ms_per_point", "update_ms_per_point",
    "wait_cleanup_s", "wait_cleanup_ok", "tombstones_before_measure", "measure_s",
    "recall_at_1", "recall_at_10", "recall_at_100", "query_time_avg_ms", "query_time_total_s",
    "lat_n", "lat_mean_ms", "lat_p50_ms", "lat_p95_ms", "lat_p99_ms", "lat_max_ms",
    "reach_s", "reach_queries", "unreach_q0", "unreach_q0_rate", "unreach_union", "unreach_union_rate",
    "reach_found_min", "reach_found_max", "unreach_new", "unreach_recovered", "unreach_persistent", "unreach_ever",
    "self_n", "self_miss_top1", "self_miss_rate_top1", "self_miss_top10", "self_dup_hits", "self_s",
    "coll_points",
] + W.PROM_FIELDS + SERVER_FIELDS + ["metrics_error"]


def queries_with_latency(c, vectors, k):
    ids, lat = [], []
    t0 = time.perf_counter()
    for v in vectors:
        t = time.perf_counter()
        r, _ = W.search(c, v, k)
        lat.append((time.perf_counter() - t) * 1000)
        ids.append(r)
    return ids, np.array(lat), time.perf_counter() - t0


def measure(c, ds, it, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure):
    n = ds.n
    row = {}
    t0 = time.perf_counter()
    row["coll_points"] = W.count(c)
    ids, lat, total = queries_with_latency(c, ds.queries, config.RECALL_K)
    row.update(metrics.recall_at(ids, ds.groundtruth, n, ks=(1, 10, 100)))
    row.update({"query_time_avg_ms": round(total / len(ds.queries) * 1000, 4), "query_time_total_s": round(total, 3),
                "lat_n": len(lat), "lat_mean_ms": round(float(lat.mean()), 4),
                "lat_p50_ms": round(float(np.percentile(lat, 50)), 4),
                "lat_p95_ms": round(float(np.percentile(lat, 95)), 4),
                "lat_p99_ms": round(float(np.percentile(lat, 99)), 4), "lat_max_ms": round(float(lat.max()), 4)})

    # busca exaustiva: com limit = N o Weaviate usa ef = max(ef, N) = N
    t1 = time.perf_counter()
    found = []
    for q in ds.queries[:config.REACH_QUERIES]:
        r, _ = W.search(c, q, n)
        f = np.zeros(n, dtype=bool)
        f[r % n] = True
        found.append(f)
    q0, union = found[0], np.logical_or.reduce(found)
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
        miss1 = miss10 = dup = 0
        for j in idx:
            r, dist = W.search(c, ds.base[j], 10)
            if len(r) and r[0] == cur_id[j]:
                continue
            if len(r) and W.is_self_match(dist[0]):
                dup += 1
                continue
            miss1 += 1
            if cur_id[j] not in r:
                miss10 += 1
        row.update({"self_n": len(idx), "self_miss_top1": miss1, "self_miss_rate_top1": round(miss1 / len(idx), 7),
                    "self_miss_top10": miss10, "self_dup_hits": dup, "self_s": round(time.perf_counter() - t2, 3)})

    ts, iso = now()
    if config.EF_LADDER_EVERY and it % config.EF_LADDER_EVERY == 0:
        for ef in config.EF_LADDER:
            W.set_ef(c, ef)
            ids_e, _, tt = queries_with_latency(c, ds.queries, config.RECALL_K)
            r = metrics.recall_at(ids_e, ds.groundtruth, n, ks=(1, 10, 100))
            ef_log.write({"iteration": it, "ts_iso": iso, "ts_epoch": ts, "ef": ef, **r,
                          "query_time_avg_ms": round(tt / len(ds.queries) * 1000, 4), "query_time_total_s": round(tt, 3)})
        W.set_ef(c, config.SEARCH_EF)

    row.update(W.metrics())
    sysm = system_stats.fetch(config.WEAVIATE_STORAGE_DIR, process_name="weaviate")
    row.update({k.replace("qdrant_", "server_"): v for k, v in sysm.items()})
    row["measure_s"] = round(time.perf_counter() - t0, 3)
    return row, unreach_q0


def reconcile(c, cur_id, base):
    """Depois de uma queda no meio da iteração: deixa a coleção igual ao checkpoint."""
    present = set(o.uuid.int for o in W.col(c).iterator(return_properties=[]))
    expected = set(cur_id.tolist())
    pos = {int(v): i for i, v in enumerate(cur_id)}
    missing = np.array(sorted(expected - present), dtype=np.int64)
    extra = np.array(sorted(present - expected), dtype=np.int64)
    if len(extra):
        W.delete(c, extra)
    if len(missing):
        W.insert(c, missing, base[np.array([pos[int(m)] for m in missing])])
    return {"reconciled_missing": int(len(missing)), "reconciled_extra": int(len(extra))}


def main():
    ap = argparse.ArgumentParser(description="Protocolo de Xiao et al. no Weaviate")
    ap.add_argument("--condition", required=True, choices=sorted(config.WEAVIATE_CONDITIONS))
    ap.add_argument("--run-name", default="gist_weaviate")
    ap.add_argument("--iterations", type=int, default=config.ITERATIONS)
    ap.add_argument("--n-base", type=int, default=config.N_BASE)
    ap.add_argument("--n-queries", type=int, default=config.N_QUERIES)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--duration-hours", type=float, default=0.0,
                    help="parar após este tempo desde o início da execução (0 = só pelo nº de iterações). "
                         "Na retomada, conta a partir do início original, incluindo o tempo parado.")
    ap.add_argument("--segment-hours", type=float, default=0.0,
                    help="parar após este tempo desde o início desta fase (ver --phase-label). "
                         "Se a fase for retomada após uma queda, conta do início original da fase.")
    ap.add_argument("--phase-label", default="",
                    help="rótulo gravado na coluna `phase` das iterações desta fase")
    ap.add_argument("--no-churn", action="store_true",
                    help="só mede, sem deletar nem reinserir (observação após o rejuvenescimento)")
    ap.add_argument("--rebuild", action="store_true",
                    help="na retomada, apaga a coleção e recarrega os pontos atuais antes de continuar; "
                         "exige --resume e --phase-label")
    args = ap.parse_args()
    if args.rebuild and not (args.resume and args.phase_label):
        ap.error("--rebuild exige --resume e --phase-label")
    cond = config.WEAVIATE_CONDITIONS[args.condition]

    out_dir = os.path.join(config.OUTPUT_ROOT, args.run_name, args.condition)
    config.check_profile(out_dir)  # antes de apagar ou sobrescrever qualquer coisa
    os.makedirs(out_dir, exist_ok=True)
    ckpt = os.path.join(out_dir, "checkpoint.npz")
    if not args.resume and os.path.exists(ckpt):
        sys.exit(f"{out_dir} já tem uma execução; use --resume ou outro --run-name")
    if not args.resume:
        for f in ("iterations.csv", "ef_ladder.csv"):
            if os.path.exists(os.path.join(out_dir, f)):
                os.remove(os.path.join(out_dir, f))

    ds = datasets.load(config.DATASET_DIR, config.BASE_FILE, config.QUERY_FILE, config.GROUNDTRUTH_FILE,
                       args.n_base, args.n_queries, config.RECALL_K)
    n = ds.n
    print(f"[weaviate] {args.condition}: N={n}, dim={ds.dim}, consultas={len(ds.queries)}, iterações={args.iterations}")
    c = W.client()
    it_log = CsvLog(os.path.join(out_dir, "iterations.csv"), FIELDS)
    ef_log = CsvLog(os.path.join(out_dir, "ef_ladder.csv"),
                    ["iteration", "ts_iso", "ts_epoch", "ef", "recall_at_1", "recall_at_10", "recall_at_100",
                     "query_time_avg_ms", "query_time_total_s"])
    rng = np.random.default_rng(config.RANDOM_SEED)
    rng_measure = np.random.default_rng(config.RANDOM_SEED + 1)

    def save(it):
        np.savez_compressed(ckpt + ".tmp.npz", iteration=it, cur_id=cur_id, available=available,
                            run_start_epoch=run_start,
                            segment_label=args.phase_label, segment_start_epoch=seg_start,
                            prev_unreach=prev_unreach, ever_unreach=ever_unreach,
                            rng_state=json.dumps(rng.bit_generator.state),
                            rng_measure_state=json.dumps(rng_measure.bit_generator.state))
        os.replace(ckpt + ".tmp.npz", ckpt)

    meta = {"engine": "weaviate", "profile": config.PROFILE, "condition": args.condition, "condition_spec": cond, "dataset": ds.source,
            "server": None, "host": {"platform": platform.platform(), "cpu_logical": psutil.cpu_count(),
                                     "ram_gb": round(psutil.virtual_memory().total / 1e9, 2)},
            "params": {k: getattr(config, k) for k in dir(config)
                       if k.isupper() and k not in ("CONDITIONS", "WEAVIATE_CONDITIONS")}}
    try:
        meta["server"] = c.get_meta()
    except Exception as exc:
        meta["server"] = {"error": str(exc)}

    if args.resume and os.path.exists(ckpt):
        with np.load(ckpt, allow_pickle=False) as _f:  # lê tudo e fecha o arquivo antes de regravá-lo
            ck = {k: _f[k] for k in _f.files}
        start = int(ck["iteration"]) + 1
        run_start = float(ck["run_start_epoch"]) if "run_start_epoch" in ck else time.time()
        cur_id, available = ck["cur_id"].copy(), ck["available"].copy()
        prev_unreach, ever_unreach = ck["prev_unreach"].copy(), ck["ever_unreach"].copy()
        rng.bit_generator.state = json.loads(str(ck["rng_state"]))
        rng_measure.bit_generator.state = json.loads(str(ck["rng_measure_state"]))
        # mesma fase do checkpoint = retomada após queda: mantém o relógio da
        # fase e não repete a reconstrução. Fase nova: relógio começa agora.
        same_phase = "segment_label" in ck and str(ck["segment_label"]) == args.phase_label
        seg_start = float(ck["segment_start_epoch"]) if same_phase else None
        if args.rebuild and not same_phase:
            before = W.metrics()
            t0 = time.time()
            W.create_collection(c, args.condition)  # apaga a coleção existente e cria outra vazia
            W.insert(c, cur_id, ds.base)            # mesmos vetores e mesmos ids do checkpoint
            rec = {"rebuilt": True, "rebuild_s": round(time.time() - t0, 2),
                   "index_size_before": before.get("w_vector_index_size"),
                   "resident_mb_before": before.get("proc_resident_mb")}
        else:
            rec = reconcile(c, cur_id, ds.base)
        if seg_start is None:
            # fase nova: o relógio começa agora (depois da reconstrução) e o
            # início da fase vai já para o checkpoint
            seg_start = time.time()
            save(start - 1)
        if not same_phase and args.phase_label:
            after = W.metrics()
            with open(os.path.join(out_dir, "phase_events.jsonl"), "a") as f:
                f.write(json.dumps({"phase": args.phase_label, "first_iteration": start,
                                    "at": datetime.now(timezone.utc).isoformat(), "epoch": time.time(),
                                    "no_churn": args.no_churn, "segment_hours": args.segment_hours, **rec,
                                    "index_size_at_start": after.get("w_vector_index_size"),
                                    "resident_mb_at_start": after.get("proc_resident_mb"),
                                    "object_count_at_start": W.count(c)}, default=str) + "\n")
        print(f"[weaviate] retomando na iteração {start} fase={args.phase_label or '-'} {rec}")
        meta["resumed"] = {"iteration": start, **rec, "at": datetime.now(timezone.utc).isoformat()}
        with open(os.path.join(out_dir, "run_metadata_resume.json"), "w") as f:
            json.dump(meta, f, indent=2, default=str)
    else:
        run_start = seg_start = time.time()
        meta["duration_hours_requested"] = args.duration_hours or None
        meta["collection_config"] = W.create_collection(c, args.condition)
        t0 = time.time()
        W.insert(c, np.arange(n), ds.base)
        meta["initial_load_s"] = time.time() - t0
        print(f"[weaviate] carga {meta['initial_load_s']:.1f}s (inserção síncrona no grafo)")
        with open(os.path.join(out_dir, "run_metadata.json"), "w") as f:
            json.dump(meta, f, indent=2, default=str)
        cur_id = np.arange(n, dtype=np.int64)
        available = np.ones(n, dtype=bool)
        prev_unreach = np.zeros(n, dtype=bool)
        ever_unreach = np.zeros(n, dtype=bool)
        ts, iso = now()
        row, uq0 = measure(c, ds, 0, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure)
        available[uq0] = False
        te, isoe = now()
        row.update({"iteration": 0, "phase": "baseline", "engine": "weaviate", "condition": args.condition,
                    "ts_start_iso": iso, "ts_start_epoch": ts, "ts_end_iso": isoe, "ts_end_epoch": te,
                    "iter_wall_s": round(te - ts, 3), "n_total": n, "n_deleted": 0,
                    "n_available_pool": int(available.sum())})
        it_log.write(row)
        save(0)
        start = 1

    n_del_target = int(n * config.DELETE_FRACTION)
    done_reason = "iterations"
    last_it = start - 1
    try:
        for it in range(start, args.iterations + 1):
            if args.duration_hours and time.time() - run_start >= args.duration_hours * 3600:
                done_reason = "duration"
                break
            if args.segment_hours and time.time() - seg_start >= args.segment_hours * 3600:
                done_reason = "segment"
                break
            ts, iso = now()
            no_churn = cond.get("no_churn", False) or args.no_churn
            pool = np.flatnonzero(available)
            n_del = 0 if no_churn else min(n_del_target, len(pool))
            if n_del == 0 and not no_churn:
                done_reason = "pool_exhausted"
                break
            delete_s = insert_s = None
            if not no_churn:
                sel = rng.choice(pool, size=n_del, replace=False)
                old_ids = cur_id[sel]
                new_ids = np.where(old_ids < n, old_ids + n, old_ids - n)
                t0 = time.perf_counter()
                W.delete(c, old_ids)
                delete_s = time.perf_counter() - t0
                t0 = time.perf_counter()
                W.insert(c, new_ids, ds.base[sel])
                insert_s = time.perf_counter() - t0
                cur_id[sel] = new_ids
            tomb_before = W.metrics().get("w_tombstones")
            wait_s, wait_ok = 0.0, None
            if cond["wait_cleanup"]:
                wait_s, wait_ok = W.wait_tombstones_zero(config.WEAVIATE_CLEANUP_TIMEOUT_S)
            row, uq0 = measure(c, ds, it, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure)
            available[uq0] = False
            te, isoe = now()
            row.update({
                "iteration": it, "phase": args.phase_label or ("control" if no_churn else "churn"), "engine": "weaviate",
                "condition": args.condition,
                "ts_start_iso": iso, "ts_start_epoch": ts, "ts_end_iso": isoe, "ts_end_epoch": te,
                "iter_wall_s": round(te - ts, 3), "n_total": n, "n_deleted": n_del,
                "n_available_pool": int(available.sum()),
                "delete_s": None if no_churn else round(delete_s, 4),
                "insert_s": None if no_churn else round(insert_s, 4),
                "delete_ms_per_point": None if no_churn else round(delete_s / n_del * 1000, 5),
                "insert_ms_per_point": None if no_churn else round(insert_s / n_del * 1000, 5),
                "update_ms_per_point": None if no_churn else round((delete_s + insert_s) / n_del * 1000, 5),
                "wait_cleanup_s": round(wait_s, 3), "wait_cleanup_ok": wait_ok,
                "tombstones_before_measure": tomb_before,
            })
            it_log.write(row)
            save(it)
            last_it = it
            print(f"[weaviate] it {it}{'' if args.duration_hours else '/' + str(args.iterations)}  t={(time.time() - run_start) / 3600:.2f}h  recall@{config.RECALL_K}={row.get(f'recall_at_{config.RECALL_K}')}  "
                  f"unreach_q0={row['unreach_q0']}  tombstones={row.get('w_tombstones')}  "
                  f"index_size={row.get('w_vector_index_size')}  wall={row['iter_wall_s']}s", flush=True)
        # marca de conclusão: scripts de automação usam para saber se a
        # condição terminou ou precisa ser retomada
        with open(os.path.join(out_dir, "done.json"), "w") as f:
            json.dump({"reason": done_reason, "phase": args.phase_label or None, "last_iteration": last_it,
                       "elapsed_hours": round((time.time() - run_start) / 3600, 3),
                       "finished_at": datetime.now(timezone.utc).isoformat()}, f, indent=2)
        print(f"[weaviate] concluído: {done_reason}, última iteração {last_it}, "
              f"{(time.time() - run_start) / 3600:.2f} h", flush=True)
    finally:
        c.close()
        it_log.close()
        ef_log.close()


if __name__ == "__main__":
    main()
