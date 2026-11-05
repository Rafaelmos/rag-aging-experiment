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
| `frozen` | todas as otimizações desligadas após a construção (`max_optimization_threads = 0`) | nenhuma manutenção: deletados ficam no grafo original, que nunca é reparado (ver §4.1) |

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

## 4.1 Bancada de teste da hipótese

Pergunta: **o que impede o fenômeno do Xiao no Qdrant é a manutenção do
índice?** Para responder sem confundir causas, a bancada roda cinco braços com
o mesmo dataset, a mesma máquina, a mesma regra de carga e as mesmas métricas,
mudando só o motor ou o mecanismo de manutenção:

| Braço | O que é | Papel |
|---|---|---|
| `hnswlib` | o próprio `hnswlib`, com `mark_deleted` + `add_items(replace_deleted=True)`, como no código do Xiao | **controle positivo**: mostra que a bancada detecta o fenômeno quando ele existe |
| `frozen` | Qdrant com todas as otimizações desligadas após a construção | efeito das deleções sozinhas no grafo do Qdrant, sem nenhuma manutenção |
| `no_healing` | Qdrant reconstruindo segmentos do zero | manutenção por reconstrução completa |
| `default` | Qdrant como vem (reconstrução com healing + vacuum) | produção |
| `no_vacuum` | Qdrant sem vacuum | papel do vacuum |

Cada braço roda com várias sementes (`XG_SEED`), de modo que a comparação usa
a **execução** como unidade estatística, com variância entre réplicas, e não
milhares de iterações correlacionadas.

**Como ler o resultado:**

| Se... | então... |
|---|---|
| `hnswlib` **não** cresce | a bancada não reproduz o Xiao (dados, escala ou iterações insuficientes). Nada se conclui sobre o Qdrant; aumentar `N_BASE` ou `ITERATIONS` |
| `hnswlib` cresce e `frozen` cresce, mas `default`/`no_healing` não | **a manutenção do Qdrant impede o fenômeno** (a hipótese) |
| `hnswlib` cresce e nem `frozen` cresce | o que protege o Qdrant não é a manutenção, e sim a arquitetura de update: o ponto reinserido vai para outro segmento em vez de substituir o slot do deletado com reparo local de arestas, que é o que o Xiao identifica como causa |
| `default` cresce mais que `no_healing` | o healing (reparo local) introduz pontos inalcançáveis, de forma parecida com o `replaced_update` |
| `no_vacuum` difere de `default` | o vacuum tem papel próprio |

**Validação da métrica:** no `hnswlib`, a bancada também lê o grafo salvo
(`hnsw_graph.py`) e calcula a definição estrutural do artigo (in-degree zero
em todas as camadas) e a alcançabilidade por BFS a partir do ponto de entrada.
No teste com dados sintéticos, as três medidas coincidiram ou diferiram em
poucos pontos (ex.: 74 × 72 de 20 mil após 20 iterações). A BFS percorre todas
as arestas das camadas superiores, enquanto a busca desce por um único
caminho, então a BFS é um limite inferior para os inalcançáveis da busca. Isso
mostra que a medida por busca usada no Qdrant, onde o grafo não é acessível,
equivale à definição do artigo.

**Limite do braço `frozen`:** com as otimizações desligadas, os pontos
reinseridos ficam num segmento sem índice (força bruta). Depois de k
iterações, só ~0,95^k dos pontos continuam no grafo original (36 % em 20
iterações, 8 % em 50), e o segmento sem índice cresce sem limite. Por isso o
braço roda poucas iterações (`FROZEN_ITERATIONS=50`) e a comparação com ele
deve usar o mesmo horizonte (`prova_report --horizon 50`).

**Primeiro teste (dados sintéticos, 20 mil pontos, uma semente, não é
resultado):** relatório em
[`docs/resultados_sinteticos_20k/RELATORIO.md`](docs/resultados_sinteticos_20k/RELATORIO.md).
O `hnswlib` reproduziu o fenômeno (inalcançáveis de 48 para 268, recall@100
em queda). O `frozen` degradou mais ainda (6,6 % inalcançáveis em 50
iterações, recall@100 −5 %, latência p99 +55 %, RSS ×2). `default`,
`no_healing` e `no_vacuum` não degradaram. Isso apoia a hipótese de que a
manutenção do Qdrant impede o fenômeno; falta confirmar no GIST.

**Como rodar:**

```bash
./xiao_gist/download_gist.sh
tmux new -s prova
./xiao_gist/run_prova.sh 2>&1 | tee -a data/xiao_gist/prova.log
# padrão: primeiros 100 mil pontos do GIST, 300 iterações (frozen: 50), sementes 42 43 44
```

Ensaio rápido: `./xiao_gist/run_prova.sh N_BASE=20000 ITERATIONS=30 SEEDS="42"`.
Relatório: `python -m xiao_gist.prova_report --n-base 100000 --seeds 42 43 44`
(adicione `--horizon 50` para comparar todos no horizonte do `frozen`). Saídas
em `data/xiao_gist/prova_n100000_{summary,runs,comparisons}.csv` e figuras em
`data/xiao_gist/prova_n100000_s<semente>/analysis/` (`fig_hypothesis.png`).

