# Mudanças: v6 (PDFs, 72 h) → v7 (GIST1M, protocolo de Xiao et al.)

Este documento explica o que mudou entre o experimento anterior (v6, descrito
em [`docs/README_v6.md`](docs/README_v6.md)) e o atual (v7, descrito no
[`README.md`](README.md)), e por quê.

## 1. Motivação

A análise da campanha de 72 h (`analysis/agent_review/final_assessment.md`)
não encontrou degradação cumulativa de recall, latência ou alcançabilidade.
A comparação com Xiao et al. (`analysis/agent_review/comparacao_xiao_et_al_2024.md`)
mostrou que os dois trabalhos diferiam em quase tudo que poderia explicar
essa diferença de resultado: escala (≈5,6 mil × 1 milhão de vetores),
dados (texto de PDFs × GIST), carga (artigos por ciclo de 2 s × 5 % por
iteração), eixo (tempo × iterações) e métrica de alcançabilidade (30
sentinelas × busca exaustiva). O v7 elimina essas diferenças e mantém só a
que é objeto de estudo: **o sistema** (Qdrant no lugar do `hnswlib`).

## 2. Comparação lado a lado

| Aspecto | v6 | v7 | Por quê |
|---|---|---|---|
| Dados | 246 PDFs → ≈5,6 mil chunks, 384 d (MiniLM) | GIST1M: 1.000.000 × 960 | mesmo dataset do Xiao; o efeito no GIST é o maior do artigo (≈40 mil inalcançáveis) |
| Consultas | 60 consultas de domínio | 1.000 consultas oficiais do GIST | verdade exata pronta (`gist_groundtruth.ivecs`) |
| Eixo | tempo de relógio (30 min, 24 h, 72 h) | **iterações** (5.000), com timestamp em cada uma | o Xiao mede por iteração; tempo depende do hardware |
| Carga | 1 artigo por ciclo de 2 s (C2) ou rajadas (C3), corpus em rotação com reservatório | 5 % dos pontos por iteração, deletados e reinseridos com o mesmo vetor | regra do Xiao |
| Escolha dos pontos | aleatória entre artigos ativos | aleatória entre pontos **ainda alcançáveis** | código `extream` do Xiao |
| Consultas concorrentes | sim (5 por ciclo, durante o churn) | não: medições com o sistema quieto após cada iteração | o Xiao separa update e busca; evita misturar carga do instrumento |
| Cenários | C0 ocioso, C1 só consultas, C2/C3 churn | `default`, `no_healing`, `no_vacuum` | a variável passa a ser o mecanismo de manutenção do Qdrant (seção 4) |
| HNSW | defaults do Qdrant (M e ef_construct não fixados) | M = 32, ef_construct = 600 | parâmetros do Xiao para o GIST |
| ef de busca | 32 (escada 16/32/128) | 800 (escada 50–1600) | recall@100 com ef = 800, como no código do Xiao |
| Distância | Cosine (MiniLM) | Euclid (L2) | `hnswlib::L2Space` |
| Processos | coletor e workload separados, relógios independentes | um processo, ordem fixa por iteração | elimina o alinhamento por `merge_asof` |
| Transporte | REST | gRPC para carga e busca, REST para telemetria | vetores de 960 floats em JSON custam ~4× mais |
| Retomada | reconstrução do estado pelo `reservoir.pkl` | checkpoint por iteração (`checkpoint.npz`), `--resume` | 5.000 iterações levam dias |

## 3. Métricas

### 3.1 Substituídas

