# Software aging em HNSW sob atualizações: protocolo de Xiao et al. no Qdrant (v7)

Este branch (`claude/xiao-gist-iterations`) reorganiza o experimento para
**reproduzir o protocolo de Xiao et al. (2024)** no **Qdrant**, usando o mesmo
dataset (**GIST1M**), a mesma regra de carga (deletar e reinserir 5 % dos
pontos por iteração) e as mesmas métricas que eles usam. O eixo do experimento
passa a ser o **número de iterações**, não o tempo de relógio. O timestamp de
cada etapa continua registrado.

A versão anterior (v6: corpus de 246 PDFs, cenários C0–C3, 72 h) está
documentada em [`docs/README_v6.md`](docs/README_v6.md). O que mudou e por quê
está em [`Mudancas.md`](Mudancas.md).

> Artigo de referência: W. Xiao, Y. Zhan, R. Xi, M. Hou, J. Liao.
> *Enhancing HNSW Index for Real-Time Updates: Addressing Unreachable Points
> and Performance Degradation*. arXiv:2407.07871v2, 2024.
> Código dos autores: <https://github.com/xwt1/MN-RU>.

---

## 1. Pergunta

> O fenômeno de **pontos inalcançáveis** e a queda de recall que Xiao et al.
> observam no `hnswlib` após milhares de ciclos de delete e reinserção
> aparecem também no Qdrant, um banco vetorial de produção, quando a escala,
> os dados e a carga são os mesmos do artigo?

Uma resposta negativa também é resultado: o Qdrant tem mecanismos de
manutenção que o `hnswlib` não tem (seção 4), e o experimento foi desenhado
para testar se são eles que evitam o fenômeno.

---

## 2. O que é igual ao Xiao et al.

| Aspecto | Xiao et al. | Este experimento | Fonte |
|---|---|---|---|
| Dataset | GIST1M: 1.000.000 × 960, 1.000 consultas | igual (corpus TEXMEX) | artigo, Tab. 1; `shell/downloadDatasets.sh` |
| Distância | L2 | L2 (`Euclid`) | `hnswlib::L2Space` |
| HNSW | M = 32, ef_construction = 600 | igual | artigo, §V-B |
| Regra por iteração | deleta 5 % dos pontos e reinsere os mesmos vetores | igual | artigo, §III-B; código `extream` |
| Escolha dos pontos | aleatória, só entre pontos ainda alcançáveis | igual | código `extream` (`available_points`) |
| Rótulo reinserido | alterna entre i e i+N | igual (`ID_MODE=alternate`) | código (`index_map`) |
| Iterações | 3.000 (artigo) / 6.000 (código) | **5.000** | decisão do projeto |
| Inalcançáveis | N − nº de pontos devolvidos por uma busca com ef = k = N a partir da 1ª consulta | igual (`unreach_q0`) | código `extream` |
| Recall | recall@100, ef = 800, todas as consultas | igual (`recall_at_100`) | código `extream` |
| Tempo de consulta | tempo total / nº de consultas | igual (`query_time_avg_ms`) | código |
| Tempo de update | tempo de delete e de inserção por ponto | igual (`delete_ms_per_point`, `insert_ms_per_point`) | código, Fig. 6–7 |
| Recall com o dataset inteiro, K = 1 | §V-E, Fig. 10–11 | `self_search_full.csv` + amostra por iteração | artigo |
| Curva recall × tempo variando ef | Fig. 10–11 | `ef_ladder.csv` | artigo |

## 3. O que é diferente, e não dá para igualar

| Aspecto | Xiao et al. (`hnswlib`) | Qdrant 1.19.1 |
|---|---|---|
| Acesso | código C++ da biblioteca, modificado | servidor sem modificação, pela API (gRPC/REST) |
| Update | `markDelete` + `addPoint(replace_deleted=true)`: o ponto novo ocupa o slot do deletado e as arestas são remendadas no lugar | delete marca o ponto no segmento; o upsert grava o ponto num segmento novo; o otimizador depois indexa, funde e limpa segmentos |
| Deletados na busca | percorridos (servem de ponte), mas não devolvidos | **ignorados**: a busca não passa por eles (`graph_layers.rs`, `search_on_level`) |
| Manutenção do grafo | nenhuma | reconstrução de segmentos pelo otimizador; reaproveitamento do grafo antigo com *healing* das arestas que apontavam para deletados (`graph_layers_healer.rs`, `old_index.rs`) |
| Estrutura | um grafo | vários segmentos, cada um com seu grafo; a busca consulta todos |
| Hardware | Xeon E5-2678 v3, 110 GB, Ubuntu 22.04, 40 threads | o da máquina do experimento (registrado em `run_metadata.json`) |

