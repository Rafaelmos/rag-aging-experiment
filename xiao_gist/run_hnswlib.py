"""
O mesmo protocolo de Xiao et al. rodando no hnswlib, como no artigo.

Dois usos:

1. Controle positivo (v7, condição `hnswlib`): mostra que o protocolo e as
   métricas DETECTAM o fenômeno quando ele existe; sem isso, um resultado
   nulo num banco não distingue "o banco não sofre" de "o experimento não
   teria visto".

2. Terceiro motor dos experimentos de 24 h, equivalentes ao w24 do Weaviate
   (run_h24.sh): `h_default` (com churn) e `h_control` (sem churn), com os
   parâmetros do Xiao e o corpus de artigos.

Diferenças em relação aos bancos:
  - o índice vive no próprio processo Python: a memória do "servidor" é a
    memória deste processo (`client_rss_mb`);
  - update no lugar, como no código do Xiao: mark_deleted +
    add_items(replace_deleted=True). As posições dos deletados são
    REAPROVEITADAS (max_elements fica fixo em N);
  - inalcançáveis medidos como no código do Xiao (busca com ef = N a partir
    da 1ª consulta), contando os nós visitados por um filtro;
  - a cada STRUCT_EVERY iterações, o índice é salvo e o grafo é lido
    (definição do artigo: in-degree zero em todas as camadas; e BFS a
    partir do ponto de entrada).

Execução em fases (rejuvenescimento periódico, ver run_rejuv_hnswlib.sh):
    --segment-hours H   roda H horas contadas do início DESTA fase
    --phase-label X     grava X na coluna `phase` desta fase
    --no-churn          só mede
    --rebuild           na retomada, descarta o grafo e constrói um índice
                        novo com os pontos atuais (mesmos vetores e rótulos)
    Sem --rebuild, cada fase é um processo novo que carrega o índice salvo:
    é o equivalente a reiniciar o servidor.

Uso:
    python -m xiao_gist.run_hnswlib --run-name gist_5000
    python -m xiao_gist.run_hnswlib --condition h_default --run-name h24_pdfs_s42 --duration-hours 24
    python -m xiao_gist.run_hnswlib --condition h_default --run-name h24_pdfs_s42 --resume
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone

import hnswlib
import numpy as np
import psutil

from . import config, datasets, hnsw_graph, metrics, system_stats
from .run import CsvLog, now

STRUCT_EVERY = int(os.environ.get("XG_STRUCT_EVERY", 100))
# checkpoint (salvar o índice em disco) a cada N iterações e/ou S segundos;
# 0 desliga o critério. Em execuções por tempo, use só o de segundos.
CHECKPOINT_EVERY = int(os.environ.get("XG_HNSWLIB_CHECKPOINT_EVERY", 50))
CHECKPOINT_S = float(os.environ.get("XG_HNSWLIB_CHECKPOINT_S", 0))
THREADS = int(os.environ.get("XG_HNSWLIB_THREADS", -1))
# Perfil (XG_PROFILE, ver config.py): no perfil padrao, M e ef_construction
# ficam no padrão da biblioteca (16 e 200) e o ef de busca no padrão do
# hnswlib (10; o knn_query usa internamente max(ef, k)). A escada de ef e a
# busca de alcançabilidade (ef = N) continuam com ef explícito.
SPACE = "l2" if config.DISTANCE_METRIC == "l2" else "cosine"
HNSWLIB_DEFAULT_EF = 10


def self_match(d):
    """Distância ao 1º resultado indica o próprio vetor? (l2: exatamente 0,
    como na campanha xiao; cosseno: 1 − cos deixa resíduo de float32)"""
    return d == 0 if SPACE == "l2" else np.abs(d) <= 1e-6
# 1 = recall, tempo médio e latências das mesmas consultas, uma a uma, como nos
# bancos (run_h24.sh liga); 0 = recall em lote, como no controle positivo do v7
SEQUENTIAL_QUERIES = os.environ.get("XG_SEQUENTIAL_QUERIES", "0").lower() in ("1", "true", "yes", "sim")

CONDITIONS = {
    "hnswlib": {},                     # controle positivo do v7 (pasta antiga)
    "h_default": {},                   # com churn, equivalente ao w_default / q_default
    "h_control": {"no_churn": True},   # sem churn, equivalente ao w_control / q_control
}

FIELDS = [
    "iteration", "phase", "engine", "condition", "ts_start_iso", "ts_start_epoch", "ts_end_iso", "ts_end_epoch",
    "iter_wall_s", "n_total", "n_deleted", "n_available_pool",
    "delete_s", "insert_s", "delete_ms_per_point", "insert_ms_per_point", "update_ms_per_point", "measure_s",
    "recall_at_1", "recall_at_10", "recall_at_100", "query_time_avg_ms", "query_time_total_s",
    "lat_n", "lat_mean_ms", "lat_p50_ms", "lat_p95_ms", "lat_p99_ms", "lat_max_ms",
    "reach_s", "reach_queries", "unreach_q0", "unreach_q0_rate", "unreach_union", "unreach_union_rate",
    "reach_found_min", "reach_found_max", "unreach_new", "unreach_recovered", "unreach_persistent", "unreach_ever",
    "self_n", "self_miss_top1", "self_miss_rate_top1", "self_miss_top10", "self_dup_hits", "self_s",
    "struct_n_active", "struct_n_deleted_slots", "struct_unreach_indeg0", "struct_unreach_indeg0_rate",
    "struct_unreach_bfs", "struct_unreach_bfs_rate", "struct_indeg0_mean", "struct_indeg0_p5",
    "struct_frac_indeg0_le1", "struct_outdeg0_mean", "struct_maxlevel", "struct_s",
    "hnsw_element_count", "hnsw_max_elements",
    "client_rss_mb", "proc_vms_mb", "proc_threads", "proc_mmaps", "proc_minflt", "proc_majflt", "proc_cpu_s",
    "host_cpu_pct", "host_mem_used_pct", "host_swap_used_mb", "host_load1", "index_file_mb",
]


def knn(index, vectors, k, ef):
    index.set_ef(HNSWLIB_DEFAULT_EF if ef is None else ef)
    t0 = time.perf_counter()
    labels, dists = index.knn_query(np.asarray(vectors, dtype=np.float32), k=k, num_threads=THREADS)
    return labels.astype(np.int64), dists, time.perf_counter() - t0


def queries_sequential(index, queries, gt, n, ef, k):
    """Recall, tempo médio e latências das mesmas consultas, uma a uma e numa
    thread, como o run_weaviate.py e o run.py (XG_SEQUENTIAL_QUERIES=1)."""
    index.set_ef(HNSWLIB_DEFAULT_EF if ef is None else ef)
    ids, lat = [], []
    t_all = time.perf_counter()
    for v in queries:
        t0 = time.perf_counter()
        lab, _ = index.knn_query(np.asarray(v, dtype=np.float32)[None, :], k=k, num_threads=1)
        lat.append((time.perf_counter() - t0) * 1000)
        ids.append(lab[0].astype(np.int64))
    total = time.perf_counter() - t_all
    out = metrics.recall_at(ids, gt, n, ks=(1, 10, 100))
    a = np.array(lat)
    out.update({
        "query_time_avg_ms": round(total / len(queries) * 1000, 4), "query_time_total_s": round(total, 3),
        "lat_n": len(a), "lat_mean_ms": round(float(a.mean()), 4),
        "lat_p50_ms": round(float(np.percentile(a, 50)), 4), "lat_p95_ms": round(float(np.percentile(a, 95)), 4),
        "lat_p99_ms": round(float(np.percentile(a, 99)), 4), "lat_max_ms": round(float(a.max()), 4),
    })
    return out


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


def process_stats(idx_path: str) -> dict:
    p = psutil.Process()
    mi = p.memory_info()
    ct = p.cpu_times()
    out = {"client_rss_mb": round(mi.rss / 1e6, 3), "proc_vms_mb": round(mi.vms / 1e6, 3),
           "proc_threads": p.num_threads(), "proc_cpu_s": round(ct.user + ct.system, 2),
           "host_cpu_pct": psutil.cpu_percent(interval=None), "host_mem_used_pct": psutil.virtual_memory().percent,
           "host_swap_used_mb": round(psutil.swap_memory().used / 1e6, 3)}
    try:
        out["host_load1"] = os.getloadavg()[0]
    except (OSError, AttributeError):
        pass
    for k, v in system_stats.proc_extra(os.getpid()).items():
        out[k.replace("qdrant_", "proc_")] = v
    if os.path.exists(idx_path):
        out["index_file_mb"] = round(os.path.getsize(idx_path) / 1e6, 3)
    return out


def measure(index, ds, it, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure, idx_path):
    n = ds.n
    row = {}
    t0 = time.perf_counter()
    if SEQUENTIAL_QUERIES:
        row.update(queries_sequential(index, ds.queries, ds.groundtruth, n, config.SEARCH_EF, config.RECALL_K))
    else:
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
        dup = (~hit1) & self_match(dist[:, 0])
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

    row["hnsw_element_count"] = getattr(index, "element_count", None)
    row["hnsw_max_elements"] = index.get_max_elements()
    row.update(process_stats(idx_path))
    row["measure_s"] = round(time.perf_counter() - t0, 3)
    return row, unreach_q0


def truncate_csv(path: str, max_iteration: int) -> int:
    """Apaga do CSV as linhas com iteração > max_iteration (medidas depois do
    último checkpoint, que serão refeitas na retomada). Devolve quantas saíram."""
    import csv
    if not os.path.exists(path):
        return 0
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return 0
    col = rows[0].index("iteration")
    keep = [rows[0]] + [r for r in rows[1:] if r and int(float(r[col])) <= max_iteration]
    removed = len(rows) - len(keep)
    if removed:
        with open(path + ".tmp", "w", newline="") as f:
            csv.writer(f).writerows(keep)
        os.replace(path + ".tmp", path)
    return removed


def build_index(ds, labels):
    """Índice novo com os parâmetros do perfil e os pontos atuais. Parâmetros
    None (perfil padrao) não são passados: vale o padrão da biblioteca."""
    index = hnswlib.Index(space=SPACE, dim=ds.dim)
    opt = {k: v for k, v in (("M", config.HNSW_M), ("ef_construction", config.HNSW_EF_CONSTRUCT)) if v is not None}
    index.init_index(max_elements=ds.n, random_seed=config.RANDOM_SEED, allow_replace_deleted=True, **opt)
    index.add_items(np.asarray(ds.base, dtype=np.float32), labels, num_threads=THREADS)
    return index


def main():
    ap = argparse.ArgumentParser(description="Protocolo de Xiao et al. no hnswlib")
    ap.add_argument("--condition", default="hnswlib", choices=sorted(CONDITIONS))
    ap.add_argument("--run-name", default="gist")
    ap.add_argument("--iterations", type=int, default=config.ITERATIONS)
    ap.add_argument("--n-base", type=int, default=config.N_BASE)
    ap.add_argument("--n-queries", type=int, default=config.N_QUERIES)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--duration-hours", type=float, default=0.0,
                    help="parar após este tempo desde o início da execução (0 = só pelo nº de iterações)")
    ap.add_argument("--segment-hours", type=float, default=0.0, help="parar após este tempo desde o início desta fase")
    ap.add_argument("--phase-label", default="", help="rótulo gravado na coluna `phase` desta fase")
    ap.add_argument("--no-churn", action="store_true", help="só mede, sem deletar nem reinserir")
    ap.add_argument("--rebuild", action="store_true",
                    help="na retomada, constrói um índice novo com os pontos atuais; exige --resume e --phase-label")
    args = ap.parse_args()
    if args.rebuild and not (args.resume and args.phase_label):
        ap.error("--rebuild exige --resume e --phase-label")
    no_churn = bool(CONDITIONS[args.condition].get("no_churn") or args.no_churn)

    out_dir = os.path.join(config.OUTPUT_ROOT, args.run_name, args.condition)
    config.check_profile(out_dir)  # antes de apagar ou sobrescrever qualquer coisa
    os.makedirs(out_dir, exist_ok=True)
    ckpt = os.path.join(out_dir, "checkpoint.npz")
    idx_path = os.path.join(out_dir, "checkpoint_index.bin")
    if not args.resume and os.path.exists(ckpt):
        raise SystemExit(f"{out_dir} já tem uma execução; use --resume ou outro --run-name")
    if not args.resume:
        for f in ("iterations.csv", "ef_ladder.csv"):
            if os.path.exists(os.path.join(out_dir, f)):
                os.remove(os.path.join(out_dir, f))

    if args.resume and os.path.exists(ckpt):
        # o índice só é salvo de tempos em tempos: o que foi medido depois do
        # último checkpoint é refeito, então sai do CSV para não duplicar
        with np.load(ckpt, allow_pickle=False) as _f:
            ck_it = int(_f["iteration"])
        dropped = sum(truncate_csv(os.path.join(out_dir, f), ck_it) for f in ("iterations.csv", "ef_ladder.csv"))
        if dropped:
            print(f"[hnswlib] {dropped} linha(s) depois do checkpoint (iteração {ck_it}) removidas; serão refeitas")

    ds = datasets.load(config.DATASET_DIR, config.BASE_FILE, config.QUERY_FILE, config.GROUNDTRUTH_FILE,
                       args.n_base, args.n_queries, config.RECALL_K)
    n = ds.n
    print(f"[hnswlib] {args.condition}: N={n}, dim={ds.dim}, consultas={len(ds.queries)}, iterações={args.iterations}")
    it_log = CsvLog(os.path.join(out_dir, "iterations.csv"), FIELDS)
    ef_log = CsvLog(os.path.join(out_dir, "ef_ladder.csv"),
                    ["iteration", "ts_iso", "ts_epoch", "ef", "recall_at_1", "recall_at_10", "recall_at_100",
                     "query_time_avg_ms", "query_time_total_s"])
    rng = np.random.default_rng(config.RANDOM_SEED)
    rng_measure = np.random.default_rng(config.RANDOM_SEED + 1)
    state = {"last_ckpt": time.time()}

    def checkpoint(it):
        index.save_index(idx_path + ".tmp")
        os.replace(idx_path + ".tmp", idx_path)
        np.savez_compressed(ckpt + ".tmp.npz", iteration=it, cur_id=cur_id, available=available,
                            prev_unreach=prev_unreach, ever_unreach=ever_unreach,
                            rng_state=json.dumps(rng.bit_generator.state),
                            rng_measure_state=json.dumps(rng_measure.bit_generator.state),
                            run_start_epoch=run_start, segment_label=args.phase_label,
                            segment_start_epoch=seg_start)
        os.replace(ckpt + ".tmp.npz", ckpt)
        state["last_ckpt"] = time.time()

    if args.resume and os.path.exists(ckpt):
        with np.load(ckpt, allow_pickle=False) as _f:  # lê tudo e fecha o arquivo antes de regravá-lo
            ck = {k: _f[k] for k in _f.files}
        start = int(ck["iteration"]) + 1
        cur_id, available = ck["cur_id"].copy(), ck["available"].copy()
        prev_unreach, ever_unreach = ck["prev_unreach"].copy(), ck["ever_unreach"].copy()
        rng.bit_generator.state = json.loads(str(ck["rng_state"]))
        rng_measure.bit_generator.state = json.loads(str(ck["rng_measure_state"]))
        run_start = float(ck["run_start_epoch"]) if "run_start_epoch" in ck else time.time()
        same_phase = "segment_label" in ck and str(ck["segment_label"]) == args.phase_label
        seg_start = float(ck["segment_start_epoch"]) if same_phase and "segment_start_epoch" in ck else None
        rss_before = round(psutil.Process().memory_info().rss / 1e6, 3)
        t0 = time.time()
        if args.rebuild and not same_phase:
            index = build_index(ds, cur_id)  # grafo novo, mesmos vetores e rótulos atuais
            rec = {"rebuilt": True, "rebuild_s": round(time.time() - t0, 2)}
        else:
            index = hnswlib.Index(space=SPACE, dim=ds.dim)
            index.load_index(idx_path, max_elements=n, allow_replace_deleted=True)
            rec = {"rebuilt": False, "load_s": round(time.time() - t0, 2)}
        if seg_start is None:
            # fase nova: o relógio começa agora (depois da reconstrução) e o
            # início da fase vai já para o checkpoint
            seg_start = time.time()
            checkpoint(start - 1)
        if not same_phase and args.phase_label:
            with open(os.path.join(out_dir, "phase_events.jsonl"), "a") as f:
                f.write(json.dumps({"phase": args.phase_label, "first_iteration": start,
                                    "at": datetime.now(timezone.utc).isoformat(), "epoch": time.time(),
                                    "no_churn": no_churn, "segment_hours": args.segment_hours, **rec,
                                    "rss_mb_process_start": rss_before,
                                    "rss_mb_at_start": round(psutil.Process().memory_info().rss / 1e6, 3),
                                    "element_count_at_start": getattr(index, "element_count", None)},
                                   default=str) + "\n")
        print(f"[hnswlib] retomando na iteração {start} fase={args.phase_label or '-'} {rec}")
    else:
        run_start = seg_start = time.time()
        t0 = time.time()
        index = build_index(ds, np.arange(n))
        build_s = time.time() - t0
        with open(os.path.join(out_dir, "run_metadata.json"), "w") as f:
            json.dump({"engine": "hnswlib", "profile": config.PROFILE, "space": SPACE,
                       "index_params": {"M": getattr(index, "M", None), "ef_construction": getattr(index, "ef_construction", None),
                                        "ef_search": HNSWLIB_DEFAULT_EF if config.SEARCH_EF is None else config.SEARCH_EF},
                       "condition": args.condition,
                       "hnswlib_version": getattr(hnswlib, "__version__", None),
                       "dataset": ds.source, "initial_build_s": build_s,
                       "duration_hours_requested": args.duration_hours or None,
                       "sequential_queries": SEQUENTIAL_QUERIES,
                       "params": {k: getattr(config, k) for k in dir(config) if k.isupper() and k != "CONDITIONS"},
                       "threads": THREADS, "struct_every": STRUCT_EVERY,
                       "checkpoint_every": CHECKPOINT_EVERY, "checkpoint_s": CHECKPOINT_S}, f, indent=2, default=str)
        print(f"[hnswlib] construção {build_s:.1f}s")
        cur_id = np.arange(n, dtype=np.int64)
        available = np.ones(n, dtype=bool)
        prev_unreach = np.zeros(n, dtype=bool)
        ever_unreach = np.zeros(n, dtype=bool)
        ts, iso = now()
        row, uq0 = measure(index, ds, 0, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure, idx_path)
        available[uq0] = False
        te, isoe = now()
        row.update({"iteration": 0, "phase": "baseline", "engine": "hnswlib", "condition": args.condition,
                    "ts_start_iso": iso, "ts_start_epoch": ts, "ts_end_iso": isoe, "ts_end_epoch": te,
                    "iter_wall_s": round(te - ts, 3), "n_total": n, "n_deleted": 0,
                    "n_available_pool": int(available.sum())})
        it_log.write(row)
        start = 1
        checkpoint(0)

    n_del_target = int(n * config.DELETE_FRACTION)
    done_reason = "iterations"
    last_it = start - 1
    for it in range(start, args.iterations + 1):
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
            done_reason = "pool_exhausted"
            break
        delete_s = insert_s = None
        if not no_churn:
            sel = rng.choice(pool, size=n_del, replace=False)
            old_ids = cur_id[sel]
            new_ids = np.where(old_ids < n, old_ids + n, old_ids - n)
            t0 = time.perf_counter()
            for lab in old_ids:
                index.mark_deleted(int(lab))
            delete_s = time.perf_counter() - t0
            t0 = time.perf_counter()
            index.add_items(np.asarray(ds.base[sel], dtype=np.float32), new_ids, num_threads=THREADS,
                            replace_deleted=True)
            insert_s = time.perf_counter() - t0
            cur_id[sel] = new_ids
        row, uq0 = measure(index, ds, it, cur_id, prev_unreach, ever_unreach, out_dir, ef_log, rng_measure, idx_path)
        available[uq0] = False
        te, isoe = now()
        row.update({
            "iteration": it, "phase": args.phase_label or ("control" if no_churn else "churn"),
            "engine": "hnswlib", "condition": args.condition, "ts_start_iso": iso, "ts_start_epoch": ts,
            "ts_end_iso": isoe, "ts_end_epoch": te, "iter_wall_s": round(te - ts, 3),
            "n_total": n, "n_deleted": n_del, "n_available_pool": int(available.sum()),
            "delete_s": None if no_churn else round(delete_s, 4),
            "insert_s": None if no_churn else round(insert_s, 4),
            "delete_ms_per_point": None if no_churn else round(delete_s / n_del * 1000, 5),
            "insert_ms_per_point": None if no_churn else round(insert_s / n_del * 1000, 5),
            "update_ms_per_point": None if no_churn else round((delete_s + insert_s) / n_del * 1000, 5),
        })
        it_log.write(row)
        last_it = it
        if ((CHECKPOINT_EVERY and it % CHECKPOINT_EVERY == 0)
                or (CHECKPOINT_S and time.time() - state["last_ckpt"] >= CHECKPOINT_S)
                or it == args.iterations):
            checkpoint(it)
        print(f"[hnswlib] it {it}{'' if args.duration_hours else '/' + str(args.iterations)}  "
              f"t={(time.time() - run_start) / 3600:.2f}h  recall@{config.RECALL_K}={row.get(f'recall_at_{config.RECALL_K}')}  "
              f"unreach_q0={row['unreach_q0']}  struct_bfs={row.get('struct_unreach_bfs')}  "
              f"rss={row.get('client_rss_mb')}MB  wall={row['iter_wall_s']}s", flush=True)

    # o fim da fase/execução sempre deixa um checkpoint em dia (a próxima fase
    # carrega daqui) e a marca de conclusão para os scripts de automação
    if last_it >= start:
        checkpoint(last_it)
    with open(os.path.join(out_dir, "done.json"), "w") as f:
        json.dump({"reason": done_reason, "phase": args.phase_label or None, "last_iteration": last_it,
                   "elapsed_hours": round((time.time() - run_start) / 3600, 3),
                   "finished_at": datetime.now(timezone.utc).isoformat()}, f, indent=2)
    print(f"[hnswlib] concluído: {done_reason}, última iteração {last_it}, "
          f"{(time.time() - run_start) / 3600:.2f} h", flush=True)
    it_log.close()
    ef_log.close()


if __name__ == "__main__":
    main()
