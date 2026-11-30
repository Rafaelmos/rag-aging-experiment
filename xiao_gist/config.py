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
# XG_DATASET escolhe o conjunto: "gist" (o do artigo) ou "pdfs" (o corpus
# do v6, gerado por prepare_pdf_dataset.py). As variáveis abaixo podem
# sobrescrever pasta e nomes de arquivo individualmente.
DATASET = _env("XG_DATASET", "gist")
_DS_DEFAULTS = {
    "gist": ("./data/datasets/gist", "gist_base.fvecs", "gist_query.fvecs", "gist_groundtruth.ivecs"),
    "pdfs": ("./data/datasets/pdfs", "pdfs_base.fvecs", "pdfs_query.fvecs", "pdfs_groundtruth.ivecs"),
}
if DATASET not in _DS_DEFAULTS:
    raise ValueError(f"XG_DATASET inválido: {DATASET!r} (use gist ou pdfs)")
DATASET_DIR = _env("XG_DATASET_DIR", _DS_DEFAULTS[DATASET][0])
BASE_FILE = _env("XG_BASE_FILE", _DS_DEFAULTS[DATASET][1])
QUERY_FILE = _env("XG_QUERY_FILE", _DS_DEFAULTS[DATASET][2])
GROUNDTRUTH_FILE = _env("XG_GROUNDTRUTH_FILE", _DS_DEFAULTS[DATASET][3])
# Usar só os primeiros N vetores (smoke test). 0 = dataset inteiro.
# Com N < 1.000.000 a verdade exata é recalculada por força bruta.
N_BASE = _env("XG_N_BASE", 0, int)
N_QUERIES = _env("XG_N_QUERIES", 0, int)   # 0 = todas (1.000 no GIST)

# --- Perfil de configuração do índice --------------------------------------
# XG_PROFILE escolhe de onde vêm os parâmetros do índice e da busca:
#   "xiao"   (padrão deste código): os valores de Xiao et al., iguais nos três
#            motores (M = 32, ef_construction = 600, ef = 800, L2) e o limiar de
#            indexação do Qdrant em 1 KB. É a configuração da 1ª campanha.
#   "padrao" : nenhum desses parâmetros é enviado; cada motor usa o próprio
#            padrão (Weaviate: M 32, ef_construction 128, ef dinâmico;
#            Qdrant: m 16, ef_construct 100, limiar 10.000 KB, hnsw_ef = ef_construct;
#            hnswlib: M 16, ef_construction 200, ef 10). A distância passa a
#            ser cosseno, o padrão do Weaviate; Qdrant e hnswlib não têm padrão.
# Qualquer parâmetro pode ser fixado à parte pela própria variável (por
# exemplo XG_INDEXING_THRESHOLD_KB=1 com XG_PROFILE=padrao). O perfil e os
# valores efetivos ficam no run_metadata.json de cada rodada.
PROFILE = _env("XG_PROFILE", "xiao")
if PROFILE not in ("xiao", "padrao"):
    raise ValueError(f"XG_PROFILE inválido: {PROFILE!r} (use xiao ou padrao)")
_XIAO = PROFILE == "xiao"

# --- Índice HNSW -----------------------------------------------------------
# None = não enviar o parâmetro (vale o padrão do motor).
# [Xiao] GIST: M = 32, ef_construction = 600.
HNSW_M = _env("XG_HNSW_M", 32 if _XIAO else None, int)
HNSW_EF_CONSTRUCT = _env("XG_HNSW_EF_CONSTRUCT", 600 if _XIAO else None, int)
# Mínimo aceito pela API (KB). Evita que o Qdrant troque HNSW por varredura
# exata em segmentos pequenos, o que mascararia pontos inalcançáveis.
HNSW_FULL_SCAN_THRESHOLD_KB = _env("XG_HNSW_FULL_SCAN_THRESHOLD_KB", 10 if _XIAO else None, int)
# [Xiao] distância L2 (hnswlib::L2Space). "l2" (Qdrant: Euclid; Weaviate:
# l2-squared) ou "cosine". Com os vetores normalizados do corpus, as duas
# ordenam os vizinhos igual, então a verdade exata (L2) vale para ambas.
DISTANCE_METRIC = _env("XG_DISTANCE", "l2" if _XIAO else "cosine")
if DISTANCE_METRIC not in ("l2", "cosine"):
    raise ValueError(f"XG_DISTANCE inválido: {DISTANCE_METRIC!r} (use l2 ou cosine)")
