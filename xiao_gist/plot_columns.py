"""Gráficos de TODAS as colunas de iterations.csv, por cenário, + comparação das principais.

Uso:
    python -m xiao_gist.plot_columns --run-name w24_pdfs_s42
    python -m xiao_gist.plot_columns --run-name w24_pdfs_s42 --conditions w_default w_control
    python -m xiao_gist.plot_columns --run-name q24_pdfs_s42 --conditions q_default q_default_thr10k q_control

Cenários q_* (Qdrant) usam os grupos e a figura de comparação do Qdrant; os w_* ficam como antes.

Saída em data/xiao_gist/<run>/graficos/:
    <cenário>/NN_<grupo>.png       uma figura por grupo de colunas (todas as colunas)
    indice_colunas.csv             coluna, grupo, descrição e estado (dados/constante/vazia) por cenário
    comparacao_principais.png      métricas principais, churn × controle no mesmo eixo (médias por hora)

O eixo x é o tempo decorrido (horas); cada painel mostra o valor por iteração (claro) e a média
por hora (escuro). Colunas container_* medem a sessão inteira no modo binário, não só o Weaviate.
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

SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
RAW, MEAN = "#b7d3f6", "#2a78d6"
COND_COLOR = {"w_default": "#2a78d6", "w_control": "#eb6834",
              "q_default": "#2a78d6", "q_control": "#eb6834", "q_default_thr10k": "#1baf7a"}

SKIP = {"iteration", "ts_start_epoch", "ts_end_epoch", "server_pid"}  # eixo/identificadores

# coluna -> (grupo, descrição). Colunas não listadas caem no grupo pelo prefixo.
DESC = {
    "iter_wall_s": ("Tempo e carga", "Duração da iteração (s)"),
    "n_total": ("Tempo e carga", "Pontos no índice (N)"),
    "n_deleted": ("Tempo e carga", "Pontos deletados/reinseridos na iteração"),
    "n_available_pool": ("Tempo e carga", "Pontos elegíveis para deleção"),
    "delete_s": ("Tempo e carga", "Tempo total de deleção (s)"),
    "insert_s": ("Tempo e carga", "Tempo total de inserção (s)"),
    "delete_ms_per_point": ("Tempo e carga", "Deleção por ponto (ms)"),
    "insert_ms_per_point": ("Tempo e carga", "Inserção por ponto (ms)"),
    "update_ms_per_point": ("Tempo e carga", "Update por ponto (ms)"),
    "wait_cleanup_s": ("Tempo e carga", "Espera pela limpeza (s)"),
    "wait_cleanup_ok": ("Tempo e carga", "Limpeza concluída na espera"),
    "tombstones_before_measure": ("Tempo e carga", "Tombstones antes de medir"),
    "measure_s": ("Tempo e carga", "Tempo de medição (s)"),
    "recall_at_1": ("Qualidade de busca", "recall@1"),
    "recall_at_10": ("Qualidade de busca", "recall@10 (o que o RAG usa)"),
    "recall_at_100": ("Qualidade de busca", "recall@100"),
    "self_n": ("Qualidade de busca", "Auto-busca: amostra"),
    "self_miss_top1": ("Qualidade de busca", "Auto-busca: falhas top-1"),
    "self_miss_rate_top1": ("Qualidade de busca", "Auto-busca: taxa de falha top-1"),
    "self_miss_top10": ("Qualidade de busca", "Auto-busca: falhas top-10"),
    "self_dup_hits": ("Qualidade de busca", "Auto-busca: duplicatas"),
    "self_s": ("Qualidade de busca", "Auto-busca: tempo (s)"),
    "reach_s": ("Alcançabilidade", "Tempo da medição de alcance (s)"),
    "reach_queries": ("Alcançabilidade", "Consultas de alcance"),
    "unreach_q0": ("Alcançabilidade", "Inalcançáveis (consulta 0)"),
    "unreach_q0_rate": ("Alcançabilidade", "Taxa de inalcançáveis (consulta 0)"),
    "unreach_union": ("Alcançabilidade", "Inalcançáveis (união de 5 consultas)"),
    "unreach_union_rate": ("Alcançabilidade", "Taxa de inalcançáveis (união)"),
    "reach_found_min": ("Alcançabilidade", "Pontos encontrados (mín.)"),
    "reach_found_max": ("Alcançabilidade", "Pontos encontrados (máx.)"),
    "unreach_new": ("Alcançabilidade", "Novos inalcançáveis"),
    "unreach_recovered": ("Alcançabilidade", "Inalcançáveis recuperados"),
    "unreach_persistent": ("Alcançabilidade", "Inalcançáveis persistentes"),
    "unreach_ever": ("Alcançabilidade", "Já inalcançáveis alguma vez (acumulado)"),
    "query_time_avg_ms": ("Latência", "Tempo médio de consulta (ms)"),
    "query_time_total_s": ("Latência", "Tempo total das consultas (s)"),
    "lat_n": ("Latência", "Consultas medidas"),
    "lat_mean_ms": ("Latência", "Latência média (ms)"),
    "lat_p50_ms": ("Latência", "Latência p50 (ms)"),
    "lat_p95_ms": ("Latência", "Latência p95 (ms)"),
    "lat_p99_ms": ("Latência", "Latência p99 (ms)"),
    "lat_max_ms": ("Latência", "Latência máxima (ms)"),
    "coll_points": ("Weaviate", "Objetos na coleção (cliente)"),
    "w_object_count": ("Weaviate", "Objetos (Prometheus)"),
    "w_tombstones": ("Weaviate", "Tombstones pendentes"),
    "w_vector_index_size": ("Weaviate", "Capacidade do índice HNSW"),
    "w_vector_index_operations": ("Weaviate", "Operações no índice"),
    "w_tombstone_cleaned_total": ("Weaviate", "Tombstones limpos (acumulado)"),
    "w_tombstone_reassign_neighbors_total": ("Weaviate", "Reatribuições de vizinhos (acumulado)"),
    "w_tombstone_delete_list_size": ("Weaviate", "Lista de deleção"),
    "w_tombstone_cleanup_threads": ("Weaviate", "Threads de limpeza"),
    "w_maintenance_ms": ("Weaviate", "Tempo de manutenção (ms)"),
    "storage_disk_mb": ("Weaviate", "Disco do storage (MB)"),
    "go_heap_objects": ("Memória do Go", "Objetos no heap"),
    "go_heap_alloc_mb": ("Memória do Go", "Heap alocado (MB)"),
    "go_heap_inuse_mb": ("Memória do Go", "Heap em uso (MB)"),
    "go_heap_idle_mb": ("Memória do Go", "Heap ocioso (MB)"),
    "go_heap_released_mb": ("Memória do Go", "Heap devolvido ao SO (MB)"),
    "go_sys_mb": ("Memória do Go", "Memória obtida do SO (MB)"),
    "go_goroutines": ("Memória do Go", "Goroutines"),
    "go_gc_count": ("Memória do Go", "Ciclos de GC (acumulado)"),
    "proc_resident_mb": ("Processo do Weaviate", "Memória residente (Prometheus, MB)"),
    "proc_open_fds": ("Processo do Weaviate", "Descritores abertos (Prometheus)"),
    "server_rss_mb": ("Processo do Weaviate", "RSS do servidor (MB)"),
    "server_vms_mb": ("Processo do Weaviate", "Memória virtual do servidor (MB)"),
    "server_threads": ("Processo do Weaviate", "Threads do servidor"),
    "server_open_files": ("Processo do Weaviate", "Arquivos abertos do servidor"),
    "client_rss_mb": ("Host e cliente", "RSS do cliente Python (MB)"),
    "host_cpu_pct": ("Host e cliente", "CPU do host (%)"),
    "host_mem_used_pct": ("Host e cliente", "Memória do host usada (%)"),
    "host_swap_used_mb": ("Host e cliente", "Swap usada (MB)"),
    "host_load1": ("Host e cliente", "Load average 1 min"),
    "metrics_error": ("Host e cliente", "Erro na coleta de métricas"),
}
# Qdrant (cenários q_*): colunas próprias, ou que no Qdrant pertencem a outro grupo.
Q_DESC = {
    "wait_optimizer_s": ("Tempo e carga", "Espera pelo otimizador (s)"),
    "wait_optimizer_ok": ("Tempo e carga", "Otimizador ocioso na espera"),
    "coll_status": ("Qdrant: coleção e segmentos", "Status da coleção"),
    "coll_optimizer_status": ("Qdrant: coleção e segmentos", "Status do otimizador"),
    "coll_points": ("Qdrant: coleção e segmentos", "Pontos na coleção"),
    "coll_indexed_vectors": ("Qdrant: coleção e segmentos", "Vetores indexados (coleção)"),
    "coll_segments": ("Qdrant: coleção e segmentos", "Segmentos (coleção)"),
    "seg_total": ("Qdrant: coleção e segmentos", "Segmentos"),
    "seg_plain": ("Qdrant: coleção e segmentos", "Segmentos sem índice (plain)"),
    "seg_indexed": ("Qdrant: coleção e segmentos", "Segmentos com HNSW"),
    "seg_appendable": ("Qdrant: coleção e segmentos", "Segmentos que aceitam escrita"),
    "seg_points": ("Qdrant: coleção e segmentos", "Pontos nos segmentos"),
    "seg_vectors": ("Qdrant: coleção e segmentos", "Vetores nos segmentos (vivos + deletados)"),
    "seg_indexed_vectors": ("Qdrant: coleção e segmentos", "Vetores indexados nos segmentos"),
    "seg_deleted_vectors": ("Qdrant: coleção e segmentos", "Vetores deletados pendentes"),
    "seg_deferred_points": ("Qdrant: coleção e segmentos", "Pontos adiados"),
    "seg_deleted_deferred_points": ("Qdrant: coleção e segmentos", "Pontos adiados deletados"),
    "seg_vectors_mb": ("Qdrant: coleção e segmentos", "Vetores (MB)"),
    "seg_ram_mb": ("Qdrant: coleção e segmentos", "Segmentos em RAM (MB)"),
    "seg_disk_mb": ("Qdrant: coleção e segmentos", "Segmentos em disco (MB)"),
    "seg_max_points": ("Qdrant: coleção e segmentos", "Maior segmento (pontos)"),
    "seg_min_points_nonempty": ("Qdrant: coleção e segmentos", "Menor segmento não vazio (pontos)"),
    "seg_max_deleted_ratio": ("Qdrant: coleção e segmentos", "Maior fração de deletados num segmento"),
    "seg_points_in_plain": ("Qdrant: coleção e segmentos", "Pontos em segmentos sem índice"),
    "seg_points_in_indexed": ("Qdrant: coleção e segmentos", "Pontos em segmentos com HNSW"),
    "shard_status": ("Qdrant: coleção e segmentos", "Status do shard"),
    "shard_points": ("Qdrant: coleção e segmentos", "Pontos no shard"),
    "shard_vectors": ("Qdrant: coleção e segmentos", "Vetores no shard"),
    "shard_vectors_mb": ("Qdrant: coleção e segmentos", "Vetores do shard (MB)"),
    "shard_total_optimized_points": ("Qdrant: otimizador", "Pontos otimizados (acumulado)"),
    "shard_update_queue_len": ("Qdrant: otimizador", "Fila de updates do shard"),
    "shard_update_op_num": ("Qdrant: otimizador", "Número da operação de update"),
    "running_optimizations": ("Qdrant: otimizador", "Otimizações em andamento"),
    "update_queue_deferred_points": ("Qdrant: otimizador", "Pontos adiados na fila"),
    "storage_disk_mb": ("Qdrant: coleção e segmentos", "Disco do storage (MB)"),
    "proc_threads": ("Processo do Qdrant", "Threads (telemetria)"),
    "proc_open_fds": ("Processo do Qdrant", "Descritores abertos (telemetria)"),
    "proc_open_mmaps": ("Processo do Qdrant", "Mapeamentos abertos (telemetria)"),
    "proc_minor_page_faults": ("Processo do Qdrant", "Page faults menores (telemetria)"),
    "proc_major_page_faults": ("Processo do Qdrant", "Page faults maiores (telemetria)"),
    "proc_cpu_cores_used": ("Processo do Qdrant", "Núcleos de CPU em uso (telemetria)"),
    "qdrant_rss_mb": ("Processo do Qdrant", "RSS do servidor (MB)"),
    "qdrant_vms_mb": ("Processo do Qdrant", "Memória virtual do servidor (MB)"),
    "qdrant_threads": ("Processo do Qdrant", "Threads do servidor"),
    "qdrant_open_files": ("Processo do Qdrant", "Arquivos abertos do servidor"),
    "qdrant_mmaps": ("Processo do Qdrant", "Mapeamentos de memória do servidor"),
    "qdrant_minflt": ("Processo do Qdrant", "Page faults menores (acumulado)"),
    "qdrant_majflt": ("Processo do Qdrant", "Page faults maiores (acumulado)"),
    "qdrant_cpu_s": ("Processo do Qdrant", "CPU do servidor (s, acumulado)"),
    "telemetry_error": ("Host e cliente", "Erro na telemetria"),
}
Q_PREFIX = [("opt_", "Qdrant: otimizador"), ("jemalloc_", "Memória do jemalloc"),
            ("hw_", "Processo do Qdrant"), ("seg_", "Qdrant: coleção e segmentos")]

GROUP_ORDER = ["Tempo e carga", "Qualidade de busca", "Alcançabilidade", "Latência", "Weaviate",
               "Qdrant: coleção e segmentos", "Qdrant: otimizador",
               "Memória do Go", "Memória do jemalloc", "Processo do Weaviate", "Processo do Qdrant",
               "Host e cliente", "Container (sessão inteira no modo binário)"]

# métricas da figura de comparação (coluna, título curto), por motor
KEY = [
    ("proc_resident_mb", "Memória residente (MB)"),
    ("go_heap_inuse_mb", "Heap do Go em uso (MB)"),
    ("go_sys_mb", "Memória obtida do SO pelo Go (MB)"),
    ("w_vector_index_size", "Capacidade do índice (milhões)"),
    ("storage_disk_mb", "Disco (MB)"),
    ("lat_p99_ms", "Latência p99 (ms)"),
    ("recall_at_10", "recall@10"),
    ("unreach_ever", "Já inalcançáveis alguma vez"),
]
Q_KEY = [
    ("qdrant_rss_mb", "Memória residente (MB)"),
    ("jemalloc_active_mb", "jemalloc em uso (MB)"),
    ("qdrant_mmaps", "Mapeamentos de memória"),
    ("seg_deleted_vectors", "Vetores deletados pendentes"),
    ("storage_disk_mb", "Disco (GB)"),
    ("lat_p99_ms", "Latência p99 (ms)"),
    ("recall_at_10", "recall@10"),
    ("unreach_ever", "Já inalcançáveis alguma vez"),
]
SCALE = {"w_vector_index_size": 1e6}           # Weaviate: posições -> milhões
Q_SCALE = {"storage_disk_mb": 1e3}             # Qdrant: MB -> GB (chega a ~80 GB)


def is_qdrant(cond: str) -> bool:
    return cond.startswith("q_")


def describe(col: str, cond: str = "") -> tuple[str, str]:
    if is_qdrant(cond):
        if col in Q_DESC:
            return Q_DESC[col]
        for prefix, group in Q_PREFIX:
            if col.startswith(prefix):
                return group, col.removeprefix(prefix).replace("_", " ")
    if col in DESC:
        return DESC[col]
    if col.startswith("container_"):
        return GROUP_ORDER[-1], col.removeprefix("container_").replace("_", " ")
    return "Host e cliente", col


def load(run: str, cond: str) -> pd.DataFrame:
    d = pd.read_csv(Path(config.OUTPUT_ROOT) / run / cond / "iterations.csv", low_memory=False)
    d["_h"] = (d.ts_start_epoch - d.ts_start_epoch.iloc[0]) / 3600
    return d


def status(s: pd.Series) -> str:
    v = pd.to_numeric(s, errors="coerce")
    if v.notna().sum() == 0:
        return "vazia"
    return "constante" if v.nunique() <= 1 else "dados"


def style(ax, hmax):
    ax.set_facecolor(SURF)
    ax.grid(color=GRID, lw=0.6)
    ax.set_xlim(0, hmax)
    ax.set_xlabel("horas")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)


def plot_group(d, cond, run, group, cols, out):
    ncol = min(4, len(cols))
    nrow = -(-len(cols) // ncol)
    fig, axes = plt.subplots(nrow, ncol, figsize=(4.3 * ncol, 2.9 * nrow + 0.9),
                             facecolor=SURF, squeeze=False)
    for ax in axes.flat[len(cols):]:
        ax.set_visible(False)
    hmax = max(d._h.iloc[-1], 0.1)
    for ax, c in zip(axes.flat, cols):
        style(ax, hmax)
        ax.set_title(f"{describe(c, cond)[1]}\n{c}", fontsize=9, loc="left", color=INK)
        s = pd.to_numeric(d[c], errors="coerce")
        st = status(s)
        if st == "vazia":
            ax.text(0.5, 0.5, "sem dados\n(não se aplica a este cenário)", ha="center",
                    va="center", transform=ax.transAxes, color=INK2)
            ax.set_yticks([])
            continue
        m = s.notna()
        ax.plot(d._h[m], s[m], color=RAW, lw=0.6, rasterized=True)
        hourly = s.groupby(d._h.astype(int)).mean()
        ax.plot(hourly.index + 0.5, hourly.values, color=MEAN, lw=2)
        ax.ticklabel_format(axis="y", useOffset=False)
        if st == "constante":
            ax.text(0.98, 0.9, f"constante = {s.dropna().iloc[0]:g}", ha="right",
                    transform=ax.transAxes, color=INK2, fontsize=8)
    fig.suptitle(f"{cond} · {run} · {group}", x=0.01, ha="left", fontsize=13,
                 fontweight="bold", color=INK)
    fig.legend([Line2D([], [], color=RAW, lw=2), Line2D([], [], color=MEAN, lw=2)],
               ["valor por iteração", "média por hora"], loc="upper right", ncol=2, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.97 if nrow > 1 else 0.9), h_pad=1.6)
    fig.savefig(out, dpi=120, facecolor=SURF)
    plt.close(fig)


def plot_comparison(runs, run, out):
    fig, axes = plt.subplots(2, 4, figsize=(18, 8.2), facecolor=SURF)
    hmax = max(d._h.iloc[-1] for d in runs.values())
    q = all(is_qdrant(c) for c in runs)
    key, scale = (Q_KEY, Q_SCALE) if q else (KEY, SCALE)
    for ax, (c, title) in zip(axes.flat, key):
        style(ax, hmax)
        ax.set_title(title, fontsize=11, loc="left", color=INK)
        for cond, d in runs.items():
            if c not in d:
                continue
            s = pd.to_numeric(d[c], errors="coerce")
            if c in scale:
                s = s / scale[c]
            hourly = s.groupby(d._h.astype(int)).mean()
            ax.plot(hourly.index + 0.5, hourly.values, color=COND_COLOR.get(cond, INK2), lw=2,
                    marker="o", ms=3.5, label=cond)
            last = hourly.dropna()
            if len(last):
                ax.annotate(f"{last.iloc[-1]:.4g}", (last.index[-1] + 0.5, last.iloc[-1]),
                            xytext=(4, 0), textcoords="offset points", va="center",
                            fontsize=8, color=INK2)
        if c == "recall_at_10":
            ax.set_ylim(0.99, 1.001)
        ax.ticklabel_format(axis="y", useOffset=False)
    churn = ", ".join(c for c in runs if not c.endswith("_control"))
    control = ", ".join(c for c in runs if c.endswith("_control"))
    fig.suptitle(f"{run}: churn ({churn}) × controle sem churn ({control}) — médias por hora",
                 x=0.01, ha="left", fontsize=14, fontweight="bold", color=INK)
    handles = [Line2D([], [], color=COND_COLOR[c], lw=2, marker="o", ms=4) for c in runs if c in COND_COLOR]
    fig.legend(handles, [c for c in runs if c in COND_COLOR], loc="upper right", ncol=len(handles),
               frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.94), h_pad=2)
    fig.savefig(out, dpi=140, facecolor=SURF)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-name", required=True)
    ap.add_argument("--conditions", nargs="+", default=["w_default", "w_control"])
    a = ap.parse_args()
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": GRID, "text.color": INK,
                         "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})
    base = Path(config.OUTPUT_ROOT) / a.run_name / "graficos"
    runs = {c: load(a.run_name, c) for c in a.conditions
            if (Path(config.OUTPUT_ROOT) / a.run_name / c / "iterations.csv").exists()}
    index = {}
    for cond, d in runs.items():
        cols = [c for c in d.columns if c not in SKIP and not c.startswith("_")
                and not c.endswith("_iso") and c not in ("phase", "engine", "condition")]
        groups: dict[str, list[str]] = {}
        for c in cols:
            g, desc = describe(c, cond)
            groups.setdefault(g, []).append(c)
            index.setdefault(c, {"coluna": c, "grupo": g, "descricao": desc})[cond] = status(d[c])
        (base / cond).mkdir(parents=True, exist_ok=True)
        for i, g in enumerate([g for g in GROUP_ORDER if g in groups], 1):
            slug = g.split(" (")[0].lower().replace(":", "").replace(" ", "_").replace("ç", "c").replace("ã", "a") \
                .replace("ó", "o").replace("ê", "e")
            out = base / cond / f"{i:02d}_{slug}.png"
            plot_group(d, cond, a.run_name, g, groups[g], out)
            print(out, f"({len(groups[g])} colunas)")
    pd.DataFrame(index.values()).to_csv(base / "indice_colunas.csv", index=False)
    plot_comparison(runs, a.run_name, base / "comparacao_principais.png")
    print(base / "indice_colunas.csv")
    print(base / "comparacao_principais.png")


if __name__ == "__main__":
    main()
