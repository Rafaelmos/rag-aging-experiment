"""
Comparação Weaviate × Qdrant × hnswlib nos cenários equivalentes de 24 h.

    Weaviate: w_default (churn) e w_control (sem churn)   -> run_24h.sh   (branch exp/weaviate-24h)
    Qdrant:   q_default (churn) e q_control (sem churn)   -> run_q24.sh   (branch exp/qdrant-24h)
              q_default_thr10k (suporte: limiar de indexação padrão, se existir)
    hnswlib:  h_default (churn) e h_control (sem churn)   -> run_h24.sh   (branch exp/hnswlib-24h)

Cada motor grava suas métricas com nomes próprios; a tabela COMMON abaixo diz
qual coluna de cada um mede a mesma coisa. Métricas ausentes num dos CSVs
aparecem como "—". Basta passar os motores que já rodaram.

Uso:
    python -m xiao_gist.compare_engines --weaviate data/xiao_gist/w24_pdfs_s42 \\
        --qdrant data/xiao_gist/q24_pdfs_s42 --hnswlib data/xiao_gist/h24_pdfs_s42

Saída (padrão data/xiao_gist/comparacao_<execuções>/):
    COMPARACAO.md           tabela por métrica e cenário
    comparacao.csv          a mesma tabela em CSV
    fig_series.png          séries brutas por hora, todos os cenários
    fig_por_insercoes.png   memória e índice × milhões de inserções (só churn)
"""
from __future__ import annotations

import argparse
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import kendalltau

ENGINES = ["weaviate", "qdrant", "hnswlib"]

# (rótulo, {motor: coluna}, como medem)
COMMON = [
    ("Memória residente (MB)",
     {"weaviate": "server_rss_mb", "qdrant": "qdrant_rss_mb", "hnswlib": "client_rss_mb"},
     "psutil; no hnswlib é o processo Python que contém o índice"),
    ("Alocador: memória alocada (MB)",
     {"weaviate": "go_heap_alloc_mb", "qdrant": "jemalloc_allocated_mb"}, "Go heap alloc × jemalloc allocated"),
    ("Alocador: memória em uso (MB)",
     {"weaviate": "go_heap_inuse_mb", "qdrant": "jemalloc_active_mb"}, "Go heap in-use × jemalloc active"),
    ("Tamanho do índice",
     {"weaviate": "w_vector_index_size", "qdrant": "seg_vectors", "hnswlib": "hnsw_element_count"},
     "Weaviate: posições reservadas; Qdrant: vetores nos segmentos (vivos + deletados); "
     "hnswlib: elementos no índice (máximo fixo em N)"),
    ("Deletados pendentes",
     {"weaviate": "w_tombstones", "qdrant": "seg_deleted_vectors", "hnswlib": "struct_n_deleted_slots"},
     "tombstones × vetores deletados nos segmentos × posições marcadas como deletadas (a cada 100 iterações)"),
    ("Disco (MB)", {"weaviate": "storage_disk_mb", "qdrant": "storage_disk_mb", "hnswlib": "index_file_mb"},
     "pasta de dados; no hnswlib, o arquivo do índice salvo"),
    ("Threads", {"weaviate": "server_threads", "qdrant": "qdrant_threads", "hnswlib": "proc_threads"}, "psutil"),
    ("Arquivos abertos", {"weaviate": "server_open_files", "qdrant": "qdrant_open_files"}, "psutil"),
    ("Mapeamentos de memória", {"weaviate": "server_mmaps", "qdrant": "qdrant_mmaps", "hnswlib": "proc_mmaps"},
     "/proc/<pid>/maps"),
    ("Memória de kernel do cgroup (MB)",
     {"weaviate": "container_mem_kernel_mb", "qdrant": "container_mem_kernel_mb"},
     "só vale se o servidor rodou no próprio cgroup"),
    ("Tempo médio de consulta (ms)", {e: "query_time_avg_ms" for e in ENGINES}, "60 consultas, uma a uma"),
    ("Latência p95 (ms)", {e: "lat_p95_ms" for e in ENGINES}, ""),
    ("Latência p99 (ms)", {e: "lat_p99_ms" for e in ENGINES}, ""),
    ("recall@10", {e: "recall_at_10" for e in ENGINES}, "ef = 800"),
    ("recall@100", {e: "recall_at_100" for e in ENGINES}, "ef = 800"),
    ("Pontos inalcançáveis agora", {e: "unreach_q0" for e in ENGINES}, "busca exaustiva (ef = N)"),
    ("Inalcançáveis em algum momento", {e: "unreach_ever" for e in ENGINES}, ""),
    ("Inserção (ms por ponto)", {e: "insert_ms_per_point" for e in ENGINES}, ""),
    ("Deleção (ms por ponto)", {e: "delete_ms_per_point" for e in ENGINES}, ""),
    ("Tempo por iteração (s)", {e: "iter_wall_s" for e in ENGINES}, ""),
]
PLOT = [0, 2, 3, 4, 10, 13, 15, 16]  # índices de COMMON nas figuras de séries
OWN_AXIS = ("Tamanho do índice", "Deletados pendentes")  # grandezas diferentes: um eixo por motor

