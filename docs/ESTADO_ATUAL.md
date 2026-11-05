# Estado atual do experimento: software aging em índices HNSW de RAG

> **Para quem é este documento.** Para o pesquisador (Rafael) e para qualquer
> outro assistente (outro Claude, outra LLM) que precise entender o projeto e
> **automatizar a execução do experimento** sem reler toda a conversa que o
> originou. Ele é autossuficiente: diz o que está sendo testado, por quê, como
> rodar, o que já se sabe, o que falta e quais armadilhas já apareceram.
>
> Repositório: `github.com/Rafaelmos/rag-aging-experiment`
> Branch de trabalho: **`claude/xiao-gist-iterations`**
> Data deste retrato: 05/11/2026

---

## 1. Resumo em uma página

**Pergunta de pesquisa.** Um sistema RAG cujo banco vetorial sofre inserções e
remoções contínuas (churn) apresenta *software aging*, isto é, degradação
cumulativa de qualidade de busca, desempenho ou consumo de recursos?

**Referência principal.** Xiao et al. (2024), *Enhancing HNSW Index for
Real-Time Updates: Addressing Unreachable Points and Performance Degradation*
(arXiv:2407.07871). Eles mostram que, no `hnswlib`, deletar e reinserir pontos
repetidamente cria **pontos inalcançáveis** (nós que nenhuma busca encontra) e
derruba o recall. A causa é o reparo local das arestas feito no
`replaced_update`.

**Experimento atual (o "experimento principal").**
- Banco vetorial: **Weaviate 1.40.2**, no **modo padrão** (`w_default`).
- Dataset: **o corpus de artigos do pesquisador**, com 245 PDFs sobre software
  aging, rejuvenation e concept drift, divididos em **6.990 chunks** e
  convertidos em vetores MiniLM de 384 dimensões.
- Carga: o **protocolo do Xiao**. A cada iteração, **5 % dos chunks (349)** são
  deletados e reinseridos com o mesmo vetor e um id novo, num total de
  **5.000 iterações**.
- Controle: **`w_control`**, o mesmo Weaviate e as mesmas medições, **sem
  churn**. Equivale ao cenário C1 do experimento anterior.
- Execução: no **notebook do pesquisador** (Fedora, 16 threads, 16 GB), com o
  Weaviate rodando como **binário** (não container) e o Python em `.venv-xiao`.

**O que já se sabe.**
- No mesmo corpus, o `hnswlib` (mecanismo do Xiao) **reproduz o fenômeno**: os
  inalcançáveis vão de 0 a 87 (1,2 %) em 1.000 iterações e o recall@10 cai de
  1,000 para 0,9967.
- Em dados sintéticos (20 mil × 960), o Weaviate degrada **mais** que o
  `hnswlib`. No modo padrão, até 40 % dos pontos ficaram inalcançáveis e o
  recall@10 caiu para 0,954. O dano aparece **nos ciclos de limpeza de
  tombstones**. O Qdrant, com a manutenção ligada, não degradou. Nada disso
  foi confirmado ainda no corpus real com o Weaviate.

**O que falta.** Rodar `w_default` e `w_control` no corpus de artigos,
idealmente com 3 sementes, e analisar.

---

## 2. Histórico curto (para não repetir o que já foi feito)

| Versão | O que foi | Resultado | Onde está |
|---|---|---|---|
| v6 | Qdrant, corpus de PDFs, cenários C0 (ocioso), C1 (só consultas), C2 (churn regular) e C3 (churn em rajada), 30 min / 24 h / 72 h, eixo = tempo | sem degradação de recall nem latência; único sinal cumulativo foi a memória de kernel (slab reclamável) do container | `docs/README_v6.md`, `analysis/agent_review/final_assessment.md` |
| v7 | protocolo do Xiao no Qdrant com o GIST1M, eixo = iterações; condições do otimizador (`default`, `no_healing`, `no_vacuum`, `frozen`) + `hnswlib` como controle positivo | sintético: o Qdrant só degrada com a manutenção desligada (`frozen`) | `README.md` §1–4.1, `docs/resultados_sinteticos_20k/RELATORIO.md` |
| v8 | Weaviate como terceiro motor; corpus de PDFs como dataset (`XG_DATASET=pdfs`) | sintético: o Weaviate degrada com a manutenção **ligada** | `README.md` §4.2, mesmo relatório |
| **atual** | **só Weaviate, modo padrão, corpus de PDFs, + controle `w_control`** | em execução no notebook | este documento |