Duas consequências práticas:

1. **Inserção não é imediata no grafo.** No Qdrant o ponto reinserido fica
   num segmento ainda não indexado até o otimizador rodar. Por isso cada
   iteração **espera o otimizador ficar ocioso** antes de medir
   (`WAIT_OPTIMIZER`), e esse tempo de espera é registrado como custo de
   manutenção (`wait_optimizer_s`).
2. **"Inalcançável" pode ser temporário.** Uma otimização pode reconstruir o
   segmento e devolver o ponto ao grafo. Por isso, além da contagem do Xiao,
   registramos quantos pontos ficaram inalcançáveis pela primeira vez, quantos
   se recuperaram e quantos persistem (`unreach_new`, `unreach_recovered`,
   `unreach_persistent`, `unreach_ever`).

## 4. Condições experimentais

A leitura do código do Qdrant mostrou que os mecanismos que podem impedir o
fenômeno do Xiao são configuráveis. Cada um vira uma condição:

| Condição | Configuração | O que testa |
|---|---|---|
| `default` | Qdrant como vem: vacuum com ≥ 20 % de deletados no segmento; healing com `healing_threshold = 0,3` | o comportamento real de produção |
| `no_healing` | `QDRANT__STORAGE__HNSW_GLOBAL_CONFIG__HEALING_THRESHOLD=0.0` (variável do servidor) | sem healing, o grafo antigo não é reaproveitado quando há deleções; cada otimização reindexa o segmento do zero |
| `no_vacuum` | `deleted_threshold = 1.0`, `vacuum_min_vector_number = 10⁹` | deletados ficam nos segmentos; é o mais próximo do `markDelete` sem compactação do `hnswlib` |

Em todas: `indexing_threshold = 1 KB` (todo segmento com pontos vira HNSW,
como no `hnswlib`; pontos em segmento *plain* seriam achados por força bruta)
e `full_scan_threshold = 10 KB` (mínimo da API; evita que o Qdrant troque o
HNSW por varredura exata em segmentos pequenos).

O número de segmentos fica no automático do Qdrant (`default_segment_number = 0`,
escolhido pelo número de CPUs). Isso muda de máquina para máquina e afeta quanto
do grafo é reconstruído por iteração; o valor efetivo fica em `seg_total`. Para
comparar máquinas diferentes, fixe-o com `XG_DEFAULT_SEGMENT_NUMBER`.

Observação do teste em pequena escala: no Qdrant, deletados também são
eliminados quando o otimizador de **indexação** reescreve um segmento, não só
pelo vacuum. A condição `no_vacuum` desliga só o vacuum; a coluna
`seg_deleted_vectors` mostra quantos deletados de fato permanecem.

## 5. Métricas coletadas

Uma linha por iteração em `iterations.csv` (≈ 130 colunas). As principais:

**Identificação e tempo**
`iteration`, `phase` (baseline/churn), `ts_start_iso`, `ts_start_epoch`,
`ts_end_iso`, `ts_end_epoch`, `iter_wall_s`, `measure_s`.

**Carga da iteração**
`n_total`, `n_deleted`, `n_available_pool` (pontos ainda elegíveis, como o
`available_points` do Xiao).

**Custo das atualizações** (Xiao Fig. 6–7)
`delete_s`, `insert_s`, `delete_ms_per_point`, `insert_ms_per_point`,
`update_ms_per_point`, `wait_optimizer_s`, `wait_optimizer_ok`.

**Alcançabilidade** (Xiao Fig. 3a, 8, 9)
`unreach_q0` e `unreach_q0_rate` (definição do código do Xiao),
`unreach_union` (união de `REACH_QUERIES` = 5 buscas exaustivas),
`reach_found_min/max`, `unreach_new`, `unreach_recovered`,
`unreach_persistent`, `unreach_ever`, `reach_s`.
Os ids inalcançáveis são salvos a cada 50 iterações em `unreachable_sets/`.