# (motor, cenário) -> (pasta, cor, rótulo)
SCEN = {
    ("weaviate", "churn"): ("w_default", "#D55E00", "Weaviate com churn (w_default)"),
    ("weaviate", "control"): ("w_control", "#F2B48C", "Weaviate controle (w_control)"),
    ("qdrant", "churn"): ("q_default", "#0072B2", "Qdrant com churn (q_default)"),
    ("qdrant", "control"): ("q_control", "#8CC4E8", "Qdrant controle (q_control)"),
    ("qdrant", "support"): ("q_default_thr10k", "#56586B", "Qdrant com churn, limiar padrão (suporte)"),
    ("hnswlib", "churn"): ("h_default", "#009E73", "hnswlib com churn (h_default)"),
    ("hnswlib", "control"): ("h_control", "#8FD3BC", "hnswlib controle (h_control)"),
}


def load(path):
    if not os.path.exists(path):
        return None
    d = pd.read_csv(path, low_memory=False, encoding_errors="replace")
    d["horas"] = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600.0
    d["insercoes_M"] = d.n_deleted.fillna(0).cumsum() / 1e6
    return d


def stats(d, col):
    if d is None or col is None or col not in d or d[col].notna().sum() < 10:
        return {}
    v = d[["horas", "insercoes_M", col]].dropna()
    h = v.horas.astype(int).clip(upper=max(int(round(v.horas.max())) - 1, 0))  # 23,999 h -> última hora = 23
    hm = v.groupby(h)[col].mean()
    out = {"h1": hm.iloc[0], "hfim": hm.iloc[-1], "delta": hm.iloc[-1] - hm.iloc[0],
           "por_h": np.polyfit(v.horas, v[col], 1)[0] if v.horas.max() > 0.5 else np.nan,
           "tau": kendalltau(hm.index, hm.values)[0] if hm.nunique() > 1 else 0.0,
           "max": v[col].max(), "min": v[col].min()}
    if v.insercoes_M.max() > 0.05:
        out["por_M_ins"] = np.polyfit(v.insercoes_M, v[col], 1)[0]
    return out


def fmt(v, nd=4):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "—"
    return f"{v:,.0f}".replace(",", ".") if abs(v) >= 1000 else f"{v:.{nd}g}"


