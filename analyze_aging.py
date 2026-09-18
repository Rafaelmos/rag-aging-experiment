"""
analyze_aging.py
================
Gera gráficos e análises estatísticas para o experimento RAG-Aging.

Uso:
    python analyze_aging.py

Por padrão, procura os dados em:
    ../data/

Estrutura esperada:
    data/
      control 6h/metrics_timeseries.csv
      control 6h/query_latency.csv
      natural 6h/...
      artificial 6h/...
      control 30min/...
      natural 30min/...
      artificial 30min/...
      falha 6h (pc desligou)/...

Saídas:
    analysis_and_graphics/
      figures/
      tables/
      report/
      analysis_results.csv
      README_analysis.txt

Observação:
- Mann-Kendall e Sen's slope são aplicados às séries temporais disponíveis.
- Para latência, a série de operações é agregada em janelas de tempo antes dos testes,
  evitando testar milhões de observações individuais como se fossem independentes.
- O script NÃO declara automaticamente "aging". Ele produz evidências estatísticas.
  A interpretação deve considerar controle vs churn, magnitude, persistência e
  indicadores secundários.
"""

from pathlib import Path
import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

try:
    from scipy.stats import kendalltau, linregress
except ImportError:
    kendalltau = None
    linregress = None

try:
    import pymannkendall as mk
except ImportError:
    mk = None


# ============================================================
# CONFIGURAÇÃO
# ============================================================

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "analysis_and_graphics"
FIG_DIR = OUT_DIR / "figures"
TAB_DIR = OUT_DIR / "tables"
REPORT_DIR = OUT_DIR / "report"

for d in [OUT_DIR, FIG_DIR, TAB_DIR, REPORT_DIR]:
    d.mkdir(parents=True, exist_ok=True)

RUNS = {
    "control 30min": DATA_DIR / "control 30min",
    "control 6h": DATA_DIR / "control 6h",
    "natural 30min": DATA_DIR / "natural 30min",
    "natural 6h": DATA_DIR / "natural 6h",
    "artificial 30min": DATA_DIR / "artificial 30min",
    "artificial 6h": DATA_DIR / "artificial 6h",
    #"falha 6h (pc desligou)": DATA_DIR / "falha 6h (pc desligou)",
}

PRIMARY_METRICS = [
    "indexed_points_gap",
    "points_count",
    "indexed_vectors_count",
    "segments_count",
    "storage_disk_mb",
    "qdrant_rss_mb",
    "recall_at_k",
    "sentinel_retrieval_failure_rate",
    "system_cpu_pct",
    "system_mem_used_pct",
]

# Métricas em que "maior" tende a significar pior.
HIGHER_WORSE = {
    "indexed_points_gap": True,
    "segments_count": True,
    "storage_disk_mb": True,
    "qdrant_rss_mb": True,
    "system_cpu_pct": True,
    "system_mem_used_pct": True,
    "query_p50_ms": True,
    "query_p95_ms": True,
    "query_p99_ms": True,
    "delete_p50_ms": True,
    "delete_p95_ms": True,
    "delete_p99_ms": True,
    "insert_p50_ms": True,
    "insert_p95_ms": True,
    "insert_p99_ms": True,
    "sentinel_retrieval_failure_rate": True,
}

# Para recall, maior é melhor.
HIGHER_WORSE["recall_at_k"] = False


# ============================================================
# FUNÇÕES AUXILIARES
# ============================================================

def safe_name(s):
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in s)


def load_metrics(run_name, run_dir):
    path = run_dir / "metrics_timeseries.csv"
    if not path.exists():
        return None

    df = pd.read_csv(path)

    if "timestamp" not in df.columns:
        return None

    df = df.copy()

    if np.issubdtype(df["timestamp"].dtype, np.number):
        df["elapsed_h"] = (df["timestamp"] - df["timestamp"].iloc[0]) / 3600.0
    else:
        t = pd.to_datetime(df["timestamp"], errors="coerce")
        df["elapsed_h"] = (t - t.iloc[0]).dt.total_seconds() / 3600.0

    if {"indexed_vectors_count", "points_count"}.issubset(df.columns):
        df["indexed_points_gap"] = (
            df["indexed_vectors_count"] - df["points_count"]
        )

    df["run"] = run_name
    return df


def load_latency(run_name, run_dir):
    path = run_dir / "query_latency.csv"
    if not path.exists():
        return None

    df = pd.read_csv(path)
    required = {"timestamp", "operation", "latency_ms"}
    if not required.issubset(df.columns):
        return None

    df = df.copy()

    if np.issubdtype(df["timestamp"].dtype, np.number):
        df["elapsed_h"] = (df["timestamp"] - df["timestamp"].iloc[0]) / 3600.0
    else:
        t = pd.to_datetime(df["timestamp"], errors="coerce")
        df["elapsed_h"] = (t - t.iloc[0]).dt.total_seconds() / 3600.0

    df["run"] = run_name
    return df


