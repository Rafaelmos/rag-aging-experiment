"""Painel das colunas principais de um cenário: valor por iteração + média por hora.

Reproduz as figuras colunas_<cenário>.png do w24 (que não tinham script no repositório)
e faz o equivalente para o Qdrant. O motor sai do prefixo do cenário (w_ ou q_).

Uso:
    python -m xiao_gist.plot_colunas_principais --run-name q24_pdfs_s42
    python -m xiao_gist.plot_colunas_principais --run-name q24_pdfs_s42 --conditions q_default

Saída: data/xiao_gist/<run>/colunas_<cenário>.png
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from . import config  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

from .plot_columns import GRID, INK, INK2, MEAN, RAW, SURF, style  # noqa: E402

ROOT = Path(config.OUTPUT_ROOT)

QUALIDADE = "Qualidade de busca"
LATENCIA = "Latência e ritmo"
MEMORIA = "Memória do processo"

_COMUNS = [
    ("recall_at_10", QUALIDADE, "recall@10", 1),
    ("recall_at_100", QUALIDADE, "recall@100", 1),
    ("unreach_q0", QUALIDADE, "Pontos inalcançáveis (q0)", 1),
    ("unreach_ever", QUALIDADE, "Já inalcançáveis alguma vez", 1),
    ("self_miss_rate_top1", QUALIDADE, "Auto-busca: taxa de falha top-1", 1),
    ("lat_p50_ms", LATENCIA, "Latência p50 (ms)", 1),
    ("lat_p95_ms", LATENCIA, "Latência p95 (ms)", 1),
    ("lat_p99_ms", LATENCIA, "Latência p99 (ms)", 1),
    ("query_time_avg_ms", LATENCIA, "Tempo médio de consulta (ms)", 1),
    ("iter_wall_s", LATENCIA, "Duração da iteração (s)", 1),
    ("update_ms_per_point", LATENCIA, "Update por ponto (ms)", 1),
]

# (coluna, grupo, título, divisor)
PAINEIS = {
    "w": _COMUNS + [
        ("w_tombstones", "Weaviate", "Tombstones pendentes", 1),
        ("w_vector_index_size", "Weaviate", "Capacidade do índice (milhões)", 1e6),
        ("w_maintenance_ms", "Weaviate", "Manutenção (ms)", 1),
        ("storage_disk_mb", "Weaviate", "Disco (MB)", 1),
        ("proc_resident_mb", MEMORIA, "Memória residente (MB)", 1),
        ("go_heap_inuse_mb", MEMORIA, "Heap do Go em uso (MB)", 1),
        ("go_heap_alloc_mb", MEMORIA, "Heap do Go alocado (MB)", 1),
        ("go_sys_mb", MEMORIA, "Memória obtida do SO pelo Go (MB)", 1),
        ("go_goroutines", MEMORIA, "Goroutines", 1),
        ("proc_open_fds", MEMORIA, "Descritores abertos", 1),
    ],
    "q": _COMUNS + [
        ("seg_deleted_vectors", "Qdrant", "Vetores deletados pendentes", 1),
        ("seg_vectors", "Qdrant", "Vetores nos segmentos (vivos + deletados)", 1),
        ("seg_total", "Qdrant", "Segmentos", 1),
        ("opt_count_total", "Qdrant", "Otimizações (acumulado)", 1),
        ("storage_disk_mb", "Qdrant", "Disco (GB)", 1e3),
        ("qdrant_rss_mb", MEMORIA, "Memória residente (MB)", 1),
        ("jemalloc_active_mb", MEMORIA, "jemalloc em uso (MB)", 1),
        ("jemalloc_allocated_mb", MEMORIA, "jemalloc alocado (MB)", 1),
        ("jemalloc_retained_mb", MEMORIA, "jemalloc retido (MB)", 1),
        ("qdrant_mmaps", MEMORIA, "Mapeamentos de memória", 1),
        ("qdrant_threads", MEMORIA, "Threads", 1),
    ],
}


def plot(run: str, cond: str) -> Path:
    paineis = PAINEIS[cond.split("_", 1)[0]]
    d = pd.read_csv(ROOT / run / cond / "iterations.csv", low_memory=False)
    d = d.drop_duplicates("iteration", keep="last").sort_values("iteration")
    d = d[d.iteration > 0]
    h = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600
    paineis = [p for p in paineis if p[0] in d and pd.to_numeric(d[p[0]], errors="coerce").notna().any()]

    ncol = 4
    nrow = -(-len(paineis) // ncol)
    fig, axes = plt.subplots(nrow, ncol, figsize=(17, 3.05 * nrow + 0.9), facecolor=SURF, squeeze=False)
    for ax in axes.flat[len(paineis):]:
        ax.set_visible(False)
    hmax = max(h.iloc[-1], 0.1)
    for ax, (col, grupo, titulo, div) in zip(axes.flat, paineis):
        style(ax, hmax)
        ax.set_xticks(range(0, int(hmax) + 1, 6))
        ax.set_title(titulo, fontsize=11, loc="left", color=INK, pad=6)
        ax.text(0, 1.13, grupo.upper(), transform=ax.transAxes, fontsize=7.5, color=INK2)
        s = pd.to_numeric(d[col], errors="coerce") / div
        m = s.notna()
        ax.plot(h[m], s[m], color=RAW, lw=0.6, rasterized=True)
        hourly = s.groupby(h.astype(int)).mean()
        ax.plot(hourly.index + 0.5, hourly.values, color=MEAN, lw=2)
        ax.ticklabel_format(axis="y", useOffset=False)
    n = f"{len(d):,}".replace(",", ".")
    fig.suptitle(f"{cond}  ·  {run}  ·  {n} iterações em {hmax:.0f} h", x=0.01, ha="left",
                 fontsize=15, fontweight="bold", color=INK)
    fig.legend([Line2D([], [], color=RAW, lw=2), Line2D([], [], color=MEAN, lw=2)],
               ["valor por iteração", "média por hora"], loc="upper right", ncol=2, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.965 if nrow > 3 else 0.93), h_pad=2.2)
    out = ROOT / run / f"colunas_{cond}.png"
    fig.savefig(out, dpi=130, facecolor=SURF)
    plt.close(fig)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--conditions", nargs="+", help="padrão: todos os cenários da rodada")
    a = ap.parse_args()
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": GRID, "text.color": INK,
                         "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})
    conds = a.conditions or sorted(p.parent.name for p in (ROOT / a.run_name).glob("*/iterations.csv"))
    for c in conds:
        print(plot(a.run_name, c))


if __name__ == "__main__":
    main()
