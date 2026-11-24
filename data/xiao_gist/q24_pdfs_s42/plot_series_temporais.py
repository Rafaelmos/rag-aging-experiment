"""Séries temporais da rodada q24_pdfs_s42: q_default e q_default_thr10k (churn) x q_control (sem churn).

Equivalente Qdrant do w24_pdfs_s42/plot_series_temporais.py.

Uso:  python plot_series_temporais.py
Lê   <cenário>/iterations.csv (mesma pasta do script).
Gera series_temporais.png.

Dados brutos: cada painel desenha TODAS as iterações gravadas no CSV, uma a
uma, sem média, mediana, janela ou suavização. O eixo x é o tempo real de
início de cada iteração, em horas desde o começo da execução.
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import pandas as pd

AQUI = Path(__file__).resolve().parent

# Paleta Okabe-Ito (distinguível por daltônicos).
# Ordem = ordem de desenho: os cenários com churn vão por baixo, o controle por cima.
CENARIOS = {
    "q_default": ("q_default (com churn, limiar 1 KB)", "#D55E00"),
    "q_default_thr10k": ("q_default_thr10k (com churn, limiar padrão)", "#009E73"),
    "q_control": ("q_control (sem churn)", "#0072B2"),
}

# (coluna, título, valor "normal": pontos diferentes dele ganham marcador, divisor)
PAINEIS = [
    ("qdrant_rss_mb", "Memória residente do processo (MB)", None, 1),
    ("jemalloc_active_mb", "jemalloc: memória em uso (MB)", None, 1),
    ("seg_vectors", "Vetores nos segmentos (vivos + deletados)", None, 1),
    ("storage_disk_mb", "Disco (GB)", None, 1e3),
    ("seg_deleted_vectors", "Vetores deletados pendentes", None, 1),
    ("qdrant_mmaps", "Mapeamentos de memória do processo", None, 1),
    ("query_time_avg_ms", "Tempo médio de consulta (ms)", None, 1),
    ("lat_p99_ms", "Latência p99 (ms)", None, 1),
    ("recall_at_10", "recall@10", 1.0, 1),
    ("unreach_q0", "Pontos inalcançáveis agora", 0.0, 1),
    ("unreach_ever", "Pontos inalcançáveis em algum momento (acumulado)", None, 1),
    ("seg_total", "Segmentos", None, 1),
]


def carregar(cenario: str) -> pd.DataFrame:
    colunas = ["iteration", "ts_start_epoch"] + [p[0] for p in PAINEIS]
    d = pd.read_csv(AQUI / cenario / "iterations.csv", usecols=colunas, low_memory=False)
    d = d[d.iteration > 0]
    d["horas"] = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600.0
    return d


def main() -> None:
    dados = {c: carregar(c) for c in CENARIOS}

    fig, eixos = plt.subplots(6, 2, figsize=(15, 22.5), sharex=True)
    for ax, (col, titulo, normal, div) in zip(eixos.ravel(), PAINEIS):
        for cenario, (_, cor) in CENARIOS.items():
            d = dados[cenario]
            ax.plot(d.horas, d[col] / div, color=cor, lw=0.5, rasterized=True)
            if normal is not None:  # eventos raros: marcar para ficarem visíveis
                fora = d[d[col] != normal]
                ax.plot(fora.horas, fora[col] / div, "o", color=cor, ms=3, rasterized=True)
        ax.set_title(titulo, fontsize=11, loc="left")
        ax.grid(alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_xlim(0, 24)
        ax.set_xticks(range(0, 25, 2))
        ax.ticklabel_format(axis="y", useOffset=False)
    for ax in eixos[-1]:
        ax.set_xlabel("horas de execução")

    n = {c: len(dados[c]) for c in CENARIOS}
    legenda = [Line2D([0], [0], color=cor, lw=3, label=f"{rotulo}: {n[c]:,} iterações".replace(",", "."))
               for c, (rotulo, cor) in reversed(list(CENARIOS.items()))]
    fig.legend(handles=legenda, loc="upper center", ncol=3, frameon=False,
               fontsize=11, bbox_to_anchor=(0.5, 0.972))
    fig.suptitle("q24_pdfs_s42: séries temporais de 24 h (Qdrant, corpus de PDFs, semente 42)",
                 fontsize=14, y=0.989)
    fig.text(0.5, 0.004,
             "Dados brutos: um ponto por iteração, sem média nem suavização. "
             "Círculos marcam iterações com recall@10 < 1 ou com pontos inalcançáveis.",
             ha="center", fontsize=9, color="#555")
    fig.tight_layout(rect=(0, 0.01, 1, 0.958))
    saida = AQUI / "series_temporais.png"
    fig.savefig(saida, dpi=150)
    print("gravado:", saida)


if __name__ == "__main__":
    main()
