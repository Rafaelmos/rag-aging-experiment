"""
Configuração central do experimento de software aging em RAG (v6).

MUDANÇA PRINCIPAL DO v6 — CENÁRIOS EXPLÍCITOS (C0..C3)
------------------------------------------------------
Os modos `control` / `artificial` / `natural` do v5 foram substituídos por
quatro cenários com função científica explícita (ver scenarios.py):

    C0 — idle          sem consultas, sem atualizações
    C1 — stable        consultas fixas, sem atualizações
    C2 — steady_churn  consultas fixas + churn REGULAR   (k docs por ciclo)
    C3 — bursty_churn  consultas fixas + churn EM RAJADA (mesma média que C2)

Os nomes antigos continuam aceitos como aliases (com aviso), para não quebrar
scripts existentes — mas note que C3 NÃO é o antigo `natural`: a política de
churn foi reescrita para controlar o volume total (ver NOTA abaixo).

NOTA — por que C3 precisou ser reescrito, e não só renomeado:
Nas execuções de 6h do v5, o modo `natural` acabou executando 29,4% MAIS
churn total que o `artificial` (124.244 vs 95.990 itens) e acumulou 90,5%
mais gap. Ou seja, a diferença observada entre os dois modos não podia ser
atribuída à *forma temporal* do churn, porque o *volume total* também diferia
— um confundidor. No v6, C3 usa uma sequência de lotes cuja MÉDIA é igual ao
k constante de C2 (validada em tempo de execução), de modo que os dois
cenários diferem apenas pela distribuição temporal das atualizações.
"""
import os

# --- Qdrant ---------------------------------------------------------------
# Host/porta podem vir do ambiente — útil porque o laboratório em Fedora roda
# o Qdrant do experimento em container Podman na porta 6334 (isolado do
# Qdrant pessoal na 6333), enquanto a instalação nativa em Windows usa 6333.
# Exemplo (Fedora/Podman):  export QDRANT_PORT=6334
#
# ATENÇÃO: use o IP literal, não "localhost". Em Windows, resolver o nome
# "localhost" pode disparar uma tentativa de IPv6 antes de cair para IPv4,
# adicionando ~2s fixos em TODA chamada de API — suficiente para mascarar
# completamente qualquer sinal de latência (confirmado empiricamente no v4).
QDRANT_HOST = os.environ.get("QDRANT_HOST", "127.0.0.1")
QDRANT_PORT = int(os.environ.get("QDRANT_PORT", "6333"))
# Timeout do cliente em segundos. O default do qdrant-client é baixo demais
# para operações que competem com o otimizador em background sob churn pesado;
# um timeout isolado não deve derrubar uma execução de horas (ver resilience.py).
QDRANT_CLIENT_TIMEOUT_SECONDS = int(os.environ.get("QDRANT_CLIENT_TIMEOUT", "30"))
COLLECTION_NAME = os.environ.get("QDRANT_COLLECTION", "rag_aging_experiment")

# Diretório de storage do Qdrant, usado só para medir uso de disco.
# Fedora/Podman:  export QDRANT_STORAGE_DIR="$HOME/servicos/qdrant-aging/storage"
QDRANT_STORAGE_DIR = os.environ.get("QDRANT_STORAGE_DIR", "./qdrant-bin/storage")

# --- Embedding ------------------------------------------------------------
# Faz parte das condições do experimento — não trocar por um modelo "melhor"
# no meio de uma campanha de execuções sem registrar isso como nova condição.
EMBEDDING_DIM = 384
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

# --- Chunking dos PDFs ----------------------------------------------------
CHUNK_SIZE_WORDS = 350      # tamanho alvo de cada chunk, em palavras
CHUNK_OVERLAP_WORDS = 50    # sobreposição entre chunks consecutivos

# --- Thresholds do HNSW/otimizador (override) -----------------------------
# Por padrão o Qdrant só indexa via HNSW quando o volume de vetores passa de
# um limiar medido em KB (na prática, dezenas de milhares de vetores de 384
# dim). Setando baixo aqui, forçamos indexação HNSW real desde o início,
# independente da escala do corpus.
# ATENÇÃO: indexing_threshold=0 NÃO significa "sempre indexa" — o Qdrant trata
# 0 como sentinela de "desligado" e o índice nunca é construído. O valor mínimo
# que realmente força indexação imediata é 1. Testado empiricamente.
FORCE_HNSW_INDEXING_THRESHOLD = 1    # optimizers_config.indexing_threshold
FORCE_HNSW_FULL_SCAN_THRESHOLD = 10  # hnsw_config.full_scan_threshold (mínimo da API é 10)

