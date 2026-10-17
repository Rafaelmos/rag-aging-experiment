"""
Relatório da bancada de teste da hipótese (run_prova.sh).

Para cada braço (hnswlib, frozen, no_healing, default, no_vacuum) e cada
semente, extrai:
  - fração inalcançável no baseline e ao final;
  - variação (final − baseline);
  - inclinação de Theil-Sen da fração inalcançável por 100 iterações;
  - recall@100 inicial e final.
Depois agrega por braço (média e desvio entre sementes, n = nº de sementes)
e compara cada braço do Qdrant com o controle positivo e com `frozen`
(diferença de inclinação média, IC 95 % por bootstrap sobre as sementes).

A unidade estatística é a EXECUÇÃO (semente), não a iteração.

Uso:
    python -m xiao_gist.prova_report --n-base 100000 --seeds 42 43 44
"""
from __future__ import annotations

import argparse
import os

import numpy as np
import pandas as pd
from scipy import stats

from . import config

ARMS = ["hnswlib", "frozen", "no_healing", "default", "no_vacuum"]


def per_run(path, arm, seed, horizon):
    d = pd.read_csv(path).drop_duplicates("iteration", keep="last").sort_values("iteration")
    if horizon:
        d = d[d.iteration <= horizon]
    d = d.dropna(subset=["unreach_q0_rate"])
    if len(d) < 3:
        return None
    churn = d[d.iteration > 0]
    slope = stats.theilslopes(churn.unreach_q0_rate, churn.iteration)[0] * 100 if len(churn) >= 3 else np.nan
    return {
        "arm": arm, "seed": seed, "iterations": int(d.iteration.max()),
        "unreach_rate_base": d.unreach_q0_rate.iloc[0], "unreach_rate_final": d.unreach_q0_rate.iloc[-1],
        "unreach_rate_change": d.unreach_q0_rate.iloc[-1] - d.unreach_q0_rate.iloc[0],
        "unreach_rate_slope_per_100it": slope,
        "unreach_ever_final": d.unreach_ever.iloc[-1] if "unreach_ever" in d else np.nan,
        "recall100_base": d.recall_at_100.iloc[0], "recall100_final": d.recall_at_100.iloc[-1],
        "struct_bfs_final": d["struct_unreach_bfs"].dropna().iloc[-1] if "struct_unreach_bfs" in d and d["struct_unreach_bfs"].notna().any() else np.nan,
    }


def boot_diff(a, b, n=5000, seed=0):
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 2 or len(b) < 2:
        return np.nan, np.nan
    d = [rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean() for _ in range(n)]
    return np.percentile(d, 2.5), np.percentile(d, 97.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-base", type=int, required=True)
    ap.add_argument("--seeds", nargs="+", required=True)
    ap.add_argument("--root", default=config.OUTPUT_ROOT)
    ap.add_argument("--horizon", type=int, default=0,
                    help="comparar só até esta iteração (0 = tudo); use o mesmo horizonte do frozen para comparar com ele")
    a = ap.parse_args()

    rows = []
    for seed in a.seeds:
        for arm in ARMS:
            p = os.path.join(a.root, f"prova_n{a.n_base}_s{seed}", arm, "iterations.csv")
            if os.path.exists(p):
                r = per_run(p, arm, seed, a.horizon)
                if r:
                    rows.append(r)
    if not rows:
        raise SystemExit("nenhum resultado encontrado")
    runs = pd.DataFrame(rows)
    agg = runs.groupby("arm").agg(
        n_runs=("seed", "count"),
        slope_mean=("unreach_rate_slope_per_100it", "mean"), slope_sd=("unreach_rate_slope_per_100it", "std"),
        change_mean=("unreach_rate_change", "mean"), change_sd=("unreach_rate_change", "std"),
        final_mean=("unreach_rate_final", "mean"), recall_final_mean=("recall100_final", "mean"),
    ).reindex([x for x in ARMS if x in set(runs.arm)])

    comp = []
    for ref in ("hnswlib", "frozen"):
        if ref not in set(runs.arm):
            continue
        for arm in agg.index:
            if arm == ref:
                continue
            x = runs[runs.arm == arm].unreach_rate_slope_per_100it
            y = runs[runs.arm == ref].unreach_rate_slope_per_100it
            lo, hi = boot_diff(x, y)
            comp.append({"arm": arm, "reference": ref, "slope_diff_mean": x.mean() - y.mean(),
                         "ci95_lo": lo, "ci95_hi": hi, "n_arm": len(x), "n_ref": len(y)})
    comp = pd.DataFrame(comp)

    out = os.path.join(a.root, f"prova_n{a.n_base}_summary.csv")
    runs.to_csv(out.replace("_summary.csv", "_runs.csv"), index=False)
    agg.to_csv(out)
    comp.to_csv(out.replace("_summary.csv", "_comparisons.csv"), index=False)
    pd.set_option("display.width", 200)
    print("== por execução ==\n", runs.to_string(index=False, float_format=lambda v: f"{v:.5g}"))
    print("\n== por braço (média entre sementes) ==\n", agg.to_string(float_format=lambda v: f"{v:.5g}"))
    if not comp.empty:
        print("\n== inclinação vs referência (IC 95 % bootstrap sobre sementes) ==\n",
              comp.to_string(index=False, float_format=lambda v: f"{v:.5g}"))
    print(f"\ngravado em {out} (+ _runs.csv, _comparisons.csv)")


if __name__ == "__main__":
    main()
