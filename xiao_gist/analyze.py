"""
Figuras e resumo do experimento v7, no formato dos gráficos de Xiao et al.

Uso:
    python -m xiao_gist.analyze --run-name gist_5000

Lê data/xiao_gist/<run-name>/<condição>/iterations.csv (e ef_ladder.csv,
self_search_full.csv) e grava em data/xiao_gist/<run-name>/analysis/:
    fig_unreachable.png    pontos inalcançáveis × iteração      (Xiao Fig. 3a, 8, 9)
    fig_recall.png         recall@100 × iteração                 (Xiao Fig. 3b)
    fig_update_time.png    tempo de update por ponto × iteração  (Xiao Fig. 6, 7)
    fig_query_time.png     tempo de consulta e latências
    fig_index_state.png    deletados, segmentos, otimizações
    fig_resources.png      memória (RSS, jemalloc, cgroup), disco
    fig_ef_curves.png      recall × tempo de consulta por ef     (Xiao Fig. 10, 11)
    summary.csv            primeiro/último valor, Theil-Sen por 1.000 iterações, Kendall tau
"""
from __future__ import annotations

import argparse
import os

import numpy as np
import pandas as pd
from scipy import stats

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from . import config

COLORS = {"default": "#1f77b4", "no_healing": "#d62728", "no_vacuum": "#ff7f0e",
          "frozen": "#9467bd", "hnswlib": "#2ca02c",
          "w_cleanup": "#8c564b", "w_default": "#e377c2", "w_no_cleanup": "#17becf",
          "w_control": "#7f7f7f"}

THEIL_SEN_MAX_POINTS = 5000  # limite de pontos para a inclinação de Theil-Sen

SUMMARY_METRICS = [
    "unreach_q0", "unreach_q0_rate", "unreach_union", "unreach_ever", "self_miss_rate_top1",
    "struct_unreach_bfs", "struct_unreach_indeg0",
    "recall_at_1", "recall_at_10", "recall_at_100", "query_time_avg_ms", "lat_p95_ms", "lat_p99_ms",
    "delete_ms_per_point", "insert_ms_per_point", "update_ms_per_point", "wait_optimizer_s",
    "seg_deleted_vectors", "seg_total", "seg_points_in_plain", "opt_new_duration_s",
    "qdrant_rss_mb", "jemalloc_allocated_mb", "jemalloc_resident_mb", "jemalloc_retained_mb",
    "container_mem_mb", "container_mem_anon_mb", "container_mem_kernel_mb", "storage_disk_mb",
    "proc_open_mmaps", "proc_threads",
    "w_tombstones", "w_vector_index_size", "go_heap_inuse_mb", "go_heap_alloc_mb", "proc_resident_mb",
    "server_rss_mb", "wait_cleanup_s",
]


def load(run_dir):
    runs = {}
    for cond in sorted(os.listdir(run_dir)):
        p = os.path.join(run_dir, cond, "iterations.csv")
        if os.path.exists(p):
            df = pd.read_csv(p)
            runs[cond] = df.drop_duplicates("iteration", keep="last").sort_values("iteration")
    return runs


