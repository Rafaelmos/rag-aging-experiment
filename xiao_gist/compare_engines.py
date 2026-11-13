"""
Comparação Weaviate × Qdrant nos cenários equivalentes de 24 h.

    Weaviate: w_default (churn) e w_control (sem churn)   -> run_24h.sh
    Qdrant:   q_default (churn) e q_control (sem churn)   -> run_q24.sh

Cada motor grava suas métricas com nomes próprios; a tabela COMMON abaixo diz
qual coluna de cada um mede a mesma coisa. Métricas ausentes num dos CSVs
(por exemplo, colunas criadas depois da execução) aparecem como "—".

Uso:
    python -m xiao_gist.compare_engines \\
        --weaviate data/xiao_gist/w24_pdfs_s42 --qdrant data/xiao_gist/q24_pdfs_s42

Saída (padrão data/xiao_gist/comparacao_<weaviate>_x_<qdrant>/):
    COMPARACAO.md           tabela por métrica e cenário
    comparacao.csv          a mesma tabela em CSV
    fig_series.png          séries brutas por hora, os quatro cenários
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

# (rótulo, coluna no Weaviate, coluna no Qdrant, como medem)
COMMON = [
    ("Memória residente do servidor (MB)", "server_rss_mb", "qdrant_rss_mb", "psutil, igual nos dois"),
    ("Alocador: memória alocada (MB)", "go_heap_alloc_mb", "jemalloc_allocated_mb", "Go heap alloc × jemalloc allocated"),
    ("Alocador: memória em uso (MB)", "go_heap_inuse_mb", "jemalloc_active_mb", "Go heap in-use × jemalloc active"),
    ("Tamanho do índice", "w_vector_index_size", "seg_vectors",
     "Weaviate: posições reservadas; Qdrant: vetores nos segmentos (vivos + deletados)"),
    ("Deletados pendentes", "w_tombstones", "seg_deleted_vectors", "tombstones × vetores deletados nos segmentos"),
    ("Disco (MB)", "storage_disk_mb", "storage_disk_mb", "du da pasta de dados, igual nos dois"),
    ("Threads do servidor", "server_threads", "qdrant_threads", "psutil, igual nos dois"),
    ("Arquivos abertos", "server_open_files", "qdrant_open_files", "psutil, igual nos dois"),
    ("Mapeamentos de memória", "server_mmaps", "qdrant_mmaps", "/proc/<pid>/maps, igual nos dois"),
    ("Memória de kernel do cgroup (MB)", "container_mem_kernel_mb", "container_mem_kernel_mb",
     "só vale se o servidor rodou no próprio cgroup"),
    ("Tempo médio de consulta (ms)", "query_time_avg_ms", "query_time_avg_ms", "60 consultas, uma a uma"),
    ("Latência p95 (ms)", "lat_p95_ms", "lat_p95_ms", ""),
    ("Latência p99 (ms)", "lat_p99_ms", "lat_p99_ms", ""),
    ("recall@10", "recall_at_10", "recall_at_10", "ef = 800"),
    ("recall@100", "recall_at_100", "recall_at_100", "ef = 800"),
    ("Pontos inalcançáveis agora", "unreach_q0", "unreach_q0", "busca exaustiva, igual nos dois"),
    ("Inalcançáveis em algum momento", "unreach_ever", "unreach_ever", ""),
    ("Inserção (ms por ponto)", "insert_ms_per_point", "insert_ms_per_point", ""),
    ("Deleção (ms por ponto)", "delete_ms_per_point", "delete_ms_per_point", ""),
    ("Tempo por iteração (s)", "iter_wall_s", "iter_wall_s", ""),
]
PLOT = [0, 2, 3, 4, 5, 10, 13, 15]  # índices de COMMON nas figuras de séries
SCEN = {  # (motor, cenário) -> (cor, rótulo)
    ("weaviate", "churn"): ("#D55E00", "Weaviate com churn (w_default)"),
    ("weaviate", "control"): ("#F2B48C", "Weaviate controle (w_control)"),
    ("qdrant", "churn"): ("#0072B2", "Qdrant com churn (q_default)"),
    ("qdrant", "control"): ("#8CC4E8", "Qdrant controle (q_control)"),
}
DIRS = {("weaviate", "churn"): "w_default", ("weaviate", "control"): "w_control",
        ("qdrant", "churn"): "q_default", ("qdrant", "control"): "q_control"}


def load(path):
    if not os.path.exists(path):
        return None
    d = pd.read_csv(path, low_memory=False, encoding_errors="replace")
    d["horas"] = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600.0
    d["insercoes_M"] = d.n_deleted.fillna(0).cumsum() / 1e6
    return d


def col_of(engine, item):
    return item[1] if engine == "weaviate" else item[2]


def stats(d, col):
    if d is None or col not in d or d[col].notna().sum() < 10:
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
    ap = argparse.ArgumentParser(description="Comparação Weaviate × Qdrant (24 h)")
    ap.add_argument("--weaviate", required=True, help="pasta da execução do Weaviate (com w_default/ e w_control/)")
    ap.add_argument("--qdrant", required=True, help="pasta da execução do Qdrant (com q_default/ e q_control/)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    roots = {"weaviate": args.weaviate, "qdrant": args.qdrant}
    data = {k: load(os.path.join(roots[k[0]], DIRS[k], "iterations.csv")) for k in DIRS}
    missing = [DIRS[k] for k, v in data.items() if v is None]
    if all(data[k] is None for k in data if k[1] == "churn"):
        sys.exit("nenhum cenário com churn encontrado")
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.weaviate)),
                                   f"comparacao_{os.path.basename(os.path.normpath(args.weaviate))}"
                                   f"_x_{os.path.basename(os.path.normpath(args.qdrant))}")
    os.makedirs(out, exist_ok=True)

    rows = []
    for item in COMMON:
        for key in DIRS:
            s = stats(data[key], col_of(key[0], item))
            rows.append({"metrica": item[0], "motor": key[0], "cenario": key[1],
                         "coluna": col_of(key[0], item), **s})
    tab = pd.DataFrame(rows)
    tab.to_csv(os.path.join(out, "comparacao.csv"), index=False)

    L = ["# Comparação Weaviate × Qdrant, 24 h por cenário", "",
         f"Weaviate: `{args.weaviate}` · Qdrant: `{args.qdrant}`", ""]
    if missing:
        L += [f"**Cenários ausentes:** {', '.join(missing)}.", ""]
    L += ["## Execuções", "", "| Cenário | Iterações | Horas | Inserções (milhões) |", "|---|---|---|---|"]
    for key, d in data.items():
        if d is not None:
            L.append(f"| {SCEN[key][1]} | {len(d) - 1} | {d.horas.max():.2f} | {d.insercoes_M.max():.2f} |")
    L += ["", "## Métricas", "",
          "Início e fim = média da 1ª e da última hora. Por hora = reta ajustada sobre todas as iterações. "
          "τ = Kendall sobre as médias horárias. Por milhão de inserções = reta ajustada contra as inserções "
          "acumuladas (só churn). Efeito do churn = variação com churn − variação no controle do mesmo motor.", "",
          "| Métrica | Motor | Churn: início → fim | Churn: por hora | Churn: τ | Churn: por milhão de inserções "
          "| Controle: início → fim | Efeito do churn |", "|---|---|---|---|---|---|---|---|"]
    for item in COMMON:
        for eng in ("weaviate", "qdrant"):
            c = tab[(tab.metrica == item[0]) & (tab.motor == eng) & (tab.cenario == "churn")].iloc[0]
            k = tab[(tab.metrica == item[0]) & (tab.motor == eng) & (tab.cenario == "control")].iloc[0]
            eff = c.get("delta") - k.get("delta") if pd.notna(c.get("delta")) and pd.notna(k.get("delta")) else None
            L.append(f"| {item[0]} | {eng} | {fmt(c.get('h1'))} → {fmt(c.get('hfim'))} | {fmt(c.get('por_h'))} | "
                     f"{fmt(c.get('tau'), 2)} | {fmt(c.get('por_M_ins'))} | {fmt(k.get('h1'))} → {fmt(k.get('hfim'))} | "
                     f"{fmt(eff)} |")
    L += ["", "## O que cada linha compara", "", "| Métrica | Weaviate | Qdrant | Observação |", "|---|---|---|---|"]
    for item in COMMON:
        L.append(f"| {item[0]} | `{item[1]}` | `{item[2]}` | {item[3]} |")
    L += ["", "Ressalvas: uma semente por cenário; execuções em sequência; cada motor faz quantas iterações "
          "conseguir em 24 h, por isso compare também por milhão de inserções. O \"tamanho do índice\" não é a "
          "mesma grandeza nos dois motores; compare a tendência, não o valor.", "",
          "![séries](fig_series.png)", "", "![por inserções](fig_por_insercoes.png)", ""]
    with open(os.path.join(out, "COMPARACAO.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    # séries brutas por hora
    fig, axes = plt.subplots(4, 2, figsize=(15, 16), sharex=True)
    for ax, i in zip(axes.ravel(), PLOT):
        item = COMMON[i]
        # grandezas diferentes nos dois motores: o Qdrant ganha eixo próprio (à direita)
        own_axis = item[0] in ("Tamanho do índice", "Deletados pendentes")
        qax = ax.twinx() if own_axis else ax
        for key in [("weaviate", "control"), ("qdrant", "control"), ("weaviate", "churn"), ("qdrant", "churn")]:
            d, col = data[key], col_of(key[0], item)
            if d is not None and col in d:
                (qax if key[0] == "qdrant" else ax).plot(d.horas, d[col], color=SCEN[key][0], lw=0.5,
                                                         rasterized=True)
        if own_axis:
            ax.set_ylabel(f"Weaviate: {item[1]}", color=SCEN[("weaviate", "churn")][0], fontsize=9)
            qax.set_ylabel(f"Qdrant: {item[2]}", color=SCEN[("qdrant", "churn")][0], fontsize=9)
            qax.spines[["top"]].set_visible(False)
        ax.set_title(item[0], fontsize=11, loc="left")
        ax.grid(alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
        ax.ticklabel_format(axis="y", useOffset=False)
    for ax in axes[-1]:
        ax.set_xlabel("horas de execução")
    handles = [plt.Line2D([0], [0], color=SCEN[k][0], lw=3, label=SCEN[k][1]) for k in SCEN]
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False, fontsize=11, bbox_to_anchor=(0.5, 0.975))
    fig.suptitle("Weaviate × Qdrant: séries de 24 h (dados brutos, uma medição por iteração)", fontsize=14, y=0.995)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(os.path.join(out, "fig_series.png"), dpi=150)
    plt.close(fig)

    # memória e índice por inserções acumuladas (só churn)
    fig, axes = plt.subplots(1, 3, figsize=(16, 5))
    for ax, i in zip(axes, [0, 2, 3]):
        item = COMMON[i]
        for eng in ("weaviate", "qdrant"):
            d, col = data[(eng, "churn")], col_of(eng, item)
            if d is not None and col in d:
                ax.plot(d.insercoes_M, d[col], color=SCEN[(eng, "churn")][0], lw=0.5, rasterized=True,
                        label=SCEN[(eng, "churn")][1])
        ax.set_title(item[0], fontsize=11, loc="left")
        ax.set_xlabel("inserções acumuladas (milhões)")
        ax.grid(alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].legend(frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_por_insercoes.png"), dpi=150)
    plt.close(fig)
    sys.stdout.reconfigure(errors="replace")
    print("\n".join(L))
    print(f"\nsaída: {out}")


if __name__ == "__main__":
    main()