def aggregate_latency(df, bin_minutes=15):
    """Agrega latência por janela temporal e operação."""
    x = df.copy()
    x = x[x["latency_ms"].notna()].copy()
    x["bin_h"] = np.floor(x["elapsed_h"] * 60 / bin_minutes) * bin_minutes / 60.0

    rows = []
    for (run, operation, bin_h), g in x.groupby(
        ["run", "operation", "bin_h"], observed=True
    ):
        rows.append({
            "run": run,
            "operation": operation,
            "elapsed_h": bin_h,
            "p50_ms": g["latency_ms"].quantile(.50),
            "p95_ms": g["latency_ms"].quantile(.95),
            "p99_ms": g["latency_ms"].quantile(.99),
            "max_ms": g["latency_ms"].max(),
            "mean_ms": g["latency_ms"].mean(),
            "n": len(g),
            "gt_500ms": int((g["latency_ms"] > 500).sum()),
            "gt_1s": int((g["latency_ms"] > 1000).sum()),
        })
    return pd.DataFrame(rows)


def sen_slope(x, y):
    """Estimador de inclinação de Sen, em unidades de y por unidade de x."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]

    if len(x) < 3:
        return np.nan

    slopes = []
    for i in range(len(x) - 1):
        dx = x[i + 1:] - x[i]
        dy = y[i + 1:] - y[i]
        valid = dx != 0
        slopes.extend((dy[valid] / dx[valid]).tolist())

    return float(np.median(slopes)) if slopes else np.nan


def mann_kendall(x, y):
    """
    Retorna Tau de Kendall, p-valor e inclinação de Sen.
    Se pymannkendall estiver disponível, usa ela para o teste.
    Caso contrário, usa Kendall tau bilateral via scipy.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]

    if len(y) < 3:
        return {"n": len(y), "tau": np.nan, "p": np.nan,
                "sen_slope": np.nan, "method": "insufficient"}

    slope = sen_slope(x, y)

    if mk is not None:
        try:
            r = mk.original_test(y)
            tau = getattr(r, "Tau", np.nan)
            p = getattr(r, "p", np.nan)
            return {
                "n": len(y), "tau": tau, "p": p,
                "sen_slope": slope,
                "method": "pymannkendall.original_test"
            }
        except Exception:
            pass

    if kendalltau is not None:
        tau, p = kendalltau(x, y)
        return {
            "n": len(y), "tau": tau, "p": p,
            "sen_slope": slope,
            "method": "scipy.kendalltau"
        }

    return {
        "n": len(y), "tau": np.nan, "p": np.nan,
        "sen_slope": slope,
        "method": "sen_only"
    }


def trend_label(result, higher_worse):
    if not np.isfinite(result["p"]) or not np.isfinite(result["sen_slope"]):
        return "insufficient"

    sig = result["p"] < 0.05
    slope = result["sen_slope"]

    if not sig:
        return "no_significant_trend"

    if higher_worse:
        return "degradation_direction" if slope > 0 else "improvement_direction"
    else:
        return "degradation_direction" if slope < 0 else "improvement_direction"


def plot_series(all_metrics, metric, title, ylabel, filename):
    fig, ax = plt.subplots(figsize=(11, 6))

    plotted = False
    for run, df in all_metrics.items():
        if metric not in df.columns:
            continue
        d = df[["elapsed_h", metric]].dropna()
        if len(d) == 0:
            continue
        ax.plot(d["elapsed_h"], d[metric], label=run)
        plotted = True

    if not plotted:
        plt.close(fig)
        return

    ax.set_title(title)
    ax.set_xlabel("Tempo de execução (h)")
    ax.set_ylabel(ylabel)
    ax.grid(True, alpha=.25)
    ax.legend()
    plt.tight_layout()
    fig.savefig(FIG_DIR / filename, dpi=180)
    plt.close(fig)


# ============================================================
# CARREGAMENTO
# ============================================================

metrics = {}
latencies = {}

for run, path in RUNS.items():
    m = load_metrics(run, path)
    q = load_latency(run, path)

    if m is not None:
        metrics[run] = m
    if q is not None:
        latencies[run] = q

print(f"Runs com metrics_timeseries.csv: {list(metrics)}")
print(f"Runs com query_latency.csv: {list(latencies)}")


