"""
Parâmetros do experimento v7 (Xiao et al. 2024 no Qdrant, dataset GIST1M).

Todos os valores marcados com [Xiao] foram tirados do artigo
(arXiv:2407.07871v2, §III-B e §V) ou do código público dos autores
(github.com/xwt1/MN-RU, src/unreachable_points_phenomenon/
unreachable_points_phenomenon_extream.cpp). Os demais são decisões deste
experimento e estão justificadas ao lado.

Qualquer valor pode ser sobrescrito por variável de ambiente com o mesmo nome
(ex.: XG_ITERATIONS=50) ou pela linha de comando de run.py.
"""
import os


def _env(name, default, cast=str):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    if cast is bool:
        return raw.strip().lower() in ("1", "true", "yes", "sim")
    return cast(raw)


# --- Qdrant ----------------------------------------------------------------
QDRANT_HOST = _env("QDRANT_HOST", "127.0.0.1")
QDRANT_HTTP_PORT = _env("QDRANT_PORT", 6333, int)       # REST: telemetria e coleção
QDRANT_GRPC_PORT = _env("QDRANT_GRPC_PORT", 6334, int)  # gRPC: carga e buscas (vetores 960 d)
QDRANT_TIMEOUT_S = _env("XG_QDRANT_TIMEOUT_S", 600, int)
QDRANT_STORAGE_DIR = _env("QDRANT_STORAGE_DIR", "")      # para medir disco com du
QDRANT_CONTAINER_NAME = _env("XG_CONTAINER_NAME", "qdrant-xiao")
COLLECTION = _env("XG_COLLECTION", "xiao_gist")

# --- Dataset ---------------------------------------------------------------
# [Xiao] GIST1M: 1.000.000 vetores, 960 dimensões, 1.000 consultas.
# Fonte: corpus TEXMEX (ftp://ftp.irisa.fr/local/texmex/corpus/gist.tar.gz),
# a mesma usada pelo script shell/downloadDatasets.sh do MN-RU.
DATASET_DIR = _env("XG_DATASET_DIR", "./data/datasets/gist")
BASE_FILE = _env("XG_BASE_FILE", "gist_base.fvecs")
QUERY_FILE = _env("XG_QUERY_FILE", "gist_query.fvecs")
GROUNDTRUTH_FILE = _env("XG_GROUNDTRUTH_FILE", "gist_groundtruth.ivecs")
# Usar só os primeiros N vetores (smoke test). 0 = dataset inteiro.
# Com N < 1.000.000 a verdade exata é recalculada por força bruta.
N_BASE = _env("XG_N_BASE", 0, int)
N_QUERIES = _env("XG_N_QUERIES", 0, int)   # 0 = todas (1.000 no GIST)

# --- Índice HNSW -----------------------------------------------------------
# [Xiao] GIST: M = 32, ef_construction = 600.
HNSW_M = _env("XG_HNSW_M", 32, int)
HNSW_EF_CONSTRUCT = _env("XG_HNSW_EF_CONSTRUCT", 600, int)
# Mínimo aceito pela API (KB). Evita que o Qdrant troque HNSW por varredura
# exata em segmentos pequenos, o que mascararia pontos inalcançáveis.
HNSW_FULL_SCAN_THRESHOLD_KB = 10
# [Xiao] distância L2 (hnswlib::L2Space).
DISTANCE = "Euclid"
# Limiar (KB) para um segmento ganhar índice HNSW. 1 KB = indexa quase tudo,
# como no hnswlib, onde todo ponto está no grafo. O padrão do Qdrant é
# 10.000 KB (~2.600 vetores de 960 d ficariam fora do grafo, achados por
# força bruta e, portanto, nunca inalcançáveis).
INDEXING_THRESHOLD_KB = _env("XG_INDEXING_THRESHOLD_KB", 1, int)
# Número alvo de segmentos. 0 = automático (o Qdrant escolhe pelo nº de CPUs),
# o que muda de máquina para máquina. Fixe um valor para comparar máquinas;
# o número efetivo fica registrado em seg_total a cada iteração.
DEFAULT_SEGMENT_NUMBER = _env("XG_DEFAULT_SEGMENT_NUMBER", 0, int)

# --- Protocolo de iterações ------------------------------------------------
# [Xiao] demonstração do fenômeno: a cada iteração, 5 % dos pontos são
# deletados e reinseridos com o mesmo vetor; só são escolhidos pontos que
# ainda eram alcançáveis na medição anterior. O artigo cita 3.000 iterações;
# o código "extream" usa 6.000. Aqui: 5.000 (decisão do projeto).
ITERATIONS = _env("XG_ITERATIONS", 5000, int)
DELETE_FRACTION = _env("XG_DELETE_FRACTION", 0.05, float)
# [Xiao] o rótulo reinserido alterna entre i e i+N (index_map no código).
# "alternate" reproduz isso; "same" reinsere com o mesmo id.
ID_MODE = _env("XG_ID_MODE", "alternate")
RANDOM_SEED = _env("XG_SEED", 42, int)
# Lotes das chamadas à API (não muda o protocolo, só o tamanho dos pedidos).
UPSERT_BATCH = _env("XG_UPSERT_BATCH", 1000, int)
DELETE_BATCH = _env("XG_DELETE_BATCH", 10000, int)
# Esperar o otimizador terminar (status green) antes de medir. O hnswlib
# insere direto no grafo; no Qdrant os pontos novos ficam num segmento
# não indexado até o otimizador rodar. Medir com o otimizador ocioso compara
# estados equivalentes. O tempo de espera é registrado (custo de manutenção).
WAIT_OPTIMIZER = _env("XG_WAIT_OPTIMIZER", True, bool)
WAIT_OPTIMIZER_TIMEOUT_S = _env("XG_WAIT_OPTIMIZER_TIMEOUT_S", 3600, int)