| v6 | v7 | Motivo |
|---|---|---|
| `sentinel_retrieval_failure_rate` (30 sentinelas a cada 60 s) | `unreach_q0`, `unreach_union` (busca exaustiva com ef = limit = N) | é a medida do código do Xiao; cobre todos os pontos, não 30 |
| `recall_at_k` (k = 10, 50 consultas) | `recall_at_1/10/100` (1.000 consultas, verdade exata oficial) | resolução: o v6 tinha recall ≈ 0,997–1,000, quase saturado |
| latência em um único arquivo com query/insert/delete misturados | `query_time_avg_ms`, `lat_p50/p95/p99_ms` (só consultas); `delete_ms_per_point`, `insert_ms_per_point` (separados) | o harness do AutoResearch misturou as operações e gerou uma tendência falsa |
| `indexed_vector_excess` | `seg_deleted_vectors`, `seg_max_deleted_ratio` | o v6 mostrou que as duas séries coincidem; fica a direta |

### 3.2 Corrigidas

| Problema no v6 | Correção no v7 |
|---|---|
| `opt_fail_count` lia `optimizations.fail_count`, campo que não existe na 1.19.1 do Qdrant; o valor (0,89 já no baseline) não tinha interpretação | contagem por `status` de cada entrada do log de otimizações (`opt_new_done`, `opt_new_cancelled`, `opt_new_error`), por tipo (`opt_new_indexing`, `opt_new_merge`, `opt_new_vacuum`) |
| Eventos "novos" do otimizador contados por timestamp; o log do Qdrant é truncado, então eventos podiam se perder ou repetir | eventos novos identificados pelo `uuid` de cada otimização |
| `qdrant_rss_mb` subestima o consumo com mmap | mantido, mas acompanhado de `jemalloc_*` (memória do alocador do próprio Qdrant) e do cgroup |
| Coletor e workload em relógios independentes | uma única sequência por iteração; cada linha tem `ts_start` e `ts_end` |
| Recall saturado e sentinelas sem resolução (30 amostras) | 1.000 consultas, k = 100, escada de ef; auto-busca de 2.000 pontos a cada 10 iterações e do dataset inteiro a cada 500 |
| Os nomes de cenário (`c1_stable`, `c0_idle`) não eram reconhecidos como controle pelo harness `prepare.py` | condições nomeadas explicitamente; a análise (`analyze.py`) compara condições sem inferir papéis |

### 3.3 Novas

- Alcançabilidade com dinâmica: `unreach_new`, `unreach_recovered`,
  `unreach_persistent`, `unreach_ever`, mais os conjuntos de ids salvos.
- Auto-busca K = 1 (`self_*`), como no §V-E do artigo.
- Curva recall × tempo por ef (`ef_ladder.csv`), como nas Fig. 10–11.
- Custo de manutenção: `wait_optimizer_s` e `opt_new_duration_s`.
- Alocador do Qdrant: `jemalloc_allocated/active/resident/retained/metadata_mb`.
- Processo pelo endpoint `/metrics`: `proc_threads`, `proc_open_fds`,
  `proc_open_mmaps`, page faults.
- Contadores de hardware do Qdrant: `hw_cpu`, `hw_vector_io_write_mb`.
- Segmentos: `seg_points_in_plain` (pontos fora de qualquer grafo),
  `seg_appendable`, maior e menor segmento.

### 3.4 Mantidas

Memória do cgroup (anon, file, kernel, slab reclamável e não reclamável),
CPU e I/O do container, disco (`du`), host. O único sinal cumulativo do v6
(memória de kernel reclamável sob churn) continua sendo medido.

## 4. Achado que motivou as condições

Lendo o código do Qdrant 1.19.1:

- `lib/segment/src/index/hnsw_index/graph_layers.rs` (`search_on_level`):
  pontos deletados **não são percorridos** na busca. No `hnswlib` eles servem
  de ponte. Isso pode tornar o Qdrant mais suscetível a pontos inalcançáveis
  entre otimizações.
- `lib/segment/src/index/hnsw_index/graph_layers_healer.rs` e
  `hnsw/old_index.rs`: ao reconstruir um segmento, o Qdrant reaproveita o
  grafo antigo e **repara** as arestas que apontavam para deletados
  (*healing*), se a fração de pontos ausentes for ≤ `healing_threshold`
  (padrão 0,3). Esse mecanismo responde diretamente ao problema que o Xiao
  descreve.