# ============================================================
# 1. GRÁFICOS DE TODAS AS MÉTRICAS
# ============================================================

available_metrics = sorted({
    c for df in metrics.values() for c in df.columns
    if c not in {"timestamp", "poll_idx", "run", "optimizer_status", "status"}
})

for metric in available_metrics:
    plot_series(
        metrics,
        metric,
        f"{metric} ao longo do tempo",
        metric,
        f"timeseries_{safe_name(metric)}.png"
    )


# ============================================================
# 2. LATÊNCIA: P50/P95/P99 POR JANELA
# ============================================================

lat_agg = {}
for run, q in latencies.items():
    lat_agg[run] = aggregate_latency(q, bin_minutes=15)

if lat_agg:
    lat_all = pd.concat(lat_agg.values(), ignore_index=True)
    lat_all.to_csv(TAB_DIR / "latency_15min_aggregated.csv", index=False)

    for operation in ["delete", "insert", "query"]:
        d = lat_all[lat_all["operation"] == operation]
        if d.empty:
            continue

        for percentile in ["p50_ms", "p95_ms", "p99_ms", "max_ms"]:
            fig, ax = plt.subplots(figsize=(11, 6))
            for run, g in d.groupby("run"):
                ax.plot(g["elapsed_h"], g[percentile], label=run)

            ax.set_title(
                f"{operation}: {percentile.replace('_ms','').upper()} por janela de 15 min"
            )
            ax.set_xlabel("Tempo de execução (h)")
            ax.set_ylabel("Latência (ms)")
            ax.set_yscale("log")
            ax.grid(True, alpha=.25)
            ax.legend()
            plt.tight_layout()
            fig.savefig(
                FIG_DIR / f"latency_{operation}_{percentile}.png",
                dpi=180
            )
            plt.close(fig)


# ============================================================
# 3. EVENTOS EXTREMOS
# ============================================================

if latencies:
    rows = []

    for run, q in latencies.items():
        updates = q[q["operation"].isin(["delete", "insert"])].copy()

        for threshold in [500, 1000]:
            rows.append({
                "run": run,
                "threshold_ms": threshold,
                "count": int((updates["latency_ms"] > threshold).sum()),
            })

    extreme = pd.DataFrame(rows)
    extreme.to_csv(TAB_DIR / "extreme_latency_counts.csv", index=False)

    # Gráfico de contagem por cenário
    fig, ax = plt.subplots(figsize=(10, 6))
    pivot = extreme.pivot(index="run", columns="threshold_ms", values="count").fillna(0)
    pivot.plot(kind="bar", ax=ax)
    ax.set_title("Eventos extremos de delete/insert")
    ax.set_xlabel("Run")
    ax.set_ylabel("Número de operações")
    ax.grid(True, axis="y", alpha=.25)
    plt.xticks(rotation=30, ha="right")
    plt.tight_layout()
    fig.savefig(FIG_DIR / "extreme_latency_counts.png", dpi=180)
    plt.close(fig)


# ============================================================
# 4. MANN-KENDALL + SEN PARA TODAS AS MÉTRICAS
# ============================================================

results = []

for run, df in metrics.items():
    for metric in available_metrics:
        if metric not in df.columns:
            continue

        d = df[["elapsed_h", metric]].dropna()
        if len(d) < 3:
            continue

        r = mann_kendall(d["elapsed_h"], d[metric])

        results.append({
            "run": run,
            "metric": metric,
            **r,
            "trend_interpretation": trend_label(
                r,
                HIGHER_WORSE.get(metric, True)
            )
        })

# Latências: teste nas séries temporais agregadas em 15 min
if lat_agg:
    for run, df in lat_agg.items():
        for operation in ["delete", "insert", "query"]:
            d = df[df["operation"] == operation]

            for metric in ["p50_ms", "p95_ms", "p99_ms", "max_ms"]:
                x = d[["elapsed_h", metric]].dropna()
                if len(x) < 3:
                    continue

                r = mann_kendall(x["elapsed_h"], x[metric])

                results.append({
                    "run": run,
                    "metric": f"{operation}_{metric}",
                    **r,
                    "trend_interpretation": trend_label(r, True)
                })

results_df = pd.DataFrame(results)

if not results_df.empty:
    results_df.to_csv(OUT_DIR / "analysis_results.csv", index=False)
    results_df.to_csv(TAB_DIR / "mann_kendall_sen_all_metrics.csv", index=False)


# ============================================================
# 5. COMPARAÇÃO CONTROL VS CHURN
# ============================================================

# Para cada métrica, compara inclinação de Sen entre os runs.
comparison_rows = []