DISTANCE = "Euclid" if DISTANCE_METRIC == "l2" else "Cosine"
# Limiar (KB) para um segmento ganhar índice HNSW. 1 KB = indexa quase tudo,
# como no hnswlib, onde todo ponto está no grafo. O padrão do Qdrant é
# 10.000 KB (~2.600 vetores de 960 d ficariam fora do grafo, achados por
# força bruta e, portanto, nunca inalcançáveis). No corpus de PDFs (~10,5 MB
# em vários segmentos), o padrão deixa o Qdrant sem grafo HNSW nenhum.
INDEXING_THRESHOLD_KB = _env("XG_INDEXING_THRESHOLD_KB", 1 if _XIAO else None, int)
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
# None (perfil padrao) = ef padrão de cada motor na busca. A escada de ef e a
# busca exaustiva de alcançabilidade continuam com ef explícito (são medição).
SEARCH_EF = _env("XG_SEARCH_EF", 800 if _XIAO else None, int)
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
# 1 = mede recall, tempo médio e latências com as consultas UMA A UMA, num só
# laço, como o run_weaviate.py. Use nas comparações com o Weaviate (run_q24.sh);
# 0 = recall em lote (query_batch_points) + amostra de latência (padrão do v7).
SEQUENTIAL_QUERIES = _env("XG_SEQUENTIAL_QUERIES", False, bool)
QUERY_BATCH = _env("XG_QUERY_BATCH", 100, int)
# Salvar o conjunto completo de ids inalcançáveis a cada N iterações.
SAVE_UNREACHABLE_EVERY = _env("XG_SAVE_UNREACHABLE_EVERY", 50, int)

# --- Saída -----------------------------------------------------------------
# Raiz dos resultados: a 1ª campanha (xiao) fica em data/xiao_gist; a 2ª
# (padrao) em results/. XG_OUTPUT_ROOT sobrescreve.
OUTPUT_ROOT = _env("XG_OUTPUT_ROOT", "./data/xiao_gist" if _XIAO else "./results")


def check_profile(out_dir: str) -> None:
    """Impede misturar perfis na mesma pasta de rodada.

    Se out_dir já tem um run_metadata.json de outro perfil (os da 1ª campanha
    não registravam perfil e contam como "xiao"), para antes de qualquer
    arquivo ser apagado ou sobrescrito. Use outro --run-name/NAME."""
    import json
    path = os.path.join(out_dir, "run_metadata.json")
    if not os.path.exists(path):
        return
    try:
        with open(path) as f:
            old = json.load(f)
    except (OSError, ValueError):
        return
    prev = old.get("profile") or (old.get("params") or {}).get("PROFILE") or "xiao"
    if prev != PROFILE:
        raise SystemExit(f"[config] {out_dir} é de uma rodada com XG_PROFILE={prev}, e esta usa "
                         f"XG_PROFILE={PROFILE}. Use outro nome de rodada (ex.: sufixo 'def').")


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