**Auto-busca** (Xiao §V-E)
Amostra de 2.000 pontos a cada 10 iterações: `self_n`, `self_miss_top1`,
`self_miss_rate_top1`, `self_miss_top10`, `self_dup_hits` (resultado a
distância 0 com outro id: vetor duplicado no GIST, não conta como falha).
Varredura do dataset inteiro a cada 500 iterações em `self_search_full.csv`.

**Qualidade e desempenho de busca** (Xiao Fig. 3b)
`recall_at_1`, `recall_at_10`, `recall_at_100` (ef = 800, 1.000 consultas),
`query_time_avg_ms`, latência individual `lat_p50_ms`, `lat_p95_ms`,
`lat_p99_ms`, `lat_max_ms`. A cada 100 iterações, `ef_ladder.csv` com
recall e tempo para ef ∈ {50, 100, 200, 400, 800, 1600} (Xiao Fig. 10–11).

**Estado do índice** (telemetria do Qdrant)
segmentos (`seg_total`, `seg_plain`, `seg_indexed`, `seg_points_in_plain`),
`seg_deleted_vectors`, `seg_max_deleted_ratio`, `seg_deferred_points`,
otimizações novas na iteração por tipo e status (`opt_new_indexing`,
`opt_new_merge`, `opt_new_vacuum`, `opt_new_done`, `opt_new_cancelled`,
`opt_new_error`, `opt_new_duration_s`), `running_optimizations`,
`shard_total_optimized_points`, fila de updates.

**Recursos**
alocador do Qdrant (`jemalloc_allocated_mb`, `_active_`, `_resident_`,
`_retained_`, `_metadata_`), processo (`qdrant_rss_mb`, `qdrant_threads`,
`proc_open_fds`, `proc_open_mmaps`, page faults), cgroup do container
(`container_mem_mb`, `_anon_`, `_file_`, `_kernel_`, `slab_reclaimable/
unreclaimable`, `container_cpu_s`, I/O), contadores de hardware do Qdrant
(`hw_cpu`, `hw_vector_io_write_mb`), disco (`storage_disk_mb`) e host.

A ordem dentro da iteração é fixa: **delete → reinserção → espera do
otimizador → medições**. As medições acontecem com o sistema quieto, então a
carga do instrumento não se mistura à carga experimental.

## 6. Como rodar

### 6.1 Instalação

```bash
python -m venv .venv-xiao && source .venv-xiao/bin/activate
pip install -r requirements.txt
./xiao_gist/download_gist.sh            # ~2,6 GB; grava em data/datasets/gist/
```

O script usa o FTP do TEXMEX (`ftp://ftp.irisa.fr/local/texmex/corpus/gist.tar.gz`),
o mesmo do MN-RU. Se o FTP estiver bloqueado, baixe o arquivo por outro meio
e extraia em `data/datasets/gist/`.

### 6.2 Teste rápido (minutos)

```bash
./xiao_gist/run_conditions.sh NAME=smoke N_BASE=20000 ITERATIONS=10 CONDITIONS=default
python -m xiao_gist.analyze --run-name smoke
```

Com `N_BASE` < 1.000.000 a verdade exata é recalculada por força bruta e
guardada em cache.

Sem o GIST baixado, dá para testar só a mecânica com dados sintéticos:

```bash
python -c "from xiao_gist import datasets; datasets.make_synthetic('data/datasets/synth')"
XG_DATASET_DIR=data/datasets/synth ./xiao_gist/run_conditions.sh NAME=synth ITERATIONS=5 CONDITIONS=default
```

### 6.3 Experimento completo

```bash
tmux new -s xiao
./xiao_gist/run_conditions.sh 2>&1 | tee -a data/xiao_gist/run.log
```

Padrões: as três condições em sequência, 5.000 iterações cada, Qdrant 1.19.1
em Podman, storage limpo por condição em `~/servicos/qdrant-xiao/<condição>`.
Opções: `ENGINE=docker`, `ENGINE=binary QDRANT_BIN=...`,
`CONDITIONS="default"`, `ITERATIONS=...`.

**Retomada:** cada iteração grava um checkpoint (`checkpoint.npz`, com o mapa
de ids, o conjunto de pontos elegíveis e o estado do gerador aleatório). Se a
execução cair:

```bash
./xiao_gist/run_conditions.sh RESUME=1 CONDITIONS="<condição que caiu> <seguintes>"
```

### 6.4 Análise

```bash
python -m xiao_gist.analyze --run-name gist_5000
```