Custo aproximado com 100 mil pontos numa máquina de 16 threads: o `hnswlib`
leva segundos por iteração; cada braço do Qdrant, de 15 a 40 s. São cerca de
2 a 4 horas por braço e semente, e 1 a 2 dias para a bancada inteira. Depois
disso, rodar os braços decisivos com o GIST1M completo (§6.3) confirma se o
resultado se mantém na escala do artigo.

## 4.2 Weaviate e o seu corpus de PDFs (v8)

> Estado atual e instruções de automação: [`docs/ESTADO_ATUAL.md`](docs/ESTADO_ATUAL.md).

O mesmo protocolo roda também no **Weaviate** (1.40.2) e no **seu corpus**
(os 246 PDFs do v6), para comparar três motores em dois datasets.

**Por que o Weaviate** (lido no código, `adapters/repos/db/vector/hnsw/`):
ele é o banco de produção mais parecido com o `hnswlib` do Xiao.

| | `hnswlib` (Xiao) | Weaviate | Qdrant |
|---|---|---|---|
| Grafo | um | um por shard | um por segmento |
| Inserção | no lugar do deletado | nó novo no mesmo grafo (ids internos nunca reaproveitados) | segmento novo |
| Deletados na busca | percorridos, não devolvidos | percorridos, não devolvidos | ignorados |
| Manutenção | nenhuma | limpeza periódica de tombstones que **reconecta vizinhos no próprio grafo**, sem reconstruir | reconstrução de segmentos (com healing) |

**Condições do Weaviate** (`config.WEAVIATE_CONDITIONS`):

| Condição | Configuração | Papel |
|---|---|---|
| `w_cleanup` | limpeza a cada 1 s; espera os tombstones zerarem antes de medir | reparo local a cada iteração, o mais próximo do Xiao; comparável ao Qdrant `default` |
| `w_default` | limpeza a cada 300 s (padrão), sem esperar | o Weaviate como em produção; depende do ritmo |
| `w_no_cleanup` | limpeza praticamente desligada | tombstones se acumulam; análogo ao `frozen`, mas os pontos novos continuam entrando no grafo |
| `w_control` | padrão (300 s), **sem churn** | controle: separa o efeito do churn do efeito de só manter o processo rodando (equivale ao C1 do v6) |

Métricas próprias (Prometheus do Weaviate): `w_tombstones`,
`w_vector_index_size` (capacidade do índice, que só cresce porque cada
reinserção ganha um id interno novo), `w_tombstone_reassign_neighbors_total`,
memória do runtime Go (`go_heap_inuse_mb`, `go_heap_idle_mb`,
`go_heap_released_mb`), `proc_resident_mb`, `go_goroutines` e
`wait_cleanup_s` (custo de manutenção).

**Seu corpus como dataset** (`XG_DATASET=pdfs`): `prepare_pdf_dataset.py`
extrai os chunks com o código do v6 (350 palavras, sobreposição de 50),
gera os embeddings MiniLM normalizados e grava `pdfs_base.fvecs`
(≈5,6 mil × 384), `pdfs_query.fvecs` (as 60 consultas de
`data/queries.json`) e `pdfs_chunks.jsonl` (chunk → artigo). Com vetores
normalizados, L2 e cosseno ordenam igual. A verdade exata é calculada por
força bruta na 1ª execução.

**Como rodar no notebook:**

```bash
pip install -r requirements.txt
podman pull cr.weaviate.io/semitechnologies/weaviate:1.40.2
tmux new -s v8
./xiao_gist/run_v8.sh DATASET=pdfs 2>&1 | tee -a data/xiao_gist/v8_pdfs.log
# depois, se quiser, o GIST:
./xiao_gist/run_v8.sh DATASET=gist N_BASE=100000 ITERATIONS=300 2>&1 | tee -a data/xiao_gist/v8_gist.log
```

Só o Weaviate: `./xiao_gist/run_weaviate_conditions.sh DATASET=pdfs`.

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
├── run_conditions.sh   roda as condições reiniciando o Qdrant (inclui hnswlib)
├── run_hnswlib.py      controle positivo: mesmo protocolo no hnswlib
├── hnsw_graph.py       lê o grafo salvo do hnswlib (in-degree zero, BFS)
├── run_prova.sh        bancada de teste da hipótese (braços × sementes)
├── prova_report.py     relatório da bancada (unidade = execução)
├── weaviate_ops.py     coleção, carga, delete, busca e métricas do Weaviate
├── run_weaviate.py     protocolo no Weaviate
├── run_weaviate_conditions.sh   condições do Weaviate, uma por vez
├── prepare_pdf_dataset.py       seu corpus de PDFs → formato fvecs
├── run_v8.sh           três motores × condições num dataset (pdfs ou gist)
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