# Condições equivalentes ao experimento principal do Weaviate (w_default ×
# w_control, 24 h, run_24h.sh): o Qdrant como vem (otimizador padrão) e SEM
# esperar o otimizador antes de medir, porque o w_default também não espera a
# limpeza de tombstones. Esperar o otimizador seria o análogo do w_cleanup.
CONDITIONS["q_default"] = {
    "optimizers": {"deleted_threshold": 0.2, "vacuum_min_vector_number": 1000},
    "server_env": {},
    "wait_optimizer": False,
}
# Controle (equivalente ao w_control): mesmo Qdrant e mesmas medições, sem
# deletar nem reinserir nada.
CONDITIONS["q_control"] = {
    "optimizers": {"deleted_threshold": 0.2, "vacuum_min_vector_number": 1000},
    "server_env": {},
    "wait_optimizer": False,
    "no_churn": True,
}
# SUPORTE (experimento 10): igual ao q_default, mas com o limiar de indexação
# PADRÃO do Qdrant (10.000 KB). Neste corpus, o Qdrant provavelmente não
# constrói grafo HNSW nenhum e faz só busca exata; serve para conferir por que
# o limiar é forçado a 1 KB nos outros cenários.
CONDITIONS["q_default_thr10k"] = {
    "optimizers": {"deleted_threshold": 0.2, "vacuum_min_vector_number": 1000},
    "server_env": {},
    "wait_optimizer": False,
    "indexing_threshold_kb": 10000,
}


# --- Weaviate (v8) ---------------------------------------------------------
# O Weaviate mantém UM grafo HNSW por shard, insere direto nele (um nó novo
# por objeto; ids internos nunca são reaproveitados), percorre nós deletados
# na busca sem devolvê-los (como o hnswlib) e, periodicamente, remove os nós
# deletados reconectando os vizinhos no próprio grafo (tombstone cleanup,
# adapters/repos/db/vector/hnsw/delete.go). Não há reconstrução de grafo.
WEAVIATE_HOST = _env("WEAVIATE_HOST", "127.0.0.1")
WEAVIATE_HTTP_PORT = _env("WEAVIATE_PORT", 8080, int)
WEAVIATE_GRPC_PORT = _env("WEAVIATE_GRPC_PORT", 50051, int)
WEAVIATE_METRICS_PORT = _env("WEAVIATE_METRICS_PORT", 2112, int)
WEAVIATE_COLLECTION = _env("XG_WEAVIATE_COLLECTION", "XiaoGist")
WEAVIATE_STORAGE_DIR = _env("WEAVIATE_STORAGE_DIR", "")
WEAVIATE_BATCH = _env("XG_WEAVIATE_BATCH", 500, int)
# Tempo máximo esperando a limpeza zerar os tombstones (condição w_cleanup).
WEAVIATE_CLEANUP_TIMEOUT_S = _env("XG_WEAVIATE_CLEANUP_TIMEOUT_S", 3600, int)

WEAVIATE_CONDITIONS = {
    # Limpeza a cada 1 s e espera até os tombstones zerarem antes de medir:
    # cada iteração termina com o grafo reparado pelo próprio Weaviate. É a
    # condição mais próxima do Xiao (reparo local, sem reconstrução) e a
    # comparável, iteração a iteração, com o Qdrant `default`.
    "w_cleanup": {"cleanup_interval_seconds": 1, "wait_cleanup": True},
    # Padrão do Weaviate (limpeza a cada 300 s), sem esperar: mede o sistema
    # como ele roda em produção. O resultado depende do ritmo das iterações.
    "w_default": {"cleanup_interval_seconds": 300, "wait_cleanup": False},
    # Limpeza praticamente desligada (intervalo de ~3 anos): tombstones se
    # acumulam no grafo. Análogo ao `frozen` do Qdrant, mas aqui os pontos
    # reinseridos continuam entrando no grafo.
    "w_no_cleanup": {"cleanup_interval_seconds": 100_000_000, "wait_cleanup": False},
    # Controle (equivalente ao C1 do v6): Weaviate padrão, mesmas medições e
    # mesmo número de iterações, mas SEM deletar nem reinserir nada. Separa o
    # efeito do churn do efeito de só manter o processo rodando e respondendo
    # consultas (GC do Go, caches, compactação). Compare com w_default.
    "w_control": {"cleanup_interval_seconds": 300, "wait_cleanup": False, "no_churn": True},
}