**Decisões do pesquisador que valem agora:**
- O GIST **saiu** do plano. O foco é o corpus de artigos.
- O Qdrant está **pausado** ("esqueça o Qdrant por enquanto").
- O Weaviate roda **no modo padrão** (`w_default`). As outras condições
  (`w_cleanup`, `w_no_cleanup`) existem no código, mas não são o foco.
- Os cenários C0–C3 do v6 foram substituídos pelo protocolo do Xiao. Do v6,
  só o papel do **C1 (controle sem churn)** voltou, como `w_control`.

---

## 3. O experimento em detalhe

### 3.1 Dataset (`XG_DATASET=pdfs`)

Gerado por `python -m xiao_gist.prepare_pdf_dataset`, que reaproveita o código
do v6:

| Item | Valor |
|---|---|
| Fonte | `data/pdfs/` (246 PDFs; 245 renderam texto) |
| Chunking | 350 palavras, sobreposição de 50 (`pdf_utils.py`) |
| Embedding | `sentence-transformers/all-MiniLM-L6-v2`, 384 d, **normalizado** |
| Base | `data/datasets/pdfs/pdfs_base.fvecs`: **6.990 × 384** |
| Consultas | `data/datasets/pdfs/pdfs_query.fvecs`: **60** consultas de domínio (`data/queries.json`) |
| Verdade exata | calculada por força bruta na 1ª execução e guardada em cache (`gt_n6990_q60_k100.ivecs`) |
| Metadados | `pdfs_chunks.jsonl` (linha → artigo e chunk), `pdfs_info.json` |
| Distância | L2 (com vetores normalizados, ordena igual ao cosseno) |

O dataset **já foi gerado no notebook** (473 s). Ele não precisa ser refeito,
a menos que os PDFs mudem.

### 3.2 Protocolo por iteração (`xiao_gist/run_weaviate.py`)

1. Sorteia **5 % dos N pontos** (349 de 6.990), **só entre os que ainda são
   alcançáveis**, como no código do Xiao.
2. **Deleta** esses pontos (`delete_many` por UUID).
3. **Reinsere** os mesmos vetores com id novo. O id alterna entre `i` e `i+N`,
   como o `index_map` do Xiao. No Weaviate, o UUID é `UUID(int=id)`.
4. No `w_cleanup`, espera os tombstones zerarem. No `w_default` e no
   `w_control`, **não espera**.
5. **Mede tudo** e grava uma linha em `iterations.csv`.
6. Grava um checkpoint (`checkpoint.npz`) para poder retomar.

No **`w_control`**, os passos 1–3 são pulados (nenhuma deleção nem inserção);
o resto é igual.

A iteração 0 é o *baseline*, medido depois da carga inicial. Os pontos não
encontrados no baseline já saem do conjunto elegível para deleção.

### 3.3 Condições do Weaviate (`xiao_gist/config.py`, `WEAVIATE_CONDITIONS`)

| Condição | Limpeza de tombstones | Espera? | Churn | Papel |
|---|---|---|---|---|
| **`w_default`** | a cada 300 s (padrão do Weaviate) | não | sim | **experimento principal** |
| **`w_control`** | a cada 300 s | não | **não** | **controle** (equivale ao C1 do v6) |
| `w_cleanup` | a cada 1 s | sim, até zerar | sim | reparo a cada iteração (fora do foco atual) |
| `w_no_cleanup` | praticamente nunca | não | sim | tombstones acumulam (fora do foco atual) |

Parâmetros do índice (iguais em todas): M = 32, ef_construction = 600, ef de
busca = 800, distância L2 ao quadrado.

### 3.4 Como o Weaviate funciona (o que motiva o experimento)

