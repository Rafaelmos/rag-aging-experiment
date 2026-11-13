"""
Relatório do experimento extra de rejuvenescimento periódico
(run_rejuv.sh no Weaviate, run_rejuv_qdrant.sh no Qdrant, run_rejuv_hnswlib.sh no hnswlib).

A execução é dividida em ciclos (coluna `phase` = ciclo_01, ciclo_02, ...).
Entre um ciclo e o seguinte, o servidor é reiniciado e, no modo `rebuild`, a
coleção é apagada e recarregada com os mesmos pontos. Este script lê
data/xiao_gist/<run-name>/<condition>/iterations.csv e gera, na pasta da
execução:

    fig_rejuv.png        séries brutas (uma medição por iteração), com as
                         trocas de ciclo marcadas; se --continuous for dado,
                         a execução contínua (sem rejuvenescimento) aparece
                         por baixo, em cinza, para comparação
    RELATORIO_REJUV.md   tabela por ciclo e quanto cada rejuvenescimento
                         devolveu
    resumo_rejuv.csv     a mesma tabela em CSV

Funciona com os dois motores: as colunas são escolhidas pelo que existir no CSV.

Uso:
    python -m xiao_gist.rejuv_report --run-name rejuv_pdfs_s42
    python -m xiao_gist.rejuv_report --run-name rejuv_pdfs_s42 \\
        --continuous data/xiao_gist/w24_pdfs_s42/w_default/iterations.csv
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import config

EDGE = 20  # iterações usadas para o valor "no início" e "no fim" de cada ciclo

# (rótulo, colunas candidatas em ordem de preferência: Weaviate, Qdrant)
METRICS = [
    ("Memória residente (MB)", ["server_rss_mb", "qdrant_rss_mb", "client_rss_mb"]),  # hnswlib: o próprio processo
    ("Alocador: memória em uso (MB)", ["go_heap_inuse_mb", "jemalloc_active_mb"]),
    ("Tamanho do índice (posições / vetores nos segmentos / elementos)",
     ["w_vector_index_size", "seg_vectors", "hnsw_element_count"]),
    ("Disco (MB)", ["storage_disk_mb", "index_file_mb"]),
    ("Deletados pendentes (tombstones / vetores deletados / posições marcadas)",
     ["w_tombstones", "seg_deleted_vectors", "struct_n_deleted_slots"]),
    ("Tempo médio de consulta (ms)", ["query_time_avg_ms"]),
    ("recall@10", ["recall_at_10"]),
    ("Pontos inalcançáveis agora", ["unreach_q0"]),
]
SUMMARY = METRICS[:4]

CYCLE_COLORS = ["#D55E00", "#0072B2"]  # alterna entre ciclos (Okabe-Ito)
CONT_COLOR = "#9a9a9a"


def pick(d: pd.DataFrame, cands: list[str]) -> str | None:
    for c in cands:
        if c in d.columns and d[c].notna().any():
            return c
    return None


def load(path: str) -> pd.DataFrame:
    d = pd.read_csv(path, low_memory=False, encoding_errors="replace")
    d["horas"] = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600.0
    first = next((p for p in d.phase if p != "baseline"), "ciclo_01")
    d["fase"] = d.phase.replace({"baseline": first})
    return d


def fmt(v) -> str:
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "—"
    return f"{v:,.0f}".replace(",", ".") if abs(v) >= 1000 else f"{v:.4g}"


def cycle_stats(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for fase in pd.unique(d.fase):
        g = d[d.fase == fase]
        row = {"ciclo": fase, "iteracoes": len(g), "h_inicio": g.horas.iloc[0],
               "horas": g.horas.iloc[-1] - g.horas.iloc[0],
               "recall10_min": g.recall_at_10.min() if "recall_at_10" in g else np.nan,
               "unreach_max": g.unreach_q0.max() if "unreach_q0" in g else np.nan}
        for label, cands in SUMMARY:
            col = pick(d, cands)
            if col is None:
                continue
            v = g[["horas", col]].dropna()
            row[f"{col}_ini"] = v[col].head(EDGE).mean()
            row[f"{col}_fim"] = v[col].tail(EDGE).mean()
            row[f"{col}_por_h"] = (np.polyfit(v.horas, v[col], 1)[0]
                                   if len(v) > EDGE and v.horas.iloc[-1] - v.horas.iloc[0] > 0.5 else np.nan)
        rows.append(row)
    return pd.DataFrame(rows).set_index("ciclo")


def figure(d, cont, out, title):
    fig, axes = plt.subplots(4, 2, figsize=(15, 16), sharex=True)
    starts = d.groupby("fase", sort=False).horas.min()
    for ax, (label, cands) in zip(axes.ravel(), METRICS):
        col = pick(d, cands)
        if col is None:
            ax.set_title(f"{label}: sem dados", fontsize=11, loc="left")
            continue
        if cont is not None and col in cont:
            ax.plot(cont.horas, cont[col], color=CONT_COLOR, lw=0.5, rasterized=True)
        for i, fase in enumerate(starts.index):
            g = d[d.fase == fase]
            ax.plot(g.horas, g[col], color=CYCLE_COLORS[i % 2], lw=0.6, rasterized=True)
        for h in starts.values[1:]:
            ax.axvline(h, color="#444", lw=0.7, ls="--")
        ax.set_title(label, fontsize=11, loc="left")
        ax.grid(alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
        ax.ticklabel_format(axis="y", useOffset=False)
    for ax in axes[-1]:
        ax.set_xlabel("horas de execução")
    handles = [plt.Line2D([0], [0], color=CYCLE_COLORS[0], lw=3, label="com rejuvenescimento (ciclos alternam de cor)")]
    if cont is not None:
        handles.append(plt.Line2D([0], [0], color=CONT_COLOR, lw=3, label="contínuo, sem rejuvenescimento"))
    fig.legend(handles=handles, loc="upper center", ncol=len(handles), frameon=False, fontsize=11,
               bbox_to_anchor=(0.5, 0.965))
    fig.suptitle(title, fontsize=14, y=0.987)
    fig.text(0.5, 0.004, "Dados brutos: um ponto por iteração, sem média nem suavização. "
                         "Linhas tracejadas: rejuvenescimento (reinício do servidor; no modo rebuild, também a reconstrução).",
             ha="center", fontsize=9, color="#555")
    fig.tight_layout(rect=(0, 0.012, 1, 0.945))
    fig.savefig(out, dpi=150)
    plt.close(fig)


def report(d, st, events, run_name, condition, cont_path):
    cols = {label: pick(d, cands) for label, cands in SUMMARY}
    L = [f"# Rejuvenescimento periódico: {run_name} ({condition})", "",
         f"Gerado em {datetime.now(timezone.utc).isoformat()} por `xiao_gist/rejuv_report.py`.",
         f"Início e fim de cada ciclo = média das {EDGE} primeiras e das {EDGE} últimas iterações do ciclo.", ""]
    if events:
        modes = sorted({"rebuild" if e.get("rebuilt") else "restart" for e in events})
        reb = [e["rebuild_s"] for e in events if e.get("rebuild_s") is not None]
        L += [f"Rejuvenescimentos: {len(events)} ({', '.join(modes)})"
              + (f"; reconstrução levou {min(reb):.0f}–{max(reb):.0f} s." if reb else "."), ""]
    if cont_path:
        L += [f"Execução contínua usada para comparação: `{cont_path}`.", ""]
    L += ["## Ciclos", "", "| Ciclo | Início (h) | Horas | Iterações | recall@10 mínimo | Inalcançáveis (máx) |",
          "|---|---|---|---|---|---|"]
    for f, r in st.iterrows():
        L.append(f"| {f} | {r.h_inicio:.2f} | {r.horas:.2f} | {int(r.iteracoes)} | {r.recall10_min:.4f} | {fmt(r.unreach_max)} |")
    for label, col in cols.items():
        if col is None:
            continue
        L += ["", f"## {label} (`{col}`)", "",
              "| Ciclo | Início | Fim | Inclinação por hora | Recuperação no rejuvenescimento anterior |",
              "|---|---|---|---|---|"]
        first_ini = st[f"{col}_ini"].iloc[0]
        prev_fim = None
        for f, r in st.iterrows():
            rec = "—"
            if prev_fim is not None and prev_fim != first_ini:
                rec = f"{(prev_fim - r[f'{col}_ini']) / (prev_fim - first_ini) * 100:.0f} %"
            L.append(f"| {f} | {fmt(r[f'{col}_ini'])} | {fmt(r[f'{col}_fim'])} | {fmt(r[f'{col}_por_h'])} | {rec} |")
            prev_fim = r[f"{col}_fim"]
    L += ["", "Recuperação = (fim do ciclo anterior − início deste ciclo) ÷ (fim do ciclo anterior − início do "
          "1º ciclo). 100 % = voltou ao nível do início da execução; 0 % = nada foi devolvido.", "",
          "Leitura: há rejuvenescimento se a recuperação ficar perto de 100 % e o início de cada ciclo não "
          "subir ao longo da execução. Uma execução com uma semente é indício, não prova.", "",
          "![séries por ciclo](fig_rejuv.png)", ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description="Relatório do rejuvenescimento periódico")
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--condition", default=None, help="padrão: w_default, q_default ou h_default, o que existir")
    ap.add_argument("--continuous", default=None,
                    help="iterations.csv de uma execução contínua (sem rejuvenescimento) para comparar")
    args = ap.parse_args()
    root = os.path.join(config.OUTPUT_ROOT, args.run_name)
    cond = args.condition or next((c for c in ("w_default", "q_default", "h_default") if os.path.isdir(os.path.join(root, c))), None)
    if cond is None:
        sys.exit(f"nenhuma condição encontrada em {root}")
    d = load(os.path.join(root, cond, "iterations.csv"))
    cont = load(args.continuous) if args.continuous else None
    if cont is not None:
        cont = cont[cont.horas <= d.horas.max() + 0.5]
    ev_path = os.path.join(root, cond, "phase_events.jsonl")
    events = [json.loads(x) for x in open(ev_path, encoding="utf-8")] if os.path.exists(ev_path) else []
    st = cycle_stats(d)
    figure(d, cont, os.path.join(root, "fig_rejuv.png"),
           f"{args.run_name}: rejuvenescimento periódico ({cond})")
    text = report(d, st, events, args.run_name, cond, args.continuous)
    with open(os.path.join(root, "RELATORIO_REJUV.md"), "w", encoding="utf-8") as f:
        f.write(text)
    st.to_csv(os.path.join(root, "resumo_rejuv.csv"))
    sys.stdout.reconfigure(errors="replace")
    print(text)


if __name__ == "__main__":
    main()