def panel(runs, metrics, fname, title, out, ylabels=None):
    metrics = [m for m in metrics if any(m in d and d[m].notna().any() for d in runs.values())]
    if not metrics:
        return
    ncol = min(3, len(metrics))
    nrow = int(np.ceil(len(metrics) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(5.2 * ncol, 3.6 * nrow), squeeze=False)
    for ax, m in zip(axes.flat, metrics):
        for cond, d in runs.items():
            if m in d and d[m].notna().any():
                s = d[["iteration", m]].dropna()
                ax.plot(s.iteration, s[m], label=cond, color=COLORS.get(cond), lw=1.1)
        ax.set_title(m, fontsize=10)
        ax.set_xlabel("iteração")
        if ylabels and m in ylabels:
            ax.set_ylabel(ylabels[m])
        ax.grid(alpha=0.3)
    for ax in list(axes.flat)[len(metrics):]:
        ax.axis("off")
    axes.flat[0].legend(fontsize=8)
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(os.path.join(out, fname), dpi=120)
    plt.close(fig)


def ef_curves(run_dir, runs, out):
    fig, ax = plt.subplots(figsize=(7, 5))
    for cond in runs:
        p = os.path.join(run_dir, cond, "ef_ladder.csv")
        if not os.path.exists(p):
            continue
        e = pd.read_csv(p)
        if e.empty:
            continue
        its = sorted(e.iteration.unique())
        for it, ls in ((its[0], ":"), (its[-1], "-")):
            s = e[e.iteration == it].sort_values("ef")
            ax.plot(s.query_time_avg_ms, s.recall_at_100, ls, marker="o", ms=3,
                    color=COLORS.get(cond), label=f"{cond} it={it}")
    ax.set_xlabel("tempo médio de consulta (ms)")
    ax.set_ylabel("recall@100")
    ax.set_title("recall × tempo de consulta variando ef (início pontilhado, fim contínuo)")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_ef_curves.png"), dpi=120)
    plt.close(fig)


def summary(runs):
    rows = []
    for cond, d in runs.items():
        churn = d[d.iteration > 0]
        for m in SUMMARY_METRICS:
            if m not in d or d[m].notna().sum() < 3:
                continue
            s = churn[["iteration", m]].dropna()
            first = d[m].dropna().iloc[0]
            last = d[m].dropna().iloc[-1]
            slope = tau = p = np.nan
            if len(s) >= 6 and s[m].std() > 0:
                # Theil-Sen é O(n²) em memória: com dezenas de milhares de iterações
                # (runs por tempo) estoura a RAM. Usa uma amostra igualmente espaçada.
                ss = s.iloc[np.linspace(0, len(s) - 1, min(len(s), THEIL_SEN_MAX_POINTS)).astype(int)]
                slope = stats.theilslopes(ss[m], ss.iteration)[0] * 1000
                r = stats.kendalltau(s.iteration, s[m])
                tau, p = r.statistic, r.pvalue
            rows.append({
                "condition": cond, "metric": m, "n_iterations": int(d.iteration.max()),
                "first": first, "last": last, "change": last - first,
                "theil_sen_per_1000_it": slope, "kendall_tau": tau, "kendall_p_naive": p,
            })
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--root", default=config.OUTPUT_ROOT)
    a = ap.parse_args()
    run_dir = os.path.join(a.root, a.run_name)
    out = os.path.join(run_dir, "analysis")
    os.makedirs(out, exist_ok=True)
    runs = load(run_dir)
    if not runs:
        raise SystemExit(f"nenhum iterations.csv em {run_dir}")

    panel(runs, ["unreach_q0", "unreach_union", "unreach_ever", "unreach_new", "unreach_recovered",
                 "self_miss_rate_top1"], "fig_unreachable.png",
          "Pontos inalcançáveis (busca exaustiva ef = N, como Xiao et al.)", out)
    panel(runs, ["unreach_q0_rate", "struct_unreach_bfs_rate", "struct_unreach_indeg0_rate",
                 "struct_frac_indeg0_le1", "struct_indeg0_mean", "seg_points_in_plain"],
          "fig_hypothesis.png",
          "Teste da hipótese: fração inalcançável por motor/condição (struct_* = grafo lido do hnswlib)", out)
    panel(runs, ["recall_at_100", "recall_at_10", "recall_at_1"], "fig_recall.png",
          f"Recall com ef = {config.SEARCH_EF} (Xiao: recall@100, ef = 800)", out)
    panel(runs, ["update_ms_per_point", "delete_ms_per_point", "insert_ms_per_point", "wait_optimizer_s",
                 "opt_new_duration_s"], "fig_update_time.png", "Custo das atualizações", out,
          {"update_ms_per_point": "ms / ponto", "wait_optimizer_s": "s"})
    panel(runs, ["query_time_avg_ms", "lat_p50_ms", "lat_p95_ms", "lat_p99_ms"], "fig_query_time.png",
          "Tempo de consulta", out)
    panel(runs, ["seg_deleted_vectors", "seg_max_deleted_ratio", "seg_total", "seg_points_in_plain",
                 "opt_new_indexing", "opt_new_merge", "opt_new_vacuum", "opt_new_cancelled"],
          "fig_index_state.png", "Estado do índice e otimizador", out)
    panel(runs, ["w_tombstones", "w_vector_index_size", "go_heap_inuse_mb", "go_heap_idle_mb",
                 "proc_resident_mb", "server_rss_mb", "go_goroutines", "wait_cleanup_s"],
          "fig_weaviate.png", "Weaviate: tombstones, índice e memória do processo (Go)", out)
    panel(runs, ["qdrant_rss_mb", "jemalloc_allocated_mb", "jemalloc_resident_mb", "jemalloc_retained_mb",
                 "container_mem_mb", "container_mem_anon_mb", "container_mem_kernel_mb", "storage_disk_mb",
                 "proc_open_mmaps"], "fig_resources.png", "Recursos", out)
    ef_curves(run_dir, runs, out)
    s = summary(runs)
    s.to_csv(os.path.join(out, "summary.csv"), index=False)
    print(s.to_string(index=False, float_format=lambda x: f"{x:.4g}"))
    print(f"\nfiguras e summary.csv em {out}")


if __name__ == "__main__":
    main()