Lido no código do Weaviate 1.40.2 (`adapters/repos/db/vector/hnsw/`):

- **Um único grafo HNSW por shard.** A inserção cria um **nó novo** no mesmo
  grafo, e os ids internos **nunca são reaproveitados**. Por isso a capacidade
  do índice (`w_vector_index_size`) só cresce.
- **Delete** apenas marca o nó com uma *tombstone*.
- **A busca percorre** os nós com tombstone (usa-os como ponte), mas não os
  devolve. É o mesmo comportamento do `hnswlib`.
- **A limpeza periódica** (`CleanUpTombstonedNodes` / `reassignNeighborsOf`)
  remove os nós com tombstone e **reconecta os vizinhos no próprio grafo,
  sem reconstruí-lo**. É o mesmo tipo de operação que o Xiao aponta como causa
  dos pontos inalcançáveis.
- No modo padrão, a limpeza ocorre a cada **300 s** (`cleanupIntervalSeconds`).
  Entre um ciclo e outro, os tombstones se acumulam.

### 3.5 Métricas (uma linha por iteração em `iterations.csv`)

| Grupo | Colunas principais | Observação |
|---|---|---|
| Tempo | `iteration`, `phase`, `ts_start_iso`, `ts_start_epoch`, `ts_end_*`, `iter_wall_s` | o eixo é a iteração, mas o horário fica registrado (importa para o ciclo de 300 s) |
| Carga | `n_deleted`, `n_available_pool`, `delete_ms_per_point`, `insert_ms_per_point`, `update_ms_per_point` | vazias no `w_control` |
| **Alcançabilidade (Xiao)** | `unreach_q0` (N − pontos devolvidos por uma busca com limit = N a partir da 1ª consulta), `unreach_union` (5 consultas), `unreach_new`, `unreach_recovered`, `unreach_persistent`, `unreach_ever` | **métrica central** |
| Auto-busca | `self_miss_rate_top1`, `self_miss_top10` (amostra de 2.000 pontos a cada 10 iterações) | cada chunk procura a si mesmo |
| **Qualidade RAG** | `recall_at_1`, `recall_at_10`, `recall_at_100` (ef = 800, 60 consultas) | **recall@10 é o que o RAG usa** |
| Latência | `query_time_avg_ms`, `lat_p50_ms`, `lat_p95_ms`, `lat_p99_ms`, `lat_max_ms` | |
| Weaviate (Prometheus, porta 2112) | `w_tombstones`, `w_vector_index_size`, `w_tombstone_reassign_neighbors_total`, `w_tombstone_cleaned_total`, `w_maintenance_ms` | |
| Memória do runtime Go | `go_heap_alloc_mb`, `go_heap_inuse_mb`, `go_heap_idle_mb`, `go_heap_released_mb`, `go_sys_mb`, `go_goroutines`, `go_gc_count` | |
| Processo / sistema | `proc_resident_mb`, `server_rss_mb`, `server_threads`, `storage_disk_mb`, `host_*`, `container_*` (vazias no modo binário) | |

Arquivos auxiliares por condição: `ef_ladder.csv` (recall e tempo para
ef ∈ {50…1600}, a cada 100 iterações), `unreachable_sets/itNNNNN.npz` (ids
inalcançáveis, a cada 50), `run_metadata.json` e `checkpoint.npz` (fora do
git).

---

## 4. Como executar (no notebook do pesquisador)

### 4.1 Ambiente que já está montado

- Repositório em `~/pesquisas/laboratorios/rag-aging-experiment`, branch
  `claude/xiao-gist-iterations`.
- venv `.venv-xiao` com `requirements.txt` instalado (precisou de
  `sudo dnf install python3-devel gcc-c++` por causa do `hnswlib`).
- Binário do Weaviate em `~/servicos/weaviate-bin/weaviate` (baixado do
  GitHub; a imagem de container falhou por limite de download do Docker Hub).
- Dataset em `data/datasets/pdfs/`.

### 4.2 Comandos do experimento principal