# Política de "limpeza" do otimizador (equivalente operacional de
# rejuvenescimento). Aumentar esses valores atrasa a limpeza e deve acentuar o
# acúmulo — é a variável independente natural para uma futura condição
# "com" vs. "sem" rejuvenescimento.
OPTIMIZER_DELETED_THRESHOLD = 0.2          # fração de deletados que dispara merge/vacuum
OPTIMIZER_VACUUM_MIN_VECTOR_NUMBER = 1000  # nº mínimo de vetores deletados para vacuum

# --- Corpus, partição e reservatório --------------------------------------
PDF_DIR = "./data/pdfs"
RESERVOIR_FILE = "./data/reservoir.pkl"

# Fração dos ARTIGOS (não dos chunks) mantida fora do índice inicial, servindo
# de fonte real para o churn. O reservatório roda em ciclo fechado: o artigo
# que sai do índice volta para ele e pode ser readmitido depois — por isso não
# precisa ser grande para sustentar uma execução de 24h.
RESERVOIR_FRACTION = 0.2

# Fração dos ARTIGOS marcada como sentinela: indexados, nunca tocados pelo
# churn, usados no teste de auto-alcançabilidade (proxy comportamental do
# "unreachable points phenomenon" de Xiao et al. — ver collector.py).
SENTINEL_FRACTION = 0.1

# Seed fixa SÓ para o sorteio da partição sentinela/reservatório/ativos.
# Garante que C0..C3 partam da MESMA partição entre execuções de
# `ingest.py --recreate`, isolando o churn como única diferença entre
# cenários. Não afeta as escolhas de churn em si (ver CHURN_RANDOM_SEED).
PARTITION_RANDOM_SEED = 42

# --- Saídas ---------------------------------------------------------------
METRICS_CSV = "./data/metrics_timeseries.csv"
QUERY_LATENCY_CSV = "./data/query_latency.csv"
RUN_METADATA_DIR = "./data/run_metadata"

# --- Conjunto de consultas ------------------------------------------------
# Consultas reais do domínio do corpus (software aging / rejuvenation), em
# inglês, usadas TANTO pelo workload (latência) QUANTO pelo collector (recall).
# No v5 ambos usavam texto sintético aleatório de 13 palavras em português
# contra um corpus de artigos científicos em inglês — as consultas não tinham
# relação semântica com o índice, o que tornava o recall@k trivialmente
# saturado em 1,0 e insensível a degradação.
QUERY_SET_FILE = "./data/queries.json"
QUERY_BATCH_SIZE = 5     # nº de consultas disparadas por ciclo do workload
RECALL_QUERY_COUNT = 20  # nº de consultas usadas em cada checagem de recall

# --- Churn (unidade: DOCUMENTOS/artigos, não chunks) ----------------------
# Cada artigo tem em média ~28 chunks no corpus atual (6996 chunks / 246
# artigos), então 1 documento por ciclo já é um volume substancial de vetores.
CHURN_DOCS_PER_CYCLE = 1   # k de C2 (steady) e MÉDIA-ALVO de C3 (bursty)
CYCLE_INTERVAL_SECONDS = 2.0

# Sequência de lotes de C3 (bursty), repetida ciclicamente. A média DEVE ser
# igual a CHURN_DOCS_PER_CYCLE para que C2 e C3 tenham o mesmo volume total de
# churn e difiram apenas na distribuição temporal — scenarios.py valida isso
# na inicialização e recusa rodar se não bater.
# Padrão abaixo: 10 ciclos, média 1,0, com rajadas de até 4 docs e períodos
# ociosos — perfil claramente "em rajada" contra o fluxo constante de C2.
CHURN_BURST_PATTERN = [0, 0, 3, 0, 0, 1, 0, 4, 0, 2]

# Seed das escolhas de churn (quais artigos entram/saem). Fixar dá
# reprodutibilidade; use None para aleatoriedade livre entre réplicas.
CHURN_RANDOM_SEED = 1234

# --- Coletor --------------------------------------------------------------
COLLECTOR_POLL_INTERVAL_SECONDS = 5.0
RECALL_CHECK_EVERY_N_POLLS = 3   # a cada N polls, mede recall@k (exato vs. aproximado)
RECALL_K = 10
SENTINEL_CHECK_EVERY_N_POLLS = 3
SENTINEL_CHECK_SAMPLE_SIZE = 30
# Varredura de disco roda menos vezes que o poll principal: no Windows ela
# colidiu com o otimizador renomeando arquivos de segmento, gerando centenas
# de erros "Acesso negado" (os error 5) e inflando storage_disk_mb no fim de
# uma execução de 6h. 12 polls * 5s = ~60s por padrão.
STORAGE_CHECK_EVERY_N_POLLS = 12