for metric in sorted(results_df["metric"].unique()) if not results_df.empty else []:
    sub = results_df[results_df["metric"] == metric]

    def get_slope(run):
        s = sub.loc[sub["run"] == run, "sen_slope"]
        return s.iloc[0] if len(s) else np.nan

    control_slope = get_slope("control 6h")
    natural_slope = get_slope("natural 6h")
    artificial_slope = get_slope("artificial 6h")

    comparison_rows.append({
        "metric": metric,
        "control_6h_sen_slope": control_slope,
        "natural_6h_sen_slope": natural_slope,
        "artificial_6h_sen_slope": artificial_slope,
        "natural_minus_control": natural_slope - control_slope
            if np.isfinite(natural_slope) and np.isfinite(control_slope) else np.nan,
        "artificial_minus_control": artificial_slope - control_slope
            if np.isfinite(artificial_slope) and np.isfinite(control_slope) else np.nan,
    })

comparison = pd.DataFrame(comparison_rows)
comparison.to_csv(TAB_DIR / "sen_slope_control_vs_churn.csv", index=False)


# ============================================================
# 6. RESUMO DOS PRINCIPAIS INDICADORES
# ============================================================

summary_rows = []

for run in metrics:
    df = metrics[run]

    for metric in [
        "indexed_points_gap",
        "storage_disk_mb",
        "qdrant_rss_mb",
        "segments_count",
        "recall_at_k",
        "sentinel_retrieval_failure_rate",
    ]:
        if metric not in df.columns:
            continue

        d = df[["elapsed_h", metric]].dropna()
        if d.empty:
            continue

        summary_rows.append({
            "run": run,
            "metric": metric,
            "n": len(d),
            "start": d[metric].iloc[0],
            "end": d[metric].iloc[-1],
            "min": d[metric].min(),
            "max": d[metric].max(),
            "mean": d[metric].mean(),
            "sen_slope_per_hour": sen_slope(
                d["elapsed_h"], d[metric]
            ),
        })

summary = pd.DataFrame(summary_rows)
summary.to_csv(TAB_DIR / "summary_primary_metrics.csv", index=False)


# ============================================================
# 7. RELATÓRIO TXT
# ============================================================

report_path = REPORT_DIR / "analysis_report.txt"

with open(report_path, "w", encoding="utf-8") as f:
    f.write("RAG-AGING-EXPERIMENT — RELATÓRIO AUTOMÁTICO\n")
    f.write("=" * 70 + "\n\n")

    f.write("Este relatório é descritivo/estatístico. Não classifica automaticamente\n")
    f.write("uma execução como software aging.\n\n")

    f.write("RUNS ENCONTRADAS\n")
    f.write("-" * 70 + "\n")
    for r in metrics:
        f.write(f"- {r}\n")

    f.write("\nMANN-KENDALL + SEN\n")
    f.write("-" * 70 + "\n")

    if results_df.empty:
        f.write("Nenhum resultado disponível.\n")
    else:
        # Só mostra métricas principais e latências dos 6h para facilitar leitura.
        preferred = results_df[
            results_df["run"].isin(
                ["control 6h", "natural 6h", "artificial 6h"]
            )
        ].copy()

        preferred = preferred.sort_values(["metric", "run"])

        for metric, g in preferred.groupby("metric"):
            f.write(f"\n{metric}\n")
            for _, row in g.iterrows():
                p = row["p"]
                ptxt = f"{p:.6g}" if np.isfinite(p) else "NA"
                slope = row["sen_slope"]
                stxt = f"{slope:.6g}" if np.isfinite(slope) else "NA"
                f.write(
                    f"  {row['run']}: "
                    f"n={int(row['n'])}, "
                    f"tau={row['tau']:.4f} "
                    f"p={ptxt}, "
                    f"Sen={stxt}, "
                    f"{row['trend_interpretation']}\n"
                )

    f.write("\n\nINTERPRETAÇÃO RECOMENDADA\n")
    f.write("-" * 70 + "\n")
    f.write(
        "Use o Control como baseline. Um aumento de uma métrica no cenário de "
        "churn não deve ser interpretado isoladamente como aging. Procure "
        "tendência persistente, diferença em relação ao Control e convergência "
        "entre indicadores internos e externos. Para latência, os testes são "
        "realizados em janelas temporais de 15 minutos para reduzir o problema "
        "de tratar operações individuais como observações independentes.\n"
    )

print("\nAnálise concluída.")
print(f"Saídas: {OUT_DIR}")
print(f"Resultado estatístico: {OUT_DIR / 'analysis_results.csv'}")
print(f"Relatório: {report_path}")