```bash
cd ~/pesquisas/laboratorios/rag-aging-experiment
git pull
source .venv-xiao/bin/activate
tmux new -s weaviate

WBIN=$HOME/servicos/weaviate-bin/weaviate

# 1) experimento principal: Weaviate padrão, com churn
XG_SEED=42 ./xiao_gist/run_weaviate_conditions.sh \
    DATASET=pdfs CONDITIONS=w_default ITERATIONS=5000 NAME=w_pdfs_s42 \
    ENGINE=binary WEAVIATE_BIN=$WBIN 2>&1 | tee -a data/xiao_gist/w_pdfs.log

# 2) controle: mesmo Weaviate, sem churn
XG_SEED=42 ./xiao_gist/run_weaviate_conditions.sh \
    DATASET=pdfs CONDITIONS=w_control ITERATIONS=5000 NAME=w_pdfs_s42 \
    ENGINE=binary WEAVIATE_BIN=$WBIN 2>&1 | tee -a data/xiao_gist/w_pdfs.log

# 3) análise (figuras + summary.csv em data/xiao_gist/w_pdfs_s42/analysis/)
python -m xiao_gist.analyze --run-name w_pdfs_s42
```

As duas condições podem ir num comando só:
`CONDITIONS="w_default w_control"`. O script reinicia o Weaviate com storage
limpo entre elas.

**Réplicas:** repetir com `XG_SEED=43` / `NAME=w_pdfs_s43` e `XG_SEED=44` /
`NAME=w_pdfs_s44`.

**Retomar após queda:** o mesmo comando com `RESUME=1` e só as condições que
faltaram. O script recarrega o checkpoint e reconcilia a coleção, reinserindo
o que faltar e apagando o que sobrar.

**Empacotar resultados para análise:**
```bash
tar czf w_pdfs_resultados.tar.gz --exclude='checkpoint*' --exclude='unreachable_sets' \
    data/xiao_gist/w_pdfs_s* data/datasets/pdfs/pdfs_info.json
```

### 4.3 Saída esperada no terminal

```
 weaviate: w_default   dataset: pdfs   iterações: 5000   início: ...
[weaviate] w_default: N=6990, dim=384, consultas=60, iterações=5000
[weaviate] carga X.Xs (inserção síncrona no grafo)
[weaviate] it 1/5000  recall@100=...  unreach_q0=...  tombstones=349.0  index_size=...  wall=...s
```
No `w_default`, `tombstones` sobe 349 por iteração e cai a cada ~300 s, nos
ciclos de limpeza.

---

## 5. Armadilhas já encontradas (e soluções)

| Sintoma | Causa | Solução |
|---|---|---|
| `Python.h: Arquivo ou diretório inexistente` no `pip install` | o `hnswlib` compila no Python 3.14 | `sudo dnf install -y python3-devel gcc-c++` e repetir `pip install -r requirements.txt` |
| `No module named 'numpy'` | o `pip install` anterior abortou e não instalou nada | repetir a instalação até `python -c "import numpy, weaviate"` funcionar |
| `toomanyrequests: ... pull rate limit` ao baixar a imagem do Weaviate | limite anônimo do Docker Hub | usar `ENGINE=binary` com o binário do GitHub (`weaviate-v1.40.2-linux-amd64.tar.gz`) |
| `Listen failed ... 127.0.0.1:6334: Address already in use` | container antigo `qdrant-aging` do v6 ligado | `podman stop qdrant-aging` (só importa se o Qdrant voltar a ser usado) |
| `tee: data/xiao_gist/...: Arquivo ou diretório inexistente` | pasta inexistente | corrigido no repositório; ou `mkdir -p data/xiao_gist` |
| `Failed to parse URI 'ftp://...'` | o wget2 do Fedora não suporta FTP | corrigido (o script usa `curl`); só afeta o GIST, que está fora do plano |
| variáveis `QDRANT_*` erradas | `source env-aging.sh` do v6 | não rodar esse script no terminal do experimento novo |
| `já existe um Weaviate respondendo na porta 8080` | execução anterior ainda viva | `pkill -x weaviate` ou `kill $(cat ~/servicos/weaviate-xiao/weaviate.pid)` |
| métricas `container_*` vazias | modo binário não roda em container | esperado; use `proc_resident_mb`, `go_*` e `server_rss_mb` |