- O vacuum (`deleted_threshold`, padrão 0,2) remove deletados reconstruindo o
  segmento.

Daí as três condições: `default` (tudo ligado), `no_healing` (reconstrução
do zero) e `no_vacuum` (deletados acumulam). Se o fenômeno aparecer só em
`no_vacuum`, por exemplo, isso indica que é a manutenção do Qdrant que o
evita.

## 4.1 Bancada de teste da hipótese (acréscimo)

Para testar se é a manutenção do Qdrant que impede o fenômeno, foram
acrescentados:

- **controle positivo `hnswlib`** (`run_hnswlib.py`): o mesmo protocolo e as
  mesmas métricas rodando no `hnswlib`, com a substituição no lugar que o
  Xiao estuda. Sem ele, um resultado nulo no Qdrant não distinguiria "o Qdrant
  não sofre" de "a bancada não teria visto";
- **condição `frozen`**: Qdrant com todas as otimizações desligadas depois da
  construção (`max_optimization_threads = 0`);
- **leitura do grafo do `hnswlib`** (`hnsw_graph.py`): in-degree zero em todas
  as camadas (definição do artigo) e BFS a partir do ponto de entrada, para
  validar a medida por busca exaustiva;
- **réplicas por semente** (`run_prova.sh`) e relatório com a execução como
  unidade estatística (`prova_report.py`), corrigindo a falta de repetições
  da campanha de 72 h.

## 4.2 Weaviate e corpus de PDFs (v8, acréscimo)

- **Weaviate** como terceiro motor (`run_weaviate.py`, `weaviate_ops.py`,
  `run_weaviate_conditions.sh`), com as condições `w_cleanup`, `w_default` e
  `w_no_cleanup`. Ele foi escolhido porque, entre os bancos de produção, é o
  que mais se parece com o `hnswlib`: um único grafo, inserção direta nele,
  deletados percorridos na busca e reparo local de vizinhos sem reconstrução.
- **O corpus do v6 como dataset** (`prepare_pdf_dataset.py`,
  `XG_DATASET=pdfs`), para rodar o mesmo protocolo nos dois conjuntos de
  dados: o do artigo (GIST) e o RAG real.
- `run_v8.sh` executa os três motores num dataset, uma configuração por vez.

## 5. Arquivos

| Novo | Função |
|---|---|
| `xiao_gist/` | todo o experimento v7 (ver README §9), incluindo a bancada de teste da hipótese (README §4.1) |
| `README.md` | documentação do v7 (o anterior foi para `docs/README_v6.md`) |
| `Mudancas.md` | este arquivo |

| Alterado | Mudança |
|---|---|
| `requirements.txt` | + `pandas`, `scipy`, `matplotlib` (análise) |
| `.gitignore` | ignora `data/datasets/` e os checkpoints |

Nada do v6 foi apagado: `collector.py`, `workload.py`, `ingest.py`,
`run_experiment.sh`, os dados em `data/` e a análise em `analysis/` estão
como estavam. O v7 reaproveita `container_stats.py` (leitura do cgroup).

## 6. O que deixa de ser possível

- **Falar de RAG diretamente.** O GIST são descritores de imagem; não há
  texto nem consultas de usuário. O v7 responde se o índice do Qdrant sofre o
  fenômeno do Xiao; o v6 (e um eventual v8 com texto em escala, como BEIR/MS
  MARCO) responde se isso afeta um RAG.
- **Comparar com C0/C1.** Não há condição sem atualização: como no artigo, a
  referência é a iteração 0 (baseline) e a comparação é entre condições do
  otimizador.
- **Comparar resultados por tempo de relógio** com o v6. O timestamp de cada
  iteração permite reconstruir o eixo de tempo, mas a carga por segundo não é
  a mesma.
