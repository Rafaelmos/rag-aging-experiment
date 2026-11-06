"""
Relatório comparativo churn × controle no Weaviate (execuções por tempo).

Lê data/xiao_gist/<run>/<cenário>/iterations.csv, agrega por hora decorrida
e compara w_default (com churn) com w_control (sem churn) pelo mesmo eixo de
tempo. Gera:
    <run>/RELATORIO_24h.md        tabelas e leitura automática (neutra)
    <run>/horario_<cenário>.csv   médias por hora
    <run>/fig_24h.png             memória, heap, índice, latência, recall, inalcançáveis por hora

Uso:
    python -m xiao_gist.weaviate_report --run-name w24_pdfs_s42
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from scipy import stats

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from . import config

METRICS = [
    ("proc_resident_mb", "Memória residente do processo (MB)"),
    ("go_heap_inuse_mb", "Heap do Go em uso (MB)"),
    ("go_heap_alloc_mb", "Heap do Go alocado (MB)"),
    ("storage_disk_mb", "Disco (MB)"),
    ("w_vector_index_size", "Capacidade do índice"),
    ("w_tombstones", "Tombstones pendentes"),
    ("query_time_avg_ms", "Tempo médio de consulta (ms)"),
    ("lat_p95_ms", "Latência p95 (ms)"),
    ("lat_p99_ms", "Latência p99 (ms)"),
    ("recall_at_10", "recall@10"),
    ("recall_at_100", "recall@100"),
    ("unreach_q0", "Pontos inalcançáveis"),
    ("unreach_ever", "Já inalcançáveis alguma vez"),
]
COLORS = {"w_default": "#d62728", "w_control": "#7f7f7f", "w_cleanup": "#8c564b", "w_no_cleanup": "#17becf"}


def load(run_dir):
    out = {}
    for sc in sorted(os.listdir(run_dir)):
        p = os.path.join(run_dir, sc, "iterations.csv")
        if not os.path.exists(p):
            continue
        d = pd.read_csv(p).drop_duplicates("iteration", keep="last").sort_values("iteration")
        d = d[d.iteration > 0].copy()
        if d.empty:
            continue
        d["hours"] = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600
        d["hour"] = d.hours.astype(int)
        done = os.path.join(run_dir, sc, "done.json")
        d.attrs["done"] = json.load(open(done)) if os.path.exists(done) else None
        out[sc] = d
    return out


def trend(d, m):
    s = d[["hours", m]].dropna()
    if len(s) < 10 or s[m].std() == 0:
        return np.nan, np.nan, np.nan
    hourly = s.groupby(s.hours.astype(int))[m].mean()
    slope = stats.theilslopes(hourly.values, hourly.index.values)[0] if len(hourly) >= 3 else np.nan
    tau = stats.kendalltau(hourly.index.values, hourly.values).statistic if len(hourly) >= 3 else np.nan
    # 2ª metade sozinha: o crescimento persiste ou estabilizou?
    half = hourly[hourly.index >= hourly.index.max() / 2]
    slope2 = stats.theilslopes(half.values, half.index.values)[0] if len(half) >= 3 else np.nan
    return slope, tau, slope2


def fmt(v, nd=4):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "—"
    return f"{v:.{nd}g}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--root", default=config.OUTPUT_ROOT)
    a = ap.parse_args()
    run_dir = os.path.join(a.root, a.run_name)
    runs = load(run_dir)
    if not runs:
        raise SystemExit(f"nenhum iterations.csv em {run_dir}")

    lines = [f"# Relatório 24 h: Weaviate, churn × controle ({a.run_name})", "",
             f"Gerado em {datetime.now(timezone.utc).isoformat()} por `xiao_gist/weaviate_report.py`.",
             "Leitura automática: confirme nas figuras antes de usar no texto.", "",
             "## Execuções", "", "| Cenário | Iterações | Horas | Término |", "|---|---|---|---|"]
    for sc, d in runs.items():
        done = d.attrs["done"]
        lines.append(f"| `{sc}` | {int(d.iteration.max())} | {d.hours.iloc[-1]:.2f} | "
                     f"{done['reason'] if done else 'incompleto'} |")

    rows = []
    for sc, d in runs.items():
        hourly = d.groupby("hour")[[m for m, _ in METRICS if m in d]].mean()
        hourly.to_csv(os.path.join(run_dir, f"horario_{sc}.csv"))
        first_h, last_h = hourly.index.min(), hourly.index.max()
        for m, label in METRICS:
            if m not in d or d[m].notna().sum() < 3:
                continue
            ini = hourly[m].loc[first_h] if first_h in hourly.index else np.nan
            fim = hourly[m].loc[last_h]
            slope, tau, slope2 = trend(d, m)
            rows.append({"cenario": sc, "metrica": m, "rotulo": label, "hora_inicial": ini, "hora_final": fim,
                         "variacao_pct": (fim - ini) / abs(ini) * 100 if ini else np.nan,
                         "inclinacao_por_h": slope, "tau_kendall": tau, "inclinacao_2a_metade_por_h": slope2,
                         "max": d[m].max(), "min": d[m].min()})
    t = pd.DataFrame(rows)
    t.to_csv(os.path.join(run_dir, "resumo_24h.csv"), index=False)

    lines += ["", "## Métricas (média da 1ª hora → média da última hora)", "",
              "| Métrica | Cenário | 1ª hora | Última hora | Variação | Inclinação/h | τ | Inclinação/h 2ª metade |",
              "|---|---|---|---|---|---|---|---|"]
    for m, label in METRICS:
        for _, r in t[t.metrica == m].iterrows():
            lines.append(f"| {label} | `{r.cenario}` | {fmt(r.hora_inicial)} | {fmt(r.hora_final)} | "
                         f"{fmt(r.variacao_pct, 3)} % | {fmt(r.inclinacao_por_h)} | {fmt(r.tau_kendall, 2)} | "
                         f"{fmt(r.inclinacao_2a_metade_por_h)} |")

    # comparação churn × controle
    if "w_default" in runs and "w_control" in runs:
        lines += ["", "## Churn × controle (diferença das variações)", "",
                  "| Métrica | Δ w_default | Δ w_control | Diferença (churn − controle) |", "|---|---|---|---|"]
        notes = []
        for m, label in METRICS:
            x = t[(t.metrica == m) & (t.cenario == "w_default")]
            y = t[(t.metrica == m) & (t.cenario == "w_control")]
            if x.empty or y.empty:
                continue
            dx = x.hora_final.iloc[0] - x.hora_inicial.iloc[0]
            dy = y.hora_final.iloc[0] - y.hora_inicial.iloc[0]
            lines.append(f"| {label} | {fmt(dx)} | {fmt(dy)} | {fmt(dx - dy)} |")
            tau_x, s2 = x.tau_kendall.iloc[0], x.inclinacao_2a_metade_por_h.iloc[0]
            if m in ("proc_resident_mb", "go_heap_inuse_mb", "w_vector_index_size", "storage_disk_mb",
                     "lat_p95_ms", "lat_p99_ms"):
                if np.isfinite(tau_x) and tau_x > 0.6 and abs(dx) > abs(dy) * 3:
                    persist = ("e continua crescendo na 2ª metade" if np.isfinite(s2) and s2 > 0
                               else "mas estabiliza na 2ª metade")
                    notes.append(f"- **{label}**: cresce com churn (τ = {tau_x:.2f}) muito mais que no controle, {persist}.")
                elif np.isfinite(tau_x):
                    notes.append(f"- {label}: sem tendência clara atribuível ao churn (τ = {tau_x:.2f}).")
            if m in ("recall_at_10", "unreach_q0"):
                lo, hi = x["min"].iloc[0], x["max"].iloc[0]
                notes.append(f"- {label} com churn: mínimo {fmt(lo)}, máximo {fmt(hi)}.")
        lines += ["", "## Leitura automática", ""] + notes + [
            "", "Critério usado: tendência por hora com τ de Kendall > 0,6 e variação ao menos 3× a do controle. "
            "Unidade estatística = execução; com uma semente, isto é indício, não prova. "
            "Confirmar com réplicas (SEED=43, 44)."]

    # figura
    show = [(m, l) for m, l in METRICS if any(m in d for d in runs.values())]
    ncol = 3
    nrow = int(np.ceil(len(show) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(15, 3.4 * nrow), squeeze=False)
    for ax, (m, label) in zip(axes.flat, show):
        for sc, d in runs.items():
            if m in d and d[m].notna().any():
                h = d.groupby("hour")[m].mean()
                ax.plot(h.index, h.values, label=sc, color=COLORS.get(sc), lw=1.4)
        ax.set_title(label, fontsize=10)
        ax.set_xlabel("horas")
        ax.grid(alpha=0.3)
    for ax in list(axes.flat)[len(show):]:
        ax.axis("off")
    axes.flat[0].legend(fontsize=8)
    fig.suptitle(f"{a.run_name}: médias por hora")
    fig.tight_layout()
    fig.savefig(os.path.join(run_dir, "fig_24h.png"), dpi=120)
    plt.close(fig)
    lines += ["", "![médias por hora](fig_24h.png)", ""]

    with open(os.path.join(run_dir, "RELATORIO_24h.md"), "w") as f:
        f.write("\n".join(lines))
    print("\n".join(lines[:60]))
    print(f"\nrelatório: {os.path.join(run_dir, 'RELATORIO_24h.md')}")


if __name__ == "__main__":
    main()