---

## 6. Resultados disponíveis até agora

### 6.1 Corpus de artigos (real)

| Motor | Iterações | Inalcançáveis | recall@10 | recall@100 | Tempo de consulta |
|---|---|---|---|---|---|
| `hnswlib` (controle positivo do Xiao) | 1.000 | 0 → 87 (1,2 %), τ = +0,99 | 1,000 → 0,9967 | 1,000 → 0,989 | 0,84 → 1,03 ms (+23 %) |
| Weaviate `w_default` | — | **em execução** | | | |
| Weaviate `w_control` | — | **a rodar** | | | |

A medida por busca (87) coincidiu com a BFS no grafo (87) e ficou próxima do
in-degree zero (82). A métrica do experimento equivale à definição do artigo.

### 6.2 Dados sintéticos (20 mil × 960, 150 iterações, uma semente)

Detalhes em `docs/resultados_sinteticos_20k/RELATORIO.md`.

| Braço | Inalcançáveis (máx.) | recall@10 (mín.) | Observação |
|---|---|---|---|
| `hnswlib` | 292 | 0,999 | cresce sempre |
| Qdrant `default` | 34 | 1,000 | sem degradação |
| Qdrant `frozen` (sem manutenção) | 1.315 | 0,942 | degrada forte |
| Weaviate `w_cleanup` | 404 | 0,995 | cresce, salto de 303 numa iteração |
| **Weaviate `w_default`** | **8.116 (40 %)** | **0,954** | saltos nos ciclos de limpeza com ~50 mil tombstones |
| Weaviate `w_no_cleanup` | 51 | 1,000 | grafo conectado; p99 ×3 e RSS ×2,7 |

Interpretação provisória: no Weaviate, **a própria limpeza de tombstones
(reparo local de vizinhos) é o que quebra o grafo**. O dano cresce com o
número de tombstones processados por ciclo, ou seja, com a razão entre o churn
e o intervalo de limpeza.

---

## 7. O que analisar quando os dados do corpus chegarem

1. **Alcançabilidade:** `unreach_q0` e `unreach_ever` ao longo das iterações;
   saltos coincidentes com os ciclos de limpeza (`w_tombstones` caindo entre
   duas iterações); `unreach_recovered` (se é zero, o dano é permanente).
2. **Qualidade RAG:** `recall_at_10` (principal) e `recall_at_100`,
   `w_default` contra `w_control`.
3. **Desempenho:** `lat_p95_ms` e `lat_p99_ms`; dente de serra com os
   tombstones; tendência entre ciclos.
4. **Memória:** `proc_resident_mb`, `go_heap_inuse_mb` e `w_vector_index_size`,
   `w_default` contra `w_control`. A diferença é o efeito do churn.
5. **Estatística:** a unidade é a **execução** (semente), não a iteração. Com
   3 sementes, comparar a inclinação (Theil-Sen por 1.000 iterações) e o valor
   final entre `w_default` e `w_control`, com IC por bootstrap sobre as
   sementes. O `prova_report.py` serve de modelo.
6. **Ressalva de ritmo:** o `w_control` faz iterações mais rápidas (não há
   update). Como a limpeza do Weaviate é por tempo (300 s) e o GC do Go também,
   compare por iteração **e** por tempo decorrido (`ts_start_epoch`).

---

## 8. Mapa do código (o que um automatizador precisa conhecer)