def main():
    ap = argparse.ArgumentParser(description="Comparação Weaviate × Qdrant × hnswlib (24 h)")
    ap.add_argument("--weaviate", help="pasta da execução do Weaviate (com w_default/ e w_control/)")
    ap.add_argument("--qdrant", help="pasta da execução do Qdrant (com q_default/ e q_control/)")
    ap.add_argument("--hnswlib", help="pasta da execução do hnswlib (com h_default/ e h_control/)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    roots = {e: getattr(args, e) for e in ENGINES if getattr(args, e)}
    if not roots:
        sys.exit("passe ao menos um de --weaviate, --qdrant, --hnswlib")
    data = {k: (load(os.path.join(roots[k[0]], v[0], "iterations.csv")) if k[0] in roots else None)
            for k, v in SCEN.items()}
    present = [k for k, d in data.items() if d is not None]
    if not any(k[1] == "churn" for k in present):
        sys.exit("nenhum cenário com churn encontrado")
    names = "_x_".join(os.path.basename(os.path.normpath(roots[e])) for e in ENGINES
                       if e in roots and any(k[0] == e for k in present))
    first = next(iter(roots.values()))
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(first)), f"comparacao_{names}")
    os.makedirs(out, exist_ok=True)

    rows = []
    for label, cols, _ in COMMON:
        for key in SCEN:
            s = stats(data[key], cols.get(key[0]))
            rows.append({"metrica": label, "motor": key[0], "cenario": key[1], "coluna": cols.get(key[0]), **s})
    tab = pd.DataFrame(rows)
    tab.to_csv(os.path.join(out, "comparacao.csv"), index=False)

    def cell(label, eng, scen):
        r = tab[(tab.metrica == label) & (tab.motor == eng) & (tab.cenario == scen)]
        return r.iloc[0] if len(r) else pd.Series(dtype=float)

    L = ["# Comparação Weaviate × Qdrant × hnswlib, 24 h por cenário", "",
         " · ".join(f"{e}: `{roots[e]}`" for e in roots), "",
         "## Execuções", "", "| Cenário | Iterações | Horas | Inserções (milhões) |", "|---|---|---|---|"]
    for key in present:
        d = data[key]
        L.append(f"| {SCEN[key][2]} | {len(d) - 1} | {d.horas.max():.2f} | {d.insercoes_M.max():.2f} |")
    missing = [SCEN[k][0] for k in SCEN if k[0] in roots and data[k] is None and k[1] != "support"]
    if missing:
        L += ["", f"**Cenários ainda sem dados:** {', '.join(missing)}."]
    L += ["", "## Métricas", "",
          "Início e fim = média da 1ª e da última hora. Por hora = reta ajustada sobre todas as iterações. "
          "τ = Kendall sobre as médias horárias. Por milhão de inserções = reta ajustada contra as inserções "
          "acumuladas (só churn). Efeito do churn = variação com churn − variação no controle do mesmo motor.", "",
          "| Métrica | Motor | Churn: início → fim | Churn: por hora | Churn: τ | Churn: por milhão de inserções "
          "| Controle: início → fim | Efeito do churn |", "|---|---|---|---|---|---|---|---|"]
    for label, cols, _ in COMMON:
        for eng in ENGINES:
            if eng not in roots or eng not in cols:
                continue
            c, k = cell(label, eng, "churn"), cell(label, eng, "control")
            eff = (c.get("delta") - k.get("delta")) if pd.notna(c.get("delta")) and pd.notna(k.get("delta")) else None
            L.append(f"| {label} | {eng} | {fmt(c.get('h1'))} → {fmt(c.get('hfim'))} | {fmt(c.get('por_h'))} | "
                     f"{fmt(c.get('tau'), 2)} | {fmt(c.get('por_M_ins'))} | {fmt(k.get('h1'))} → {fmt(k.get('hfim'))} | "
                     f"{fmt(eff)} |")
    if data[("qdrant", "support")] is not None:
        L += ["", "## Suporte: Qdrant com o limiar de indexação padrão (10.000 KB)", "",
              "| Métrica | q_default (limiar 1 KB) | q_default_thr10k (limiar padrão) |", "|---|---|---|"]
        for label, cols, _ in COMMON:
            if "qdrant" in cols:
                a, b = cell(label, "qdrant", "churn"), cell(label, "qdrant", "support")
                L.append(f"| {label} | {fmt(a.get('h1'))} → {fmt(a.get('hfim'))} | {fmt(b.get('h1'))} → {fmt(b.get('hfim'))} |")
    L += ["", "## O que cada linha compara", "", "| Métrica | Weaviate | Qdrant | hnswlib | Observação |",
          "|---|---|---|---|---|"]
    for label, cols, note in COMMON:
        L.append(f"| {label} | " + " | ".join(f"`{cols[e]}`" if e in cols else "—" for e in ENGINES) + f" | {note} |")
    L += ["", "Ressalvas: uma semente por cenário; execuções em sequência; cada motor faz quantas iterações "
          "conseguir em 24 h, por isso compare também por milhão de inserções. O \"tamanho do índice\" não é a "
          "mesma grandeza nos três motores; compare a tendência, não o valor.", "",
          "![séries](fig_series.png)", "", "![por inserções](fig_por_insercoes.png)", ""]
    with open(os.path.join(out, "COMPARACAO.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    # séries brutas por hora
    order = [k for k in SCEN if k[1] == "control"] + [k for k in SCEN if k[1] != "control"]
    fig, axes = plt.subplots(4, 2, figsize=(17, 16), sharex=True)
    for ax, i in zip(axes.ravel(), PLOT):
        label, cols, _ = COMMON[i]
        engs = [e for e in ENGINES if e in cols and any(data[k] is not None for k in SCEN if k[0] == e)]
        axis = {}
        if label in OWN_AXIS and len(engs) > 1:  # um eixo por motor (grandezas diferentes)
            axis[engs[0]] = ax
            for j, e in enumerate(engs[1:]):
                a2 = ax.twinx()
                a2.spines["right"].set_position(("axes", 1 + 0.12 * j))
                axis[e] = a2
            for e, a in axis.items():
                a.set_ylabel(f"{e}: {cols[e]}", color=SCEN[(e, "churn")][1], fontsize=8)
        for key in order:
            d, col = data[key], cols.get(key[0])
            if d is not None and col in d:
                axis.get(key[0], ax).plot(d.horas, d[col], color=SCEN[key][1], lw=0.5, rasterized=True)
        ax.set_title(label, fontsize=11, loc="left")
        ax.grid(alpha=0.25)
        ax.spines[["top"]].set_visible(False)
        ax.ticklabel_format(axis="y", useOffset=False)
    for ax in axes[-1]:
        ax.set_xlabel("horas de execução")
    handles = [plt.Line2D([0], [0], color=SCEN[k][1], lw=3, label=SCEN[k][2]) for k in SCEN if data[k] is not None]
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False, fontsize=10, bbox_to_anchor=(0.5, 0.98))
    fig.suptitle("Séries de 24 h (dados brutos, uma medição por iteração)", fontsize=14, y=0.997)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.subplots_adjust(wspace=0.55, right=0.86)  # espaço para os eixos extras à direita
    fig.savefig(os.path.join(out, "fig_series.png"), dpi=150)
    plt.close(fig)

    # memória e índice por inserções acumuladas (só churn)
    fig, axes = plt.subplots(1, 3, figsize=(16, 5))
    for ax, i in zip(axes, [0, 2, 3]):
        label, cols, _ = COMMON[i]
        for key in [k for k in SCEN if k[1] in ("churn", "support")]:
            d, col = data[key], cols.get(key[0])
            if d is not None and col in d:
                ax.plot(d.insercoes_M, d[col], color=SCEN[key][1], lw=0.5, rasterized=True, label=SCEN[key][2])
        ax.set_title(label, fontsize=11, loc="left")
        ax.set_xlabel("inserções acumuladas (milhões)")
        ax.grid(alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
        if label in OWN_AXIS:
            ax.set_yscale("symlog")
    axes[0].legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_por_insercoes.png"), dpi=150)
    plt.close(fig)
    sys.stdout.reconfigure(errors="replace")
    print("\n".join(L))
    print(f"\nsaída: {out}")


if __name__ == "__main__":
    main()
