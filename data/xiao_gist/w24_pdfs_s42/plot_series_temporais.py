"""Séries temporais da rodada w24_pdfs_s42: w_default (churn) x w_control (sem churn).

Uso:  python plot_series_temporais.py
Lê   w_default/iterations.csv e w_control/iterations.csv (mesma pasta do script).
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

# Azul x vermelhão (paleta Okabe-Ito, distinguível por daltônicos).
# Ordem = ordem de desenho: o churn vai por baixo, o controle por cima.
CENARIOS = {
    "w_default": ("w_default (com churn)", "#D55E00"),
    "w_control": ("w_control (sem churn)", "#0072B2"),
}

# (coluna, título, valor "normal": pontos diferentes dele ganham marcador)
PAINEIS = [
    ("proc_resident_mb", "Memória residente do processo (MB)", None),
    ("go_heap_inuse_mb", "Heap do Go em uso (MB)", None),
    ("w_vector_index_size", "Capacidade do índice (posições)", None),
    ("storage_disk_mb", "Disco (MB)", None),
    ("w_tombstones", "Tombstones pendentes", None),
    ("query_time_avg_ms", "Tempo médio de consulta (ms)", None),
    ("lat_p99_ms", "Latência p99 (ms)", None),
    ("recall_at_10", "recall@10", 1.0),
    ("unreach_q0", "Pontos inalcançáveis agora", 0.0),
    ("unreach_ever", "Pontos inalcançáveis em algum momento (acumulado)", None),
]


def carregar(cenario: str) -> pd.DataFrame:
    colunas = ["ts_start_epoch"] + [p[0] for p in PAINEIS]
    d = pd.read_csv(AQUI / cenario / "iterations.csv", usecols=colunas, low_memory=False)
    d["horas"] = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600.0
    return d


def main() -> None:
    dados = {c: carregar(c) for c in CENARIOS}

    fig, eixos = plt.subplots(5, 2, figsize=(15, 19), sharex=True)
    for ax, (col, titulo, normal) in zip(eixos.ravel(), PAINEIS):
        for cenario, (_, cor) in CENARIOS.items():
            d = dados[cenario]
            ax.plot(d.horas, d[col], color=cor, lw=0.5, rasterized=True)
            if normal is not None:  # eventos raros de 1 iteração: marcar para ficarem visíveis
                fora = d[d[col] != normal]
                ax.plot(fora.horas, fora[col], "o", color=cor, ms=4)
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
    fig.legend(handles=legenda, loc="upper center", ncol=2, frameon=False,
               fontsize=12, bbox_to_anchor=(0.5, 0.967))
    fig.suptitle("w24_pdfs_s42: séries temporais de 24 h (Weaviate, corpus de PDFs, semente 42)",
                 fontsize=14, y=0.987)
    fig.text(0.5, 0.004,
             "Dados brutos: um ponto por iteração, sem média nem suavização. "
             "Círculos marcam iterações com recall@10 < 1 ou com pontos inalcançáveis.",
             ha="center", fontsize=9, color="#555")
    fig.tight_layout(rect=(0, 0.012, 1, 0.95))
    saida = AQUI / "series_temporais.png"
    fig.savefig(saida, dpi=150)
    print("gravado:", saida)


if __name__ == "__main__":
    main()