# --- Medições --------------------------------------------------------------
# [Xiao] recall@100 com ef = 800 sobre todas as consultas.
RECALL_K = _env("XG_RECALL_K", 100, int)
SEARCH_EF = _env("XG_SEARCH_EF", 800, int)
# [Xiao] inalcançáveis = N − pontos devolvidos por uma busca exaustiva
# (ef = k = 1.000.000) a partir da primeira consulta. Aqui também se usa a
# união das primeiras REACH_QUERIES consultas, para robustez.
REACH_QUERIES = _env("XG_REACH_QUERIES", 5, int)
REACH_EVERY = _env("XG_REACH_EVERY", 1, int)
# [Xiao §V-E] recall com o dataset inteiro como consulta e K = 1 (Fig. 10/11).
# Caro (N buscas): amostra a cada iteração + varredura completa periódica.
SELF_SAMPLE = _env("XG_SELF_SAMPLE", 2000, int)
SELF_SAMPLE_EVERY = _env("XG_SELF_SAMPLE_EVERY", 10, int)
SELF_FULL_EVERY = _env("XG_SELF_FULL_EVERY", 500, int)
# [Xiao Fig. 10/11] curva recall × tempo de consulta variando ef.
EF_LADDER = [int(x) for x in _env("XG_EF_LADDER", "50,100,200,400,800,1600").split(",")]
EF_LADDER_EVERY = _env("XG_EF_LADDER_EVERY", 100, int)
# Latência individual (p50/p95/p99) numa amostra de consultas.
LATENCY_SAMPLE = _env("XG_LATENCY_SAMPLE", 200, int)
QUERY_BATCH = _env("XG_QUERY_BATCH", 100, int)
# Salvar o conjunto completo de ids inalcançáveis a cada N iterações.
SAVE_UNREACHABLE_EVERY = _env("XG_SAVE_UNREACHABLE_EVERY", 50, int)

# --- Saída -----------------------------------------------------------------
OUTPUT_ROOT = _env("XG_OUTPUT_ROOT", "./data/xiao_gist")


# --- Condições do otimizador ----------------------------------------------
# A diferença de mecanismo entre hnswlib e Qdrant (ver README) vira variável
# experimental. Cada condição define a configuração da coleção e o que o
# servidor precisa receber por variável de ambiente (run_conditions.sh).
CONDITIONS = {
    # Qdrant como vem: vacuum quando ≥ 20 % de deletados no segmento;
    # reconstrução incremental do HNSW com "healing" (healing_threshold 0,3).
    "default": {
        "optimizers": {"deleted_threshold": 0.2, "vacuum_min_vector_number": 1000},
        "server_env": {},
    },
    # Sem healing: o grafo antigo não é reaproveitado quando há deleções;
    # o segmento é reindexado do zero a cada otimização.
    "no_healing": {
        "optimizers": {"deleted_threshold": 0.2, "vacuum_min_vector_number": 1000},
        "server_env": {"QDRANT__STORAGE__HNSW_GLOBAL_CONFIG__HEALING_THRESHOLD": "0.0"},
    },
    # Sem vacuum: os deletados ficam nos segmentos indexados. É o análogo mais
    # próximo do markDelete do hnswlib sem compactação. Merges e indexação de
    # segmentos novos continuam acontecendo.
    "no_vacuum": {
        "optimizers": {"deleted_threshold": 1.0, "vacuum_min_vector_number": 1_000_000_000},
        "server_env": {},
    },
    # Sem NENHUMA manutenção: o índice é construído normalmente e, antes da
    # iteração 0, todas as otimizações são desligadas
    # (max_optimization_threads = 0). Os deletados ficam no grafo original,
    # que nunca é reconstruído nem reparado; os pontos reinseridos ficam num
    # segmento plain (busca por força bruta). Testa o efeito das deleções
    # sozinhas sobre o grafo do Qdrant. Só faz sentido enquanto boa parte
    # dos pontos ainda está no grafo: após k iterações, ~0,95^k deles
    # (≈ 36 % em 20 iterações, 8 % em 50). O segmento plain cresce sem
    # limite; rode com N_BASE menor e poucas iterações (ver README).
    "frozen": {
        "optimizers": {"deleted_threshold": 0.2, "vacuum_min_vector_number": 1000},
        "server_env": {},
        "freeze_after_build": True,
        "wait_optimizer": False,
    },
}
