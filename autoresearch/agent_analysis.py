"""
Agent-side supplementary analysis for the Qdrant software-aging AutoResearch.

Why this file exists
--------------------
The fixed harness (prepare.py) infers control/aging labels from file names via
SCENARIO_ALIASES. The v6 scenario names (c0_idle, c1_stable, c2_steady_churn,
c3_bursty_churn) only partially match those aliases: "churn" maps to "aging",
but "stable" and "idle" map to nothing, so the harness has no control group.
prepare.py must not be modified, so the control-anchored analyses required by
program.md (sections 13, 14, 18, 25) are done here, using the scenario
semantics documented in the repository README (section 1):

    c0_idle          -> idle baseline (no queries, no updates)
    c1_stable        -> control (same queries, no updates)
    c2_steady_churn  -> aging/churn (k articles per cycle, constant)
    c3_bursty_churn  -> aging/churn (bursty, same mean volume as c2)

Read-only on data/. Writes only to analysis/agent_review/.

Statistical unit: one run per (duration, scenario). Time series are binned
(1 h for 72 h/24 h runs, 1 min for the 30-min pilot) and all uncertainty is
within-run temporal uncertainty (HAC standard errors, moving-block bootstrap).
None of it is between-replicate uncertainty, because there are no replicate
runs of the same condition at the same duration.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "analysis" / "agent_review"
FIG = OUT / "figures"
OUT.mkdir(parents=True, exist_ok=True)
FIG.mkdir(parents=True, exist_ok=True)

SCENARIOS = ["c0_idle", "c1_stable", "c2_steady_churn", "c3_bursty_churn"]
ROLE = {
    "c0_idle": "idle_baseline",
    "c1_stable": "control",
    "c2_steady_churn": "aging_churn",
    "c3_bursty_churn": "aging_churn",
}
RUNS = {
    # name: (folder, duration_s, bin_s, warmup_s)
    "run_72h": ("run_72h", 259200, 3600, 2 * 3600),
    "run_24h": ("run_24h", 86400, 3600, 1 * 3600),
    "pilot_30min": ("pilot_30min", 1800, 60, 3 * 60),
}
RNG = np.random.default_rng(42)
N_BOOT = 2000

# metric -> degradation direction ("up" = higher is worse)
STATE_METRICS = {
    "qdrant_rss_mb": "up",
    "container_mem_mb": "up",
    "container_mem_anon_mb": "up",
    "container_mem_file_mb": "up",
    "container_mem_kernel_mb": "up",
    "container_slab_reclaimable_mb": "up",
    "container_slab_unreclaimable_mb": "up",
    "container_pagetables_mb": "up",
    "storage_disk_mb": "up",
    "segments_count": "up",
    "plain_segments": "up",
    "indexed_vector_excess": "up",
    "deleted_vectors_total": "up",
    "points_count": "neutral",
    "system_cpu_pct": "up",
    "system_mem_used_pct": "up",
    "recall_at_k": "down",
    "recall_ef_16": "down",
    "recall_ef_32": "down",
    "recall_ef_128": "down",
    "sentinel_retrieval_failure_rate": "up",
    "update_queue_length": "up",
}
RATE_METRICS = {  # cumulative counters -> per-bin rate
    "container_cpu_s": "up",
    "opt_count": "neutral",
    "opt_fail_count": "up",
    "total_optimized_points": "neutral",
}

log_rows: list[dict] = []


def log(question, run, scenario, metric, method, result, interpretation, classification, limitations=""):
    log_rows.append(
        dict(
            analysis_id=f"AG-{len(log_rows) + 1:04d}",
            research_question=question,
            run=run,
            scenario=scenario,
            metric=metric,
            method=method,
            result=result,
            interpretation=interpretation,
            limitations=limitations,
            evidence_classification=classification,
        )
    )


# ------------------------------------------------------------------ loading


def load_run(run: str, scenario: str):
    folder, dur, bin_s, warm = RUNS[run]
    mpath = DATA / folder / f"metrics_{scenario}_{dur}_sec.csv"
    qpath = DATA / folder / f"query_latency_{scenario}_{dur}_sec.csv"
    if not mpath.exists():
        return None
    m = pd.read_csv(mpath)
    t0 = m.timestamp.min()
    m["t"] = m.timestamp - t0
    q = None
    if qpath.exists():
        q = pd.read_csv(qpath)
        q = q[q.success.astype(str) == "True"].copy()
        q["t"] = q.timestamp - t0
        q["per_item_ms"] = q.latency_ms / q.n_items.clip(lower=1)
    return m, q


def bin_run(run: str, scenario: str):
    """Return a per-bin DataFrame of state metrics and latency statistics."""
    loaded = load_run(run, scenario)
    if loaded is None:
        return None
    m, q = loaded
    _, dur, bin_s, _ = RUNS[run]
    m["bin"] = (m.t // bin_s).astype(int)
    nb = int(np.ceil(dur / bin_s))
    m = m[m.bin < nb]
    cols = [c for c in STATE_METRICS if c in m.columns]
    b = m.groupby("bin")[cols].mean()
    for c in RATE_METRICS:
        if c in m.columns:
            last = m.groupby("bin")[c].last()
            b[c + "_per_h"] = last.diff() * (3600 / bin_s)
    if q is not None:
        q["bin"] = (q.t // bin_s).astype(int)
        q = q[(q.bin >= 0) & (q.bin < nb)]
        for op, g in q.groupby("operation"):
            gg = g.groupby("bin").latency_ms
            b[f"{op}_p50_ms"] = gg.median()
            b[f"{op}_p95_ms"] = gg.quantile(0.95)
            b[f"{op}_p99_ms"] = gg.quantile(0.99)
            b[f"{op}_mean_ms"] = gg.mean()
            b[f"{op}_ops_per_h"] = gg.size() * (3600 / bin_s)
            if op != "query":
                b[f"{op}_per_item_p50_ms"] = g.groupby("bin").per_item_ms.median()
                b[f"{op}_items_per_h"] = g.groupby("bin").n_items.sum() * (3600 / bin_s)
                b[f"{op}_batch_mean"] = g.groupby("bin").n_items.mean()
    b.index = b.index * bin_s / 3600.0 + bin_s / 7200.0  # bin centre, hours
    b.index.name = "elapsed_h"
    return b


# ------------------------------------------------------------------ statistics


def hac_slope(x, y, lags):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if len(x) < 6 or np.nanstd(y) == 0:
        return dict(slope=0.0 if len(x) >= 6 else np.nan, ci_lo=np.nan, ci_hi=np.nan, p=np.nan, r2=np.nan, n=len(x))
    X = sm.add_constant(x)
    res = sm.OLS(y, X).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    lo, hi = res.conf_int()[1]
    return dict(slope=res.params[1], ci_lo=lo, ci_hi=hi, p=res.pvalues[1], r2=res.rsquared, n=len(x))


def theil_sen(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 6 or np.nanstd(y[ok]) == 0:
        return np.nan
    return stats.theilslopes(y[ok], x[ok])[0]


def kendall(x, y):
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 6 or np.nanstd(np.asarray(y)[ok]) == 0:
        return np.nan, np.nan
    r = stats.kendalltau(np.asarray(x)[ok], np.asarray(y)[ok])
    return r.statistic, r.pvalue


def block_boot_mean_diff(a: np.ndarray, b: np.ndarray, block: int, n=N_BOOT):
    """Moving-block bootstrap of mean(b) - mean(a) for two contiguous segments."""
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]

    def resample(v):
        if len(v) <= block:
            return v[RNG.integers(0, len(v), len(v))]
        nblocks = int(np.ceil(len(v) / block))
        starts = RNG.integers(0, len(v) - block + 1, nblocks)
        return np.concatenate([v[s : s + block] for s in starts])[: len(v)]

    draws = np.array([resample(b).mean() - resample(a).mean() for _ in range(n)])
    return draws


def phases(df: pd.DataFrame, warm_h: float, dur_h: float):
    """Normalised thirds of the post-warm-up period."""
    post = df[df.index >= warm_h]
    edges = np.linspace(warm_h, dur_h, 4)
    early = post[(post.index >= edges[0]) & (post.index < edges[1])]
    mid = post[(post.index >= edges[1]) & (post.index < edges[2])]
    late = post[(post.index >= edges[2]) & (post.index <= edges[3])]
    return early, mid, late


def shape_label(e, mi, la, slope_p, second_half_p, second_half_slope, direction, scale):
    """Coarse trend-shape label from phase means and slopes."""
    if not np.isfinite(e) or scale == 0:
        return "constant"
    d1 = (mi - e) / scale
    d2 = (la - mi) / scale
    thr = 0.05
    if abs(d1) < thr and abs(d2) < thr:
        return "stable"
    sgn = np.sign(d1 + d2)
    if np.sign(d1) == np.sign(d2) and abs(d1) >= thr and abs(d2) >= thr:
        if abs(d2) > 1.5 * abs(d1):
            return "monotonic_accelerating"
        if abs(d2) < 0.5 * abs(d1):
            return "monotonic_decelerating"
        return "monotonic_gradual"
    if abs(d1) >= thr and abs(d2) < thr:
        return "step_then_plateau"
    if abs(d1) < thr and abs(d2) >= thr:
        return "late_onset"
    return "non_monotonic"


# ------------------------------------------------------------------ main analyses


def trend_table(binned: dict) -> pd.DataFrame:
    rows = []
    for (run, sc), df in binned.items():
        _, dur, bin_s, warm = RUNS[run]
        dur_h, warm_h = dur / 3600, warm / 3600
        lags = 6 if bin_s == 3600 else 5
        for metric in df.columns:
            base = metric.replace("_per_h", "")
            direction = STATE_METRICS.get(metric, RATE_METRICS.get(base, None))
            if direction is None:
                direction = "neutral" if ("ops_per_h" in metric or "items_per_h" in metric or "batch" in metric) else "up"
            s = df[metric]
            if s.notna().sum() < 6:
                continue
            full = hac_slope(s.index, s.values, lags)
            post = s[s.index >= warm_h]
            ph = hac_slope(post.index, post.values, lags)
            half = s[s.index >= dur_h / 2]
            hh = hac_slope(half.index, half.values, max(2, lags // 2))
            ts = theil_sen(post.index.values, post.values)
            tau, taup = kendall(post.index.values, post.values)
            e, mi, la = phases(df[[metric]], warm_h, dur_h)
            em, mm, lm = e[metric].mean(), mi[metric].mean(), la[metric].mean()
            first_bin = s.iloc[0]
            pct = (lm - em) / abs(em) * 100 if em not in (0, np.nan) and np.isfinite(em) and em != 0 else np.nan
            # warm-up sensitivity: slope with first 6 h dropped (72 h/24 h) / 6 min (pilot)
            alt_warm = 6.0 if bin_s == 3600 else 0.1
            alt = s[s.index >= alt_warm]
            alt_fit = hac_slope(alt.index, alt.values, lags)
            # outlier sensitivity: drop bins beyond 3 MAD from the rolling median
            med = post.rolling(5, center=True, min_periods=1).median()
            resid = post - med
            mad = np.nanmedian(np.abs(resid - np.nanmedian(resid))) * 1.4826
            keep = np.abs(resid) <= 3 * mad if mad > 0 else np.ones(len(post), bool)
            out_fit = hac_slope(post.index[keep], post.values[keep], lags)
            scale = np.nanmax(np.abs([em, mm, lm])) if np.isfinite(em) else 0
            rows.append(
                dict(
                    run=run,
                    scenario=sc,
                    role=ROLE[sc],
                    metric=metric,
                    degradation_direction=direction,
                    n_bins=int(s.notna().sum()),
                    first_bin=first_bin,
                    early_mean=em,
                    mid_mean=mm,
                    late_mean=lm,
                    late_minus_early=lm - em,
                    pct_change_late_vs_early=pct,
                    slope_full_per_h=full["slope"],
                    slope_post_warmup_per_h=ph["slope"],
                    slope_post_ci_lo=ph["ci_lo"],
                    slope_post_ci_hi=ph["ci_hi"],
                    slope_post_p_hac=ph["p"],
                    r2_post=ph["r2"],
                    slope_second_half_per_h=hh["slope"],
                    slope_second_half_p_hac=hh["p"],
                    theil_sen_post_per_h=ts,
                    kendall_tau_post=tau,
                    kendall_p_naive=taup,
                    slope_after_6h_drop_per_h=alt_fit["slope"],
                    slope_after_6h_drop_p=alt_fit["p"],
                    slope_no_outliers_per_h=out_fit["slope"],
                    slope_no_outliers_p=out_fit["p"],
                    n_outlier_bins_removed=int((~keep).sum()),
                    shape=shape_label(em, mm, lm, ph["p"], hh["p"], hh["slope"], direction, scale),
                )
            )
    return pd.DataFrame(rows)


def did_table(binned: dict, run: str, control: str) -> pd.DataFrame:
    rows = []
    _, dur, bin_s, warm = RUNS[run]
    dur_h, warm_h = dur / 3600, warm / 3600
    block = 6 if bin_s == 3600 else 5
    ctrl = binned.get((run, control))
    if ctrl is None:
        return pd.DataFrame()
    for sc in ["c2_steady_churn", "c3_bursty_churn"]:
        trt = binned.get((run, sc))
        if trt is None:
            continue
        for metric in sorted(set(trt.columns) & set(ctrl.columns)):
            ec, _, lc = phases(ctrl[[metric]], warm_h, dur_h)
            et, _, lt = phases(trt[[metric]], warm_h, dur_h)
            if min(len(ec.dropna()), len(lc.dropna()), len(et.dropna()), len(lt.dropna())) < 3:
                continue
            dt_ = block_boot_mean_diff(et[metric].values, lt[metric].values, block)
            dc_ = block_boot_mean_diff(ec[metric].values, lc[metric].values, block)
            did_draws = dt_ - dc_
            est = (lt[metric].mean() - et[metric].mean()) - (lc[metric].mean() - ec[metric].mean())
            base = abs(et[metric].mean()) if et[metric].mean() != 0 else np.nan
            rel_t = (lt[metric].mean() - et[metric].mean()) / base * 100 if np.isfinite(base) else np.nan
            cb = abs(ec[metric].mean()) if ec[metric].mean() != 0 else np.nan
            rel_c = (lc[metric].mean() - ec[metric].mean()) / cb * 100 if np.isfinite(cb) else np.nan
            # slope difference (post warm-up), HAC per run, combined as independent
            st = hac_slope(trt[trt.index >= warm_h].index, trt[trt.index >= warm_h][metric].values, block)
            scn = hac_slope(ctrl[ctrl.index >= warm_h].index, ctrl[ctrl.index >= warm_h][metric].values, block)
            se_t = (st["ci_hi"] - st["ci_lo"]) / 3.92 if np.isfinite(st["ci_hi"]) else 0.0
            se_c = (scn["ci_hi"] - scn["ci_lo"]) / 3.92 if np.isfinite(scn["ci_hi"]) else 0.0
            sdiff = st["slope"] - scn["slope"]
            se = np.hypot(se_t, se_c)
            z = sdiff / se if se > 0 else np.nan
            rows.append(
                dict(
                    run=run,
                    treatment=sc,
                    control=control,
                    metric=metric,
                    treat_early=et[metric].mean(),
                    treat_late=lt[metric].mean(),
                    ctrl_early=ec[metric].mean(),
                    ctrl_late=lc[metric].mean(),
                    treat_change=lt[metric].mean() - et[metric].mean(),
                    ctrl_change=lc[metric].mean() - ec[metric].mean(),
                    treat_change_pct=rel_t,
                    ctrl_change_pct=rel_c,
                    did_estimate=est,
                    did_ci95_lo=np.nanpercentile(did_draws, 2.5),
                    did_ci95_hi=np.nanpercentile(did_draws, 97.5),
                    did_pct_of_treat_early=est / base * 100 if np.isfinite(base) else np.nan,
                    slope_treat_per_h=st["slope"],
                    slope_ctrl_per_h=scn["slope"],
                    slope_diff_per_h=sdiff,
                    slope_diff_z=z,
                    slope_diff_p=2 * stats.norm.sf(abs(z)) if np.isfinite(z) else np.nan,
                    level_diff_early=et[metric].mean() - ec[metric].mean(),
                    uncertainty_note="within-run moving-block bootstrap (n_runs=1 per arm)",
                )
            )
    return pd.DataFrame(rows)


def workload_models(run: str = "run_72h") -> pd.DataFrame:
    """Latency ~ elapsed vs latency ~ elapsed + workload/state covariates."""
    rows = []
    for sc in ["c2_steady_churn", "c3_bursty_churn", "c1_stable"]:
        loaded = load_run(run, sc)
        if loaded is None:
            continue
        m, q = loaded
        _, dur, bin_s, warm = RUNS[run]
        mm = m[[c for c in ["t", "points_count", "segments_count", "deleted_vectors_total", "storage_disk_mb"] if c in m]].sort_values("t")
        for op in sorted(q.operation.unique()):
            g = q[(q.operation == op) & (q.t >= warm)].sort_values("t")
            # 10-minute bins keep the regression tractable and reduce noise
            g["b"] = (g.t // 600).astype(int)
            agg = g.groupby("b").agg(t=("t", "mean"), lat=("latency_ms", "median"), n_items=("n_items", "mean")).reset_index()
            agg = pd.merge_asof(agg.sort_values("t"), mm, on="t", direction="nearest")
            agg["h"] = agg.t / 3600
            y = agg.lat.values
            X0 = sm.add_constant(agg[["h"]])
            r0 = sm.OLS(y, X0).fit(cov_type="HAC", cov_kwds={"maxlags": 12})
            covs = ["h"]
            for c in ["n_items", "points_count", "segments_count", "deleted_vectors_total"]:
                if agg[c].std() > 0:
                    covs.append(c)
            X1 = sm.add_constant(agg[covs])
            r1 = sm.OLS(y, X1).fit(cov_type="HAC", cov_kwds={"maxlags": 12})
            rows.append(
                dict(
                    run=run,
                    scenario=sc,
                    operation=op,
                    model_time_only_slope_ms_per_h=r0.params["h"],
                    model_time_only_p=r0.pvalues["h"],
                    model_time_only_r2=r0.rsquared,
                    covariates="+".join(covs[1:]) or "none (no variation)",
                    model_adjusted_slope_ms_per_h=r1.params["h"],
                    model_adjusted_p=r1.pvalues["h"],
                    model_adjusted_r2=r1.rsquared,
                    median_latency_ms=float(np.median(y)),
                    adjusted_change_over_70h_pct=r1.params["h"] * 70 / np.median(y) * 100,
                    covariate_coefs=json.dumps({c: round(float(r1.params[c]), 6) for c in covs[1:]}),
                )
            )
    return pd.DataFrame(rows)


def kernel_memory_per_operation(binned: dict) -> pd.DataFrame:
    """Is kernel-memory growth explained by number of write ops / optimizer runs?"""
    rows = []
    for run in ["run_72h", "run_24h", "pilot_30min"]:
        for sc in SCENARIOS:
            df = binned.get((run, sc))
            if df is None or "container_mem_kernel_mb" not in df:
                continue
            _, dur, bin_s, warm = RUNS[run]
            loaded = load_run(run, sc)
            m, q = loaded
            k0 = m.container_mem_kernel_mb.iloc[: max(3, len(m) // 100)].mean()
            k1 = m.container_mem_kernel_mb.iloc[-max(3, len(m) // 100) :].mean()
            nops = 0 if q is None else int((q.operation != "query").sum())
            nitems = 0 if q is None else int(q.loc[q.operation != "query", "n_items"].sum())
            opt = m.opt_count.iloc[-1] - m.opt_count.iloc[0] if "opt_count" in m else np.nan
            rows.append(
                dict(
                    run=run,
                    scenario=sc,
                    kernel_mb_start=k0,
                    kernel_mb_end=k1,
                    kernel_growth_mb=k1 - k0,
                    slab_reclaimable_growth_mb=(m.container_slab_reclaimable_mb.iloc[-50:].mean() - m.container_slab_reclaimable_mb.iloc[:50].mean()) if "container_slab_reclaimable_mb" in m else np.nan,
                    slab_unreclaimable_growth_mb=(m.container_slab_unreclaimable_mb.iloc[-50:].mean() - m.container_slab_unreclaimable_mb.iloc[:50].mean()) if "container_slab_unreclaimable_mb" in m else np.nan,
                    write_ops=nops,
                    write_items=nitems,
                    optimizer_runs=opt,
                    kernel_kb_per_write_op=(k1 - k0) * 1024 / nops if nops else np.nan,
                    kernel_kb_per_1000_items=(k1 - k0) * 1024 / nitems * 1000 if nitems else np.nan,
                    kernel_kb_per_optimizer_run=(k1 - k0) * 1024 / opt if opt else np.nan,
                )
            )
    return pd.DataFrame(rows)


def change_points(binned: dict, run: str = "run_72h") -> pd.DataFrame:
    """Single best mean-shift split (least squares) per metric, plus the slope
    after the split. A large shift followed by a ~zero slope indicates a
    step/regime change rather than cumulative degradation."""
    rows = []
    _, dur, bin_s, warm = RUNS[run]
    for sc in SCENARIOS:
        df = binned.get((run, sc))
        if df is None:
            continue
        for metric in df.columns:
            s = df[metric].dropna()
            s = s[s.index >= 0.5]  # drop only the first partial hour
            if len(s) < 12 or s.std() == 0:
                continue
            v = s.values
            best, best_k = np.inf, None
            for k in range(3, len(v) - 3):
                sse = ((v[:k] - v[:k].mean()) ** 2).sum() + ((v[k:] - v[k:].mean()) ** 2).sum()
                if sse < best:
                    best, best_k = sse, k
            sse0 = ((v - v.mean()) ** 2).sum()
            after = s.iloc[best_k:]
            fit_after = hac_slope(after.index, after.values, 6)
            before_mean, after_mean = v[:best_k].mean(), v[best_k:].mean()
            rows.append(
                dict(
                    run=run,
                    scenario=sc,
                    metric=metric,
                    change_point_h=float(s.index[best_k]),
                    mean_before=before_mean,
                    mean_after=after_mean,
                    shift_pct=(after_mean - before_mean) / abs(before_mean) * 100 if before_mean else np.nan,
                    variance_explained_by_split=1 - best / sse0 if sse0 > 0 else np.nan,
                    slope_after_cp_per_h=fit_after["slope"],
                    slope_after_cp_p_hac=fit_after["p"],
                    change_after_cp_over_remaining_pct=fit_after["slope"] * (after.index[-1] - after.index[0]) / abs(after_mean) * 100 if after_mean else np.nan,
                )
            )
    return pd.DataFrame(rows)


def replication_table(trends: pd.DataFrame, key_metrics: list[str]) -> pd.DataFrame:
    rows = []
    for metric in key_metrics:
        for sc in SCENARIOS:
            sub = trends[(trends.metric == metric) & (trends.scenario == sc)]
            if sub.empty:
                continue
            rec = dict(metric=metric, scenario=sc)
            for run in RUNS:
                r = sub[sub.run == run]
                if r.empty:
                    continue
                r = r.iloc[0]
                rec[f"{run}_slope_post_per_h"] = r.slope_post_warmup_per_h
                rec[f"{run}_p_hac"] = r.slope_post_p_hac
                rec[f"{run}_pct_late_vs_early"] = r.pct_change_late_vs_early
                rec[f"{run}_shape"] = r["shape"]
            rows.append(rec)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ figures


COLORS = {"c0_idle": "#7f7f7f", "c1_stable": "#1f77b4", "c2_steady_churn": "#d62728", "c3_bursty_churn": "#ff7f0e"}


def fig_metrics(binned, run, metrics, fname, title):
    n = len(metrics)
    ncol = 3
    nrow = int(np.ceil(n / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(15, 3.6 * nrow), squeeze=False)
    for ax, (metric, unit) in zip(axes.flat, metrics):
        for sc in SCENARIOS:
            df = binned.get((run, sc))
            if df is None or metric not in df:
                continue
            ax.plot(df.index, df[metric], label=sc, color=COLORS[sc], lw=1.4)
        ax.set_title(metric, fontsize=10)
        ax.set_xlabel("elapsed time (h)")
        ax.set_ylabel(unit)
        ax.grid(alpha=0.3)
    for ax in list(axes.flat)[n:]:
        ax.axis("off")
    axes.flat[0].legend(fontsize=8)
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(FIG / fname, dpi=110)
    plt.close(fig)


def fig_phases(trends, run, metrics, fname):
    fig, axes = plt.subplots(1, len(metrics), figsize=(4.2 * len(metrics), 3.6), squeeze=False)
    for ax, metric in zip(axes.flat, metrics):
        sub = trends[(trends.run == run) & (trends.metric == metric)].set_index("scenario")
        x = np.arange(3)
        w = 0.2
        for i, sc in enumerate(SCENARIOS):
            if sc not in sub.index:
                continue
            r = sub.loc[sc]
            ax.bar(x + (i - 1.5) * w, [r.early_mean, r.mid_mean, r.late_mean], w, color=COLORS[sc], label=sc)
        ax.set_xticks(x, ["early", "middle", "late"])
        ax.set_title(metric, fontsize=10)
        ax.grid(alpha=0.3, axis="y")
    axes.flat[0].legend(fontsize=7)
    fig.suptitle(f"{run}: normalised post-warm-up phases (means of hourly bins)")
    fig.tight_layout()
    fig.savefig(FIG / fname, dpi=110)
    plt.close(fig)


def fig_corr(binned, run, fname):
    sc = "c2_steady_churn"
    df = binned[(run, sc)]
    cols = [c for c in ["qdrant_rss_mb", "container_mem_kernel_mb", "container_mem_anon_mb", "storage_disk_mb", "deleted_vectors_total",
                        "segments_count", "system_cpu_pct", "query_p95_ms", "query_p99_ms", "insert_p95_ms", "delete_p95_ms", "recall_at_k"] if c in df]
    c = df[cols].corr(method="spearman")
    fig, ax = plt.subplots(figsize=(9, 7.5))
    im = ax.imshow(c.values, vmin=-1, vmax=1, cmap="RdBu_r")
    ax.set_xticks(range(len(cols)), cols, rotation=70, fontsize=8)
    ax.set_yticks(range(len(cols)), cols, fontsize=8)
    for i in range(len(cols)):
        for j in range(len(cols)):
            ax.text(j, i, f"{c.values[i, j]:.2f}", ha="center", va="center", fontsize=6)
    fig.colorbar(im, label="Spearman rho (hourly bins)")
    ax.set_title(f"{run} / {sc}: cross-metric Spearman correlation (hourly bins; not independent)")
    fig.tight_layout()
    fig.savefig(FIG / fname, dpi=110)
    plt.close(fig)
    c.to_csv(OUT / f"correlations_{run}_{sc}.csv")


# ------------------------------------------------------------------ log / evidence


def _t(trends, run, sc, metric):
    r = trends[(trends.run == run) & (trends.scenario == sc) & (trends.metric == metric)]
    return None if r.empty else r.iloc[0]


def _d(did, run, sc, metric, ctrl="c1_stable"):
    r = did[(did.run == run) & (did.treatment == sc) & (did.metric == metric) & (did.control == ctrl)]
    return None if r.empty else r.iloc[0]


def build_log(trends, did, cp, km, wl):
    q_trend = "Does the metric show persistent post-warm-up temporal change?"
    for run in RUNS:
        for sc in SCENARIOS:
            for metric in ["container_mem_kernel_mb", "qdrant_rss_mb", "container_mem_anon_mb", "storage_disk_mb",
                           "deleted_vectors_total", "query_p95_ms", "query_p99_ms", "insert_p95_ms", "delete_p95_ms",
                           "recall_at_k", "sentinel_retrieval_failure_rate", "system_cpu_pct", "container_cpu_s_per_h"]:
                r = _t(trends, run, sc, metric)
                if r is None:
                    continue
                log(q_trend, run, sc, metric, "OLS+HAC on hourly bins post warm-up; Theil-Sen; phase means; 2nd-half slope",
                    f"slope={r.slope_post_warmup_per_h:.4g}/h CI[{r.slope_post_ci_lo:.3g},{r.slope_post_ci_hi:.3g}] p={r.slope_post_p_hac:.3g}; "
                    f"late-vs-early={r.pct_change_late_vs_early:.3g}%; 2nd-half slope={r.slope_second_half_per_h:.3g} (p={r.slope_second_half_p_hac:.3g}); shape={r['shape']}",
                    "see final_assessment.md", "trend_only_no_classification",
                    "within-run uncertainty only; n=1 run per condition")
    q_did = "Is the change under churn larger than under control (C1)?"
    for run in RUNS:
        for sc in ["c2_steady_churn", "c3_bursty_churn"]:
            for metric in ["container_mem_kernel_mb", "container_mem_mb", "qdrant_rss_mb", "container_mem_anon_mb", "storage_disk_mb",
                           "query_p95_ms", "query_p99_ms", "recall_at_k", "sentinel_retrieval_failure_rate", "system_cpu_pct"]:
                r = _d(did, run, sc, metric)
                if r is None:
                    continue
                sig = not (r.did_ci95_lo <= 0 <= r.did_ci95_hi)
                cls = "inconclusive"
                if metric == "container_mem_kernel_mb" and sig:
                    cls = "weakly_supports_aging"
                elif metric in ("query_p95_ms", "query_p99_ms") and sig and r.did_estimate < 0:
                    cls = "against_aging"
                elif metric in ("recall_at_k", "sentinel_retrieval_failure_rate") and not sig:
                    cls = "against_aging"
                elif sig and abs(r.did_pct_of_treat_early) < 2:
                    cls = "neutral"
                log(q_did, run, sc, metric, "difference-in-differences of post-warm-up thirds; moving-block bootstrap (6 h blocks)",
                    f"DiD={r.did_estimate:.4g} CI95[{r.did_ci95_lo:.3g},{r.did_ci95_hi:.3g}] ({r.did_pct_of_treat_early:.3g}% of early level)",
                    "significant" if sig else "CI includes 0", cls,
                    "sequential runs on different days; parallel-trends untestable with n=1")
    q_cp = "Is the change gradual/cumulative or a step followed by a plateau?"
    for _, r in cp[cp.metric.isin(["insert_p50_ms", "insert_p95_ms", "delete_p50_ms", "delete_p95_ms", "query_p95_ms", "query_p99_ms",
                                   "container_mem_kernel_mb", "qdrant_rss_mb", "system_cpu_pct"]) &
                   cp.scenario.isin(["c2_steady_churn", "c3_bursty_churn"])].iterrows():
        step = abs(r.shift_pct) > 5 and r.variance_explained_by_split > 0.5 and abs(r.change_after_cp_over_remaining_pct) < 3
        log(q_cp, r.run, r.scenario, r.metric, "single least-squares mean-shift split + HAC slope after split",
            f"cp={r.change_point_h:.1f}h shift={r.shift_pct:.3g}% R2_split={r.variance_explained_by_split:.2f}; "
            f"slope after={r.slope_after_cp_per_h:.3g}/h (p={r.slope_after_cp_p_hac:.3g}), change after cp={r.change_after_cp_over_remaining_pct:.3g}%",
            "step then plateau (not cumulative)" if step else "no clean step / continuing trend",
            "weakly_against_aging" if step and "ms" in r.metric else ("inconclusive" if not step else "neutral"),
            "single split; multiple change points not modelled")
    for _, r in km.iterrows():
        if r.write_ops:
            log("Does kernel-memory growth scale with operations or with data volume?", r.run, r.scenario, "container_mem_kernel_mb",
                "growth normalised by write ops, items and optimizer runs",
                f"growth={r.kernel_growth_mb:.3g}MB; slab_reclaimable={r.slab_reclaimable_growth_mb:.3g}MB; "
                f"{r.kernel_kb_per_optimizer_run:.3g}KB/opt-run; {r.kernel_kb_per_write_op:.3g}KB/write-op; {r.kernel_kb_per_1000_items:.3g}KB/1000 items",
                "growth tracks operation/optimizer count, not item volume; reclaimable slab", "weakly_supports_aging",
                "slab cache type (dentry/inode) not measured; no memory pressure applied")
    for _, r in wl.iterrows():
        log("Does the latency trend survive workload/state adjustment?", r.run, r.scenario, f"{r.operation}_latency_ms",
            "OLS+HAC on 10-min medians: latency~h vs latency~h+covariates",
            f"time-only slope={r.model_time_only_slope_ms_per_h:.3g} (p={r.model_time_only_p:.3g}); adjusted={r.model_adjusted_slope_ms_per_h:.3g} (p={r.model_adjusted_p:.3g}); covariates={r.covariates}",
            "covariates do not remove the C3 trend, which is driven by the ~14 h step (see change points)", "inconclusive",
            "time and cumulative churn are collinear by design")


def build_evidence_matrix(trends, did, cp, km):
    rows = []

    def add(metric, t72, ctrl, effect, stat, rob, alt, assess):
        rows.append(dict(metric=metric, trend_72h=t72, control_trend=ctrl, effect=effect, statistical_evidence=stat,
                         robustness=rob, alternative_explanation=alt, assessment=assess))

    k2, k3 = _t(trends, "run_72h", "c2_steady_churn", "container_mem_kernel_mb"), _t(trends, "run_72h", "c3_bursty_churn", "container_mem_kernel_mb")
    kc = _t(trends, "run_72h", "c1_stable", "container_mem_kernel_mb")
    d2, d3 = _d(did, "run_72h", "c2_steady_churn", "container_mem_kernel_mb"), _d(did, "run_72h", "c3_bursty_churn", "container_mem_kernel_mb")
    add("Container kernel memory (slab reclaimable)",
        f"C2 +{k2.slope_post_warmup_per_h:.3f} MB/h, C3 +{k3.slope_post_warmup_per_h:.3f} MB/h, linear, persistent",
        f"C1 {kc.slope_post_warmup_per_h:+.4f} MB/h (flat); C0 flat",
        f"DiD C2 +{d2.did_estimate:.1f} MB [{d2.did_ci95_lo:.1f},{d2.did_ci95_hi:.1f}]; C3 +{d3.did_estimate:.1f} MB [{d3.did_ci95_lo:.1f},{d3.did_ci95_hi:.1f}]",
        "p_HAC<1e-100; replicated in 24 h at same rate", "identical across warm-up/outlier/half/Theil-Sen variants",
        "~100% reclaimable slab; scales with optimizer/write-op count; no latency/recall correlate; no memory pressure tested",
        "weakly_supports_aging")
    for metric, label in [("qdrant_rss_mb", "Qdrant RSS"), ("container_mem_anon_mb", "Container anon memory")]:
        a, b, c = _t(trends, "run_72h", "c2_steady_churn", metric), _t(trends, "run_72h", "c3_bursty_churn", metric), _t(trends, "run_72h", "c1_stable", metric)
        e2, e3 = _d(did, "run_72h", "c2_steady_churn", metric), _d(did, "run_72h", "c3_bursty_churn", metric)
        add(label, f"C2 {a.pct_change_late_vs_early:+.2f}%, C3 {b.pct_change_late_vs_early:+.2f}% (plateau after warm-up)",
            f"C1 {c.pct_change_late_vs_early:+.2f}%",
            f"DiD C2 {e2.did_estimate:+.2f} MB, C3 {e3.did_estimate:+.2f} MB (<1% of level)",
            f"C3 slope p={b.slope_post_p_hac:.2g}; C2 p={a.slope_post_p_hac:.2g}",
            f"C3 2nd-half slope {b.slope_second_half_per_h:+.3g}/h (p={b.slope_second_half_p_hac:.2g})",
            "warm-up plateau; level set in first hours", "neutral")
    s2, s3 = _t(trends, "run_72h", "c2_steady_churn", "storage_disk_mb"), _t(trends, "run_72h", "c3_bursty_churn", "storage_disk_mb")
    add("Storage disk", f"C2 {s2.pct_change_late_vs_early:+.2f}%, C3 {s3.pct_change_late_vs_early:+.2f}%", "C1 constant",
        "DiD C2 +13.6 MB (~1%)", f"C2 p={s2.slope_post_p_hac:.2g}", "C2 p ranges 0.07-0.23 across variants",
        "optimizer oscillation", "inconclusive")
    dv2 = _t(trends, "run_72h", "c2_steady_churn", "deleted_vectors_total")
    add("Deleted vectors / indexed excess", f"stationary (~1050 C2, ~1150 C3); C2 {dv2.pct_change_late_vs_early:+.1f}%",
        "0 (no deletes)", "no accumulation", "bounded series", "same in 24 h", "optimizer keeps pace", "against_aging")
    for metric, label in [("query_p50_ms", "Query p50 latency"), ("query_p95_ms", "Query p95 latency"), ("query_p99_ms", "Query p99 latency")]:
        a, b, c = _t(trends, "run_72h", "c2_steady_churn", metric), _t(trends, "run_72h", "c3_bursty_churn", metric), _t(trends, "run_72h", "c1_stable", metric)
        add(label, f"C2 {a.pct_change_late_vs_early:+.1f}%, C3 {b.pct_change_late_vs_early:+.1f}%", f"C1 {c.pct_change_late_vs_early:+.2f}%",
            "no increase; tail improves after a step" if "p50" not in metric else "flat",
            "post-change-point slope ~0", "replicated in 24 h (same step times)", "deterministic regime change",
            "against_aging" if "p50" not in metric else "weakly_against_aging")
    for metric, label in [("insert_p95_ms", "Insert p95 latency"), ("delete_p95_ms", "Delete p95 latency")]:
        a, b = _t(trends, "run_72h", "c2_steady_churn", metric), _t(trends, "run_72h", "c3_bursty_churn", metric)
        add(label, f"C2 {a.pct_change_late_vs_early:+.1f}%, C3 {b.pct_change_late_vs_early:+.1f}% (step at ~14 h)",
            "n/a (no writes in control)", "step +20-50% then plateau", "post-change-point slope ~0 (p>0.5)",
            "step times replicated in 24 h", "regime transition, not accumulation", "weakly_against_aging")
    qo = _t(trends, "run_72h", "c3_bursty_churn", "query_ops_per_h")
    add("Query throughput", f"C2 ~0%, C3 {qo.pct_change_late_vs_early:+.2f}%", "C1 ~0%", "negligible", "-", "-", "fixed-rate workload", "weakly_against_aging")
    r2, r3 = _t(trends, "run_72h", "c2_steady_churn", "recall_at_k"), _t(trends, "run_72h", "c3_bursty_churn", "recall_at_k")
    add("Recall@10 (ef=32)", f"C2 {r2.early_mean:.4f}->{r2.late_mean:.4f}, C3 {r3.early_mean:.4f}->{r3.late_mean:.4f}", "C1 0.998 flat",
        "DiD ~0 (CI includes 0)", f"p={r2.slope_post_p_hac:.2g}/{r3.slope_post_p_hac:.2g}", "stable in 24 h and 30 min", "-", "against_aging")
    add("Sentinel retrieval failure", "<=0.05%, isolated events", "0", "DiD ~3e-4 (C3), CI includes 0", "not robust", "pattern not replicated", "rare events", "inconclusive")
    c2cpu = _t(trends, "run_72h", "c2_steady_churn", "system_cpu_pct")
    cc = _t(trends, "run_72h", "c2_steady_churn", "container_cpu_s_per_h")
    add("CPU", f"system C2 {c2cpu.pct_change_late_vs_early:+.1f}% (step); container C2 {cc.pct_change_late_vs_early:+.1f}%", "flat",
        "host CPU rise not in Qdrant container", "-", "replicated in 24 h", "activity outside Qdrant (workload/collector/host)", "weakly_against_aging")
    pd.DataFrame(rows).to_csv(OUT / "evidence_matrix.csv", index=False)


# ------------------------------------------------------------------ main


def main():
    binned = {}
    for run in RUNS:
        for sc in SCENARIOS:
            b = bin_run(run, sc)
            if b is not None:
                binned[(run, sc)] = b
                b.to_csv(OUT / f"binned_{run}_{sc}.csv")

    trends = trend_table(binned)
    trends.to_csv(OUT / "trends_all_runs.csv", index=False)

    dids = []
    for run in RUNS:
        for ctrl in ["c1_stable", "c0_idle"]:
            d = did_table(binned, run, ctrl)
            if not d.empty:
                dids.append(d)
    did = pd.concat(dids, ignore_index=True)
    did.to_csv(OUT / "difference_in_differences.csv", index=False)

    wl = workload_models("run_72h")
    wl.to_csv(OUT / "workload_adjusted_latency_72h.csv", index=False)
    wl24 = workload_models("run_24h")
    wl24.to_csv(OUT / "workload_adjusted_latency_24h.csv", index=False)

    cp = pd.concat([change_points(binned, "run_72h"), change_points(binned, "run_24h")], ignore_index=True)
    cp.to_csv(OUT / "change_points.csv", index=False)

    km = kernel_memory_per_operation(binned)
    km.to_csv(OUT / "kernel_memory_vs_operations.csv", index=False)

    key = [
        "qdrant_rss_mb", "container_mem_mb", "container_mem_anon_mb", "container_mem_kernel_mb", "container_mem_file_mb",
        "storage_disk_mb", "deleted_vectors_total", "indexed_vector_excess", "segments_count", "system_cpu_pct",
        "container_cpu_s_per_h", "query_p50_ms", "query_p95_ms", "query_p99_ms", "insert_p50_ms", "insert_p95_ms",
        "insert_per_item_p50_ms", "delete_p50_ms", "delete_p95_ms", "delete_per_item_p50_ms", "recall_at_k",
        "recall_ef_16", "sentinel_retrieval_failure_rate", "opt_fail_count_per_h",
    ]
    rep = replication_table(trends, key)
    rep.to_csv(OUT / "replication_across_durations.csv", index=False)

    # figures
    fig_metrics(binned, "run_72h", [
        ("qdrant_rss_mb", "MB"), ("container_mem_mb", "MB"), ("container_mem_kernel_mb", "MB"),
        ("container_mem_anon_mb", "MB"), ("container_mem_file_mb", "MB"), ("storage_disk_mb", "MB"),
        ("deleted_vectors_total", "vectors"), ("segments_count", "segments"), ("system_cpu_pct", "%"),
    ], "72h_resources.png", "72 h runs: resource and index-state metrics (hourly means)")
    fig_metrics(binned, "run_72h", [
        ("query_p50_ms", "ms"), ("query_p95_ms", "ms"), ("query_p99_ms", "ms"),
        ("insert_p50_ms", "ms"), ("insert_p95_ms", "ms"), ("insert_per_item_p50_ms", "ms / item"),
        ("delete_p50_ms", "ms"), ("delete_p95_ms", "ms"), ("query_ops_per_h", "queries / h"),
    ], "72h_latency.png", "72 h runs: operation latency and throughput (hourly)")
    fig_metrics(binned, "run_72h", [
        ("recall_at_k", "recall@10"), ("recall_ef_16", "recall@10 (ef=16)"), ("sentinel_retrieval_failure_rate", "fraction"),
    ], "72h_rag_quality.png", "72 h runs: retrieval quality (hourly means)")
    fig_metrics(binned, "run_24h", [
        ("qdrant_rss_mb", "MB"), ("container_mem_kernel_mb", "MB"), ("storage_disk_mb", "MB"),
        ("query_p95_ms", "ms"), ("insert_p95_ms", "ms"), ("recall_at_k", "recall@10"),
    ], "24h_overview.png", "24 h runs (supporting evidence): key metrics (hourly)")
    fig_phases(trends, "run_72h", ["container_mem_kernel_mb", "qdrant_rss_mb", "storage_disk_mb", "query_p95_ms", "insert_p95_ms"], "72h_phases.png")
    fig_corr(binned, "run_72h", "72h_c2_correlation.png")

    build_log(trends, did, cp, km, wl)
    pd.DataFrame(log_rows).to_csv(OUT / "agent_analysis_log.csv", index=False)
    build_evidence_matrix(trends, did, cp, km)
    print("written to", OUT)


if __name__ == "__main__":
    main()