```text
xiao_gist/
├── config.py                  todos os parâmetros; sobrescrevíveis por env (XG_*)
│                              XG_DATASET=pdfs|gist, XG_SEED, XG_ITERATIONS, XG_DELETE_FRACTION,
│                              XG_RECALL_K, XG_SEARCH_EF, XG_REACH_QUERIES, XG_EF_LADDER_EVERY ...
│                              WEAVIATE_CONDITIONS: w_default, w_control, w_cleanup, w_no_cleanup
├── datasets.py                leitura .fvecs/.ivecs, verdade exata por força bruta (com cache)
├── prepare_pdf_dataset.py     PDFs → fvecs (MiniLM). --mock só para teste sem internet
├── weaviate_ops.py            cliente v4 (gRPC), coleção, insert/delete, busca, métricas Prometheus
├── run_weaviate.py            laço do protocolo no Weaviate (checkpoint, --resume)
├── run_weaviate_conditions.sh sobe o Weaviate (podman|docker|binary), roda condições uma por vez
├── analyze.py                 figuras (fig_*.png) e summary.csv de uma run
├── metrics.py                 recall_at e funções de busca (compartilhado)
├── system_stats.py            RSS/cgroup/host/disco do processo servidor
├── run_hnswlib.py, hnsw_graph.py   controle positivo hnswlib (+ leitura do grafo)
├── run.py, qdrant_ops.py, telemetry.py, run_conditions.sh   Qdrant (pausado)
├── run_v8.sh, run_prova.sh, prova_report.py               orquestração multi-motor
└── download_gist.sh           GIST (fora do plano)
```

Saída: `data/xiao_gist/<NAME>/<condição>/` com `iterations.csv`,
`ef_ladder.csv`, `run_metadata.json`, `unreachable_sets/` e `checkpoint.npz`;
e `data/xiao_gist/<NAME>/analysis/`.

---

## 9. Tarefas para quem for automatizar

Ordem sugerida, da mais útil para a menos:

1. **Rodar `w_default` e `w_control` com 3 sementes**, em sequência, sem
   intervenção: um script que, para cada semente, chama
   `run_weaviate_conditions.sh` com `CONDITIONS="w_default w_control"` e
   `NAME=w_pdfs_s<seed>`, retomando com `RESUME=1` se o processo cair. Hoje
   `run_weaviate_conditions.sh` lê a semente só de `XG_SEED`; aceitar
   `SEED=` como argumento simplificaria.
2. **Watchdog:** se não aparecer uma linha nova em `iterations.csv` em X
   minutos, matar e retomar com `RESUME=1`.
3. **Relatório de comparação** `w_default` × `w_control` por semente e
   agregado (seção 7), no estilo do `prova_report.py`: tabela, figuras e um
   `.md` em português.
4. **Marcar os ciclos de limpeza** na análise: detectar as iterações em que
   `w_tombstones` cai e associar a elas o salto de `unreach_q0`.
5. **Notificação** ao terminar cada condição (e-mail, ntfy ou o que o
   pesquisador preferir).
6. Opcional: **igualar o ritmo** do `w_control` ao do `w_default` (um sleep por
   iteração igual ao tempo médio de update), para tirar o confundidor de
   tempo.

**Regras que valem para qualquer automação:**
- Não modificar os dados em `data/pdfs/` nem o dataset gerado.
- Não apagar resultados de execuções anteriores. Usar outro `NAME`.
- A análise é **neutra**: procurar evidência a favor e contra o aging, e
  relatar resultados nulos.
- Não afirmar mecanismo interno como causa sem medida direta. "Compatível
  com", sim; "causado por", só com evidência.
- Commits no branch `claude/xiao-gist-iterations`; resultados grandes
  (checkpoints, `unreachable_sets/`) ficam fora do git.

---

## 10. Referências

- Xiao, W.; Zhan, Y.; Xi, R.; Hou, M.; Liao, J. *Enhancing HNSW Index for
  Real-Time Updates: Addressing Unreachable Points and Performance
  Degradation*. arXiv:2407.07871v2, 2024. Código: `github.com/xwt1/MN-RU`.
- Weaviate 1.40.2: `github.com/weaviate/weaviate`
  (`adapters/repos/db/vector/hnsw/delete.go`, `search.go`).
- `hnswlib`: `github.com/nmslib/hnswlib`.
- Documentos do repositório: `README.md` (v7/v8), `Mudancas.md`,
  `docs/README_v6.md`, `docs/resultados_sinteticos_20k/RELATORIO.md`,
  `analysis/agent_review/final_assessment.md` (campanha de 72 h do v6) e
  `analysis/agent_review/comparacao_xiao_et_al_2024.md`.