Gera em `data/xiao_gist/gist_5000/analysis/` as figuras no formato do artigo
(inalcançáveis, recall, tempo de update, tempo de consulta, estado do índice,
recursos, curvas recall × tempo por ef) e `summary.csv` (valor inicial e
final, inclinação de Theil-Sen por 1.000 iterações e tau de Kendall).

### 6.5 Parâmetros

Todos estão em `xiao_gist/config.py` e podem ser trocados por variável de
ambiente com o mesmo nome prefixado por `XG_` (ex.: `XG_ITERATIONS=3000`,
`XG_REACH_QUERIES=1`, `XG_SELF_FULL_EVERY=0` para desligar a varredura
completa).

## 7. Custo estimado

Medido nesta implementação com dados sintéticos de 960 dimensões, M = 32,
ef_construct = 600, numa máquina de teste com **4 CPUs** (os números absolutos
mudam com o hardware; o Xiao usou 40 threads):

| Etapa (por iteração) | 20 mil pontos | 100 mil pontos | GIST1M (extrapolação linear) |
|---|---|---|---|
| delete + reinserção de 5 % | 0,2 s | 1,3 s | ~15 s |
| espera do otimizador | 3 s | 29 s | ~5 min |
| medições (recall, latência, 5 buscas exaustivas, telemetria) | 3 s | 11 s | ~2 min |
| **total** | **6,5 s** | **42 s** | **~7 min** |
| carga inicial + indexação | 11 s | 107 s | ~20–30 min |

Com 16 threads (a máquina do v6), espere algo como 2–4 min por iteração no
GIST1M, ou seja, **7 a 14 dias por condição** para 5.000 iterações, e 3 a 6
semanas para as três condições em sequência. A varredura completa da
auto-busca (1 milhão de consultas, a cada 500 iterações) soma cerca de meia
hora a cada vez.

Como reduzir sem mudar o protocolo do Xiao:

- `XG_REACH_QUERIES=1`: só a busca exaustiva a partir da 1ª consulta, que é
  exatamente a medida do Xiao (a união de 5 é extensão nossa);
- `XG_SELF_FULL_EVERY=0` e `XG_EF_LADDER_EVERY=500`;
- rodar primeiro só `CONDITIONS=default` com 200–500 iterações e olhar a
  curva de `unreach_q0` antes de investir nas outras.

No teste de 100 mil pontos (sintético, só para validar o código), os
inalcançáveis subiram de 32 para 42 em 4 iterações. Isso não é resultado: os
dados são artificiais e 4 iterações não dizem nada sobre a tendência.

## 8. Limitações

- Uma execução por condição (sem réplicas com outras sementes), como no
  artigo. Para replicar, mude `XG_SEED`.
- A métrica de alcançabilidade é a do código do Xiao (busca exaustiva a partir
  de uma consulta). Ela é **comportamental**: conta o que a busca do Qdrant
  consegue devolver, não arestas do grafo. O grafo do Qdrant não é exposto
  pela API.
- `wait_optimizer` muda o ritmo em relação ao `hnswlib` (que não tem
  otimizador). Sem a espera (`--no-wait-optimizer`) mede-se o sistema
  "no meio" da manutenção, o que não tem equivalente no artigo.
- Os mecanismos internos (healing, vacuum) são variados por configuração,
  não medidos diretamente.

## 9. Estrutura

```text
xiao_gist/
├── config.py           parâmetros e condições
├── datasets.py         leitura .fvecs/.ivecs, verdade exata, dados sintéticos
├── qdrant_ops.py       coleção, carga, delete/upsert, espera do otimizador
├── metrics.py          recall, latência, alcançabilidade, auto-busca, ef ladder
├── telemetry.py        /telemetry e /metrics do Qdrant
├── system_stats.py     processo, cgroup, host, disco
├── run.py              laço de iterações com checkpoint
├── run_conditions.sh   roda as condições reiniciando o Qdrant
├── download_gist.sh    baixa o GIST1M
└── analyze.py          figuras e resumo
data/xiao_gist/<run>/<condição>/
├── iterations.csv  ef_ladder.csv  self_search_full.csv  run_metadata.json
├── unreachable_sets/itNNNNN.npz   self_search_failures/itNNNNN.npy
└── checkpoint.npz  (fora do git)
```

O pipeline v6 (PDFs, cenários C0–C3) continua no repositório sem alteração
(`collector.py`, `workload.py`, `run_experiment.sh` etc.), e os dados de 72 h
e a análise anterior continuam em `data/` e `analysis/`.
