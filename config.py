"""
Configuração central do experimento de software aging em RAG.
Ajuste os valores aqui em vez de espalhar constantes pelo código.
"""

# --- Qdrant ---
# ATENÇÃO: use o IP literal, não "localhost". Em ambientes Windows, resolver o
# nome "localhost" pode disparar uma tentativa de IPv6 antes de cair para IPv4,
# adicionando um atraso fixo (observado: ~2 segundos) em TODA chamada de API —
# suficiente para mascarar completamente qualquer sinal real de latência/aging.
# Confirmado empiricamente: scroll_candidates (que faz N chamadas paginadas)
# mostrou latência ~N vezes a latência de uma query — consistente com overhead
# fixo por chamada, não com processamento real do Qdrant.
QDRANT_HOST = "127.0.0.1"
QDRANT_PORT = 6333
# timeout do cliente em segundos. Default do qdrant-client é baixo demais pra
# operações que competem com o otimizador rodando em background sob churn
# pesado — um timeout aqui não deve derrubar uma execução de horas (ver
# resilience.py, que faz retry antes de desistir de verdade).
QDRANT_CLIENT_TIMEOUT_SECONDS = 30
COLLECTION_NAME = "rag_aging_experiment"

# Dimensão do embedding. all-MiniLM-L6-v2 = 384. Se trocar de modelo, ajuste aqui.
EMBEDDING_DIM = 384
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

# --- Chunking dos PDFs ---
CHUNK_SIZE_WORDS = 350      # tamanho alvo de cada chunk, em palavras
CHUNK_OVERLAP_WORDS = 50    # sobreposição entre chunks consecutivos

# --- Thresholds do HNSW/otimizador (override) ---
# Por padrão o Qdrant só indexa via HNSW quando o volume de vetores passa de um
# limiar medido em KB (na prática, dezenas de milhares de vetores de 384 dim).
# Setando baixo aqui, forçamos indexação HNSW real desde o início, independente
# da escala do corpus — essencial para observar tombstones/segmentos mesmo com
# poucas centenas de documentos.
# ATENÇÃO: indexing_threshold=0 NÃO significa "sempre indexa" — na prática o
# Qdrant trata 0 como sentinela de "desligado" e o índice nunca é construído.
# O valor mínimo que realmente força indexação imediata é 1. Testado empiricamente.
FORCE_HNSW_INDEXING_THRESHOLD = 1    # optimizers_config.indexing_threshold
FORCE_HNSW_FULL_SCAN_THRESHOLD = 10  # hnsw_config.full_scan_threshold (mínimo aceito pela API é 10)

# Política de "limpeza" (equivalente a rejuvenescimento). Deixe None para usar o
# default do Qdrant; ajuste para estudar o efeito de rejuvenescimento periódico.
OPTIMIZER_DELETED_THRESHOLD = 0.2          # fração de pontos deletados que dispara merge/vacuum
OPTIMIZER_VACUUM_MIN_VECTOR_NUMBER = 1000  # nº mínimo de vetores deletados para acionar vacuum

# --- Caminhos ---
PDF_DIR = "./data/pdfs"
METRICS_CSV = "./data/metrics_timeseries.csv"
QUERY_LATENCY_CSV = "./data/query_latency.csv"

# --- Reservatório de documentos (churn realista em nível de artigo) ---
# Em vez de o churn inserir texto sintético (que dilui o corpus real em
# minutos — ver conversa: meia-vida de um chunk real era de ~15-18min no
# desenho anterior), agora ele troca ARTIGOS reais: remove um artigo do corpus
# ativo e insere um artigo do reservatório (embutido no ingest, mas mantido
# fora do índice inicial) — o artigo removido volta pro reservatório e pode
# ser reinserido depois. O corpus permanece 100% real e semântico o
# experimento inteiro, alinhado com o "REMOVE D001, INSERT D001_v2" original.
RESERVOIR_FRACTION = 0.2   # fração dos artigos (não-sentinela) mantida fora do índice inicial
RESERVOIR_FILE = "./data/reservoir.pkl"

# --- Workload (cliente de carga) ---
QUERY_BATCH_SIZE = 5
# ATENÇÃO — unidade mudou: agora é DOCUMENTOS (artigos) por ciclo, não chunks.
# Cada artigo tem em média ~20-30 chunks (ex.: 7002 chunks / 246 artigos ≈ 28),
# então mesmo 1 doc/ciclo já é um volume de churn substancial em nº de chunks.
CHURN_INSERT_PER_CYCLE = 1
CHURN_DELETE_PER_CYCLE = 1
# Amplitude do modo natural: quanto o fator de intensidade pode multiplicar a
# base ao longo da janela de 20 ciclos (ver workload.churn_cycle). Com a base
# de 1 artigo/ciclo, uma amplitude pequena não gera variação visível depois
# do arredondamento — por isso maior que o "0.5" implícito do desenho anterior
# (que fazia sentido quando a base era 5 chunks/ciclo). No pico do ciclo de 20,
# o fator chega a ~1 + AMPLITUDE (ex.: com 4.0, pico ≈ 5x a base).
NATURAL_CHURN_AMPLITUDE = 4.0
CYCLE_INTERVAL_SECONDS = 2.0

# --- Coletor ---
COLLECTOR_POLL_INTERVAL_SECONDS = 5.0
RECALL_CHECK_EVERY_N_POLLS = 3   # a cada N polls, mede recall@k (exato vs. aproximado)
RECALL_K = 10

# --- Teste de auto-alcançabilidade (proxy comportamental de "pontos inalcançáveis") ---
# Baseado no artigo "Enhancing HNSW Index for Real-Time Updates" (Xiao et al.,
# arXiv:2407.07871): pontos existentes podem ficar estruturalmente inalcançáveis
# no grafo HNSW como dano colateral de deleções/inserções em pontos VIZINHOS, não
# necessariamente nos próprios pontos alterados. Pra isolar esse efeito, marcamos
# uma fração do corpus inicial como "sentinela" — nunca são escolhidos para
# deleção pelo workload.py — e testamos periodicamente se cada sentinela ainda
# consegue se auto-encontrar (buscar pelo próprio vetor deveria retornar o
# próprio ponto no top-1, já que a distância a si mesmo é zero).
# ATENÇÃO: isso é um PROXY comportamental, não a métrica estrutural do Xiao et
# al. (que acessa o grafo HNSW diretamente para achar nós com in-degree=0). Não
# temos acesso ao grafo interno do Qdrant — ver nota em collector.py.
SENTINEL_FRACTION = 0.1              # fração do corpus inicial marcada como sentinela
SENTINEL_CHECK_EVERY_N_POLLS = 3     # cadência do teste (mesmo espírito do recall)
SENTINEL_CHECK_SAMPLE_SIZE = 30      # nº de sentinelas testadas por rodada

# Varredura de disco (storage_disk_mb) roda menos vezes que o poll principal —
# ver nota em collector.py sobre a colisão com o otimizador no Windows.
# 12 polls * COLLECTOR_POLL_INTERVAL_SECONDS(5s) = a cada ~60s por padrão.
STORAGE_CHECK_EVERY_N_POLLS = 12
