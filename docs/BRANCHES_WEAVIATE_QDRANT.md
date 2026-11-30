# Branches e protocolo dos experimentos: Weaviate, Qdrant e hnswlib

> Como estão organizadas as três branches da comparação, o que roda em cada
> uma, as regras de parâmetros, como executar no notebook e como comparar. Os
> achados que motivaram tudo isto estão em `docs/ACHADOS_INDICES_MORTOS.md`.

---

## 1. Os 10 experimentos

**Base de parâmetros: Xiao et al. (2024)** em todos os motores (ver §3).

### 1.1 Principais (6): 24 h por cenário

| # | Motor | Cenário | O que é | Branch | Situação |
|---|---|---|---|---|---|
| 1 | Weaviate | `w_default` | com churn | `exp/weaviate-24h` | **feito** (`data/xiao_gist/w24_pdfs_s42`) |
| 2 | Weaviate | `w_control` | sem churn | `exp/weaviate-24h` | **feito** |
| 3 | Qdrant | `q_default` | com churn | `exp/qdrant-24h` | a rodar: `run_q24.sh` |
| 4 | Qdrant | `q_control` | sem churn | `exp/qdrant-24h` | a rodar: `run_q24.sh` |
| 5 | hnswlib | `h_default` | com churn | `exp/hnswlib-24h` | a rodar: `run_h24.sh` |
| 6 | hnswlib | `h_control` | sem churn | `exp/hnswlib-24h` | a rodar: `run_h24.sh` |

### 1.2 Rejuvenescimento (3): a cada 2 h, por 24 h

| # | Motor | Script | Branch |
|---|---|---|---|
| 7 | Weaviate | `run_rejuv.sh` | `exp/weaviate-24h` |
| 8 | Qdrant | `run_rejuv_qdrant.sh` | `exp/qdrant-24h` |
| 9 | hnswlib | `run_rejuv_hnswlib.sh` | `exp/hnswlib-24h` |

### 1.3 Suporte (1)

| # | Motor | Cenário | O que é | Branch |
|---|---|---|---|---|
| 10 | Qdrant | `q_default_thr10k` | igual ao `q_default`, mas com o limiar de indexação **padrão** do Qdrant (10.000 KB); só para conferência, provavelmente fora do artigo | `exp/qdrant-24h` |

**Ordem sugerida** (um de cada vez, nada mais pesado rodando no notebook):

1. `run_q24.sh` (Qdrant, ~48 h)
2. `run_q24.sh SCENARIOS=q_default_thr10k` (suporte, ~24 h)
3. `run_h24.sh` (hnswlib, ~48 h)
4. `run_rejuv.sh` (Weaviate, ~24 h)
5. `run_rejuv_qdrant.sh` (Qdrant, ~24 h)
6. `run_rejuv_hnswlib.sh` (hnswlib, ~24 h)

Total: ~8 dias de máquina para uma semente.

---

## 2. As branches

Todas saem de `claude/xiao-gist-iterations` e compartilham os commits comuns.

```
claude/xiao-gist-iterations
   └── commits comuns (análise, relatórios, métricas extras, este documento)
         ├── exp/weaviate-24h   + fases e rejuvenescimento no runner do Weaviate
         ├── exp/qdrant-24h     + cenários equivalentes, suporte, fases e rejuvenescimento no Qdrant
         └── exp/hnswlib-24h    + cenários equivalentes, fases e rejuvenescimento no hnswlib
```

### 2.1 Comum (está nas três)

| Arquivo | O que é |
|---|---|
| `docs/ACHADOS_INDICES_MORTOS.md` | Achados da rodada w24: índices mortos, provas nos dados e no código do Weaviate |
| `docs/BRANCHES_WEAVIATE_QDRANT.md` | Este documento |
| `data/xiao_gist/w24_pdfs_s42/` | Resultados do w24 (já estavam na base) + `series_temporais.png` |
| `xiao_gist/system_stats.py` | Colunas novas, iguais nos bancos: `*_mmaps`, `*_minflt`, `*_majflt`, `*_cpu_s` |
| `xiao_gist/lib_server.sh` | Inicia o servidor no **próprio cgroup** (§5.3) |
| `xiao_gist/rejuv_report.py` | Relatório do rejuvenescimento periódico (os três motores) |
| `xiao_gist/compare_engines.py` | Comparação dos três motores (e do braço de suporte) |

### 2.2 `exp/weaviate-24h`

| Arquivo | Mudança |
|---|---|
| `xiao_gist/run_weaviate.py` | `--segment-hours`, `--phase-label`, `--no-churn`, `--rebuild`. Sem elas, igual ao w24 |
| `xiao_gist/run_weaviate_conditions.sh` | `EXTRA_ARGS` e início do binário pelo `lib_server.sh` |
| `xiao_gist/run_rejuv.sh` | Experimento 7 |

### 2.3 `exp/qdrant-24h`

| Arquivo | Mudança |
|---|---|
| `xiao_gist/config.py` | Condições `q_default`, `q_control` e `q_default_thr10k`; opção `XG_SEQUENTIAL_QUERIES` |
| `xiao_gist/qdrant_ops.py` | A condição pode trocar o limiar de indexação (usado pelo suporte) |
| `xiao_gist/metrics.py` | `queries_sequential`: mede como o `run_weaviate.py` |
| `xiao_gist/run.py` | Duração, fases, controle sem churn, reconstrução, `done.json`, colunas `engine`/`condition` |
| `xiao_gist/run_conditions.sh` | `DURATION_H`, `NO_WAIT`, `EXTRA_ARGS`, binário pelo `lib_server.sh` |
| `xiao_gist/run_q24.sh` | Experimentos 3, 4 e 10 |
| `xiao_gist/run_rejuv_qdrant.sh` | Experimento 8 |

### 2.4 `exp/hnswlib-24h`

| Arquivo | Mudança |
|---|---|
| `xiao_gist/run_hnswlib.py` | Condições `h_default`/`h_control`, duração, fases, reconstrução, medição sequencial, memória e mapeamentos do processo, checkpoint por tempo. A condição antiga `hnswlib` (controle positivo do v7) continua igual |
| `xiao_gist/run_h24.sh` | Experimentos 5 e 6 |
| `xiao_gist/run_rejuv_hnswlib.sh` | Experimento 9 |

---

## 3. Regras de parâmetros

Os parâmetros se dividem em três tipos, cada um com uma regra:

| Tipo | Exemplos | Regra | Por quê |
|---|---|---|---|
| Estrutura do índice | M, ef de construção, ef de busca, distância | **Iguais nos três, valores do Xiao** | Diferenças de grafo confundiriam a comparação; o Xiao é a referência da hipótese |
| Manutenção | limpeza de tombstones, otimizador, esperar ou não | **Padrão de cada motor, sem esperar antes de medir** | É o que se quer comparar: cada motor como vem |
| Viabilizar a medição | limiar de indexação do Qdrant, `QUERY_MAXIMUM_RESULTS` do Weaviate | **Mudança mínima, declarada** | Sem ela o instrumento não mede o que deveria |

### 3.1 Valores usados × padrão de cada motor

Padrões lidos no código: Qdrant 1.19.1 (`config/config.yaml`), Weaviate
1.40.2 (`entities/vectorindex/hnsw/config.go`). Os valores do Xiao vêm das
anotações do `xiao_gist/config.py`.

| Parâmetro | Usado nos três | Padrão Weaviate | Padrão Qdrant | Padrão hnswlib |
|---|---|---|---|---|
| M | 32 | 32 | 16 | 16 (`init_index`) |
| ef de construção | 600 | 128 | 100 | 200 (`init_index`) |
| ef de busca | 800 | dinâmico (100–500) | não verificado | 10 (`set_ef`) |
| Distância | L2² (Qdrant: Euclid, §3.2) | cosseno | — | — |
| Limiar de indexação | — | não existe | 10.000 KB → **1 KB** (§3.3) | não existe |
| Manutenção | padrão | limpeza a cada 300 s | `deleted_threshold` 0,2, vacuum mín. 1.000 | não há; update no lugar (`replace_deleted`) |

### 3.2 Distância no Qdrant

O Weaviate (`l2-squared`) e o hnswlib (`l2`, que calcula a distância ao
quadrado) usam **L2²**. O Qdrant não oferece L2²; as opções são Cosine,
Euclid, Dot e Manhattan. A mais próxima é **Euclid** (L2, com raiz). Como a
raiz não muda a ordem dos vizinhos, **os resultados de busca, o recall e os
pontos inalcançáveis são os mesmos**; só o valor do `score` muda, e ele não
entra em nenhuma métrica. Os vetores do corpus são normalizados, então
qualquer uma das duas também ordena como o cosseno.

### 3.3 Limiar de indexação do Qdrant

- **Padrão: 10.000 KB.** Um segmento só ganha grafo HNSW acima de ~10 MB de
  vetores. O corpus inteiro tem ~10,5 MB (6.990 × 384 × 4 bytes), dividido em
  vários segmentos. Com o padrão, o Qdrant provavelmente faria **só busca
  exata**, sem grafo: não seria uma comparação de HNSW.
- **Usado: 1 KB.** Força o HNSW, como acontece naturalmente em coleções
  grandes. Efeito colateral a declarar: o Qdrant indexa os pontos novos quase
  de imediato; numa coleção grande e padrão eles esperariam num segmento sem
  índice. O otimizador trabalha mais do que em produção, o que pode favorecer
  o Qdrant.
- **Experimento 10 (suporte):** o mesmo `q_default` com o limiar padrão,
  para conferir esse raciocínio com dados.

### 3.4 O ef alto não esconde degradação

O ef = 800 foi calibrado para 1 milhão de pontos; aqui o corpus tem 7 mil. A
escada de ef do w24 mostra que, mesmo no menor ef possível (100, porque o
Weaviate usa no mínimo o tamanho do limite), o recall@100 não cai em 24 h
(0,9778 → 0,9787; controle 0,9773). A escada continua sendo medida nos três
motores.

---

## 4. Equivalência de métricas

| Métrica comum | Weaviate | Qdrant | hnswlib | Observação |
|---|---|---|---|---|
| Memória residente | `server_rss_mb` | `qdrant_rss_mb` | `client_rss_mb` | psutil; no hnswlib, o processo Python que contém o índice |
| Alocador: alocada | `go_heap_alloc_mb` | `jemalloc_allocated_mb` | — | |
| Alocador: em uso | `go_heap_inuse_mb` | `jemalloc_active_mb` | — | |
| Alocador: retida | `go_heap_idle_mb − go_heap_released_mb` | `jemalloc_retained_mb` | — | aproximado |
| Tamanho do índice | `w_vector_index_size` | `seg_vectors` | `hnsw_element_count` (máx. `hnsw_max_elements`) | grandezas diferentes; compare a tendência |
| Deletados pendentes | `w_tombstones` | `seg_deleted_vectors` | `struct_n_deleted_slots` (a cada 100 it.) | |
| Manutenção executada | `w_tombstone_cleaned_total`, `w_maintenance_ms` | `opt_count_total`, `opt_total_duration_s` | — | contadores |
| Disco | `storage_disk_mb` | `storage_disk_mb` | `index_file_mb` | no hnswlib, o arquivo do índice salvo |
| Threads | `server_threads` | `qdrant_threads` | `proc_threads` | |
| Arquivos abertos | `server_open_files` | `qdrant_open_files` | — | |
| Mapeamentos de memória | `server_mmaps` | `qdrant_mmaps` | `proc_mmaps` | `/proc/<pid>/maps` |
| Page faults | `server_minflt`, `server_majflt` | `qdrant_minflt`, `qdrant_majflt` | `proc_minflt`, `proc_majflt` | `/proc/<pid>/stat` |
| CPU do processo (s) | `server_cpu_s` | `qdrant_cpu_s` | `proc_cpu_s` | |
| Memória do cgroup | `container_*` | `container_*` | — | só com cgroup próprio (§5.3) |
| Grafo (Xiao) | — | — | `struct_*` (in-degree zero, BFS) | só o hnswlib permite ler o grafo |
| Qualidade e desempenho | `recall_at_*`, `query_time_avg_ms`, `lat_*`, `unreach_*`, `self_*`, `*_ms_per_point`, `iter_wall_s` | mesmas | mesmas | mesmo cálculo |

**O w24 (semente 42) não tem as colunas novas** (mapeamentos, page faults,
CPU) e rodou sem cgroup próprio. A comparação com ele usa só o que todos têm.

---

## 5. Protocolo de execução (no notebook)

### 5.1 Preparação (uma vez)

```bash
cd ~/pesquisas/laboratorios/rag-aging-experiment
git fetch origin
source .venv-xiao/bin/activate
pip install -r requirements.txt          # qdrant-client, weaviate-client, hnswlib
podman stop qdrant-aging 2>/dev/null     # container do v6, se estiver ligado (porta 6333)
pkill -x weaviate 2>/dev/null
ls data/datasets/pdfs/pdfs_base.fvecs    # dataset já gerado
```

**Binário do Qdrant 1.19.1** (mesma versão do v6/v7), da página de releases do
Qdrant no GitHub (arquivo Linux x86_64, `qdrant-x86_64-unknown-linux-gnu.tar.gz`;
confira o nome na página):

```bash
mkdir -p ~/servicos/qdrant-bin && cd ~/servicos/qdrant-bin
tar xzf ~/Downloads/qdrant-x86_64-unknown-linux-gnu.tar.gz
./qdrant --version
cd -
```

### 5.2 Ensaios curtos (obrigatórios antes das rodadas longas)

```bash
git checkout exp/qdrant-24h
./xiao_gist/run_q24.sh DURATION_H=0.1 NAME=q_teste
./xiao_gist/run_q24.sh DURATION_H=0.1 NAME=q_teste SCENARIOS=q_default_thr10k
./xiao_gist/run_rejuv_qdrant.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=qrejuv_teste

git checkout exp/hnswlib-24h
./xiao_gist/run_h24.sh DURATION_H=0.1 NAME=h_teste
./xiao_gist/run_rejuv_hnswlib.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=hrejuv_teste

git checkout exp/weaviate-24h
./xiao_gist/run_rejuv.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=rejuv_teste
```

Conferir em cada ensaio:

- bancos: o log diz `iniciado no próprio cgroup` (se disser `AVISO`, ver §5.3);
- `iterations.csv` com a memória e o tamanho do índice preenchidos
  (`qdrant_rss_mb` e `seg_vectors`; `server_rss_mb` e `w_vector_index_size`;
  `client_rss_mb` e `hnsw_element_count`);
- suporte: `coll_indexed_vectors` perto de zero (sem HNSW) confirma o §3.3;
- rejuvenescimento: `phase_events.jsonl` com uma linha por ciclo e o
  `RELATORIO_REJUV.md` gerado.

Depois, apague as pastas de ensaio (`data/xiao_gist/*teste*`).

### 5.3 Cgroup próprio (métricas `container_*`)

No modo binário, o servidor herdava o cgroup da sessão do usuário, e as
métricas `container_*` mediam a sessão inteira (no w24 elas não servem). O
`lib_server.sh` inicia o servidor com `systemd-run --user --scope`, que cria um
cgroup só para ele, como o container do v6. Assim dá para medir a memória de
kernel/slab, o único sinal cumulativo que o Qdrant mostrou no v6.

- `CGROUP_SCOPE=auto` (padrão): usa se funcionar; senão avisa no log e segue.
- `CGROUP_SCOPE=1`: exige. `CGROUP_SCOPE=0`: desliga.
- Numa sessão SSH, se aparecer o aviso: `loginctl enable-linger $USER`.

Isso não muda o comportamento dos bancos, só a contabilidade. O hnswlib não
tem servidor e não usa isso.

### 5.4 Principais e suporte

```bash
git checkout exp/qdrant-24h
tmux new -s exp
./xiao_gist/run_q24.sh                               # experimentos 3 e 4 (~48 h)
./xiao_gist/run_q24.sh SCENARIOS=q_default_thr10k    # experimento 10 (~24 h)

git checkout exp/hnswlib-24h
./xiao_gist/run_h24.sh                               # experimentos 5 e 6 (~48 h)
```

- Saídas: `data/xiao_gist/q24_pdfs_s42/{q_default,q_control,q_default_thr10k}/`
  e `data/xiao_gist/h24_pdfs_s42/{h_default,h_control}/`.
- Se cair, rode o mesmo comando: retoma do checkpoint e mantém o relógio.
- **hnswlib é muito mais rápido por iteração** (sem rede nem servidor):
  espere centenas de milhares de iterações em 24 h e um `iterations.csv` de
  centenas de MB. Compare por milhão de inserções, não por iteração. O
  checkpoint do índice é salvo a cada 5 min; numa retomada, as linhas medidas
  depois dele são refeitas (o script remove as antigas do CSV).
- **Pool de deleção (protocolo do Xiao):** pontos que ficam inalcançáveis
  saem do sorteio para sempre. Se no hnswlib muitos ficarem inalcançáveis, as
  últimas horas podem ter menos deleções por iteração; a coluna
  `n_available_pool` mostra isso. Se o pool zerar, a execução termina com
  `pool_exhausted`.

### 5.5 Rejuvenescimento a cada 2 h (experimentos 7, 8 e 9)

```bash
git checkout exp/weaviate-24h && ./xiao_gist/run_rejuv.sh
git checkout exp/qdrant-24h   && ./xiao_gist/run_rejuv_qdrant.sh
git checkout exp/hnswlib-24h  && ./xiao_gist/run_rejuv_hnswlib.sh
```

Cada ciclo:

1. **Bancos:** o servidor é parado e iniciado de novo. **hnswlib:** um
   processo novo carrega o índice salvo (o equivalente a reiniciar).
2. `MODE=rebuild` (padrão): a coleção/índice é apagado e reconstruído com os
   mesmos chunks e ids. O tempo disso fica em `phase_events.jsonl` e **não**
   conta nas 2 h do ciclo.
3. Churn por 2 h, igual ao cenário principal (o sorteio continua de onde parou).

`MODE=restart` (só reiniciar) separa os dois efeitos; rode depois, se houver
tempo. O relatório põe por baixo, em cinza, a execução contínua do mesmo motor.

**Os 2 h são suficientes?**

- **Weaviate: sim.** As 2 primeiras horas foram as de crescimento mais rápido
  no w24 (+38 MB/h). Use médias por ciclo: a memória oscila até ±100 MB entre
  iterações por causa do coletor de lixo.
- **Qdrant: curto.** No v6, a memória do Qdrant levou ~3 h para estabilizar
  depois de cada início; com ciclos de 2 h, cada ciclo pode terminar no
  aquecimento. Interprete junto com as 2 primeiras horas do q24; se ficar
  ambíguo, repita com `CYCLE_H=6`.
- **hnswlib: sim, para o grafo.** O índice não cresce (posições reaproveitadas),
  mas os pontos inalcançáveis do Xiao se acumulam com o número de iterações, e
  o hnswlib faz muitas por hora.

### 5.6 Comparação

`run_q24.sh` e `run_h24.sh` geram a comparação ao final. Manualmente:

```bash
python -m xiao_gist.compare_engines --weaviate data/xiao_gist/w24_pdfs_s42 \
    --qdrant data/xiao_gist/q24_pdfs_s42 --hnswlib data/xiao_gist/h24_pdfs_s42
python -m xiao_gist.rejuv_report --run-name rejuv2h_pdfs_s42 \
    --continuous data/xiao_gist/w24_pdfs_s42/w_default/iterations.csv
```

Os dados de cada experimento ficam na branch onde ele rodou. Para comparar
tudo num lugar só, copie as pastas `data/xiao_gist/<execução>/` (ou os
`.tar.gz` que os scripts geram) para uma mesma branch.

### 5.7 Réplicas

Repetir com `SEED=43` e `SEED=44` nos três motores (`run_24h.sh`,
`run_q24.sh`, `run_h24.sh`).

---

## 6. O que cada resultado significaria

| Resultado | Leitura |
|---|---|
| hnswlib com memória estável e inalcançáveis crescendo | Reproduz o Xiao no nosso corpus: dano no grafo, sem acúmulo de memória (posições reaproveitadas) |
| Weaviate com memória crescendo e recall estável | Aging de recursos por ids não reaproveitados (achado do w24) |
| Qdrant estável em memória e recall | O otimizador funciona como rejuvenescimento contínuo |
| Qdrant também crescendo | O acúmulo é mais geral; investigar o mecanismo |
| Rejuvenescimento com recuperação ~100 % e início de ciclo estável | Aging com rejuvenescimento confirmado (a definição da proposta) |
| Recuperação só com `rebuild`, não com `restart` | O estado acumulado está persistido; reiniciar não basta |
| Suporte sem grafo (`coll_indexed_vectors` ~0) | Confirma que o limiar padrão tiraria o HNSW da comparação |

---

## 7. O que foi testado e o que não foi

- **Testado aqui (Windows):** sintaxe de todos os scripts; `run.py` (Qdrant)
  de ponta a ponta com o cliente em memória do `qdrant-client`;
  `run_hnswlib.py` de ponta a ponta com um hnswlib falso de busca exata (o
  hnswlib real não instala nesta máquina): duração, ciclos, reconstrução,
  retomada sem duplicar linhas, controle sem churn; `rejuv_report.py` e
  `compare_engines.py` com os dados reais do w24.
- **Não testado:** nada rodou contra Qdrant, Weaviate ou hnswlib reais depois
  das mudanças. A telemetria do Qdrant, o `systemd-run`, o
  `hnsw_graph.metrics` e o limiar padrão do suporte só podem ser confirmados
  no notebook. Por isso os ensaios da §5.2 são obrigatórios.

---

## 8. Campanha 2: parâmetros de fábrica (`XG_PROFILE=padrao`)

A 1ª campanha (seções 1 a 7) usou os parâmetros de Xiao et al. em todos os
motores. A pedido do orientador, a 2ª campanha repete os mesmos cenários com
**cada motor na configuração de fábrica**. O código das duas é o mesmo; o que
muda é a variável `XG_PROFILE` (ver `xiao_gist/config.py`).

| Parâmetro | `xiao` (1ª campanha) | `padrao` (2ª campanha) |
|---|---|---|
| M | 32 | não enviado: Weaviate 32, Qdrant 16, hnswlib 16 |
| ef de construção | 600 | não enviado: Weaviate 128, Qdrant 100, hnswlib 200 |
| ef de busca | 800 | não enviado: Weaviate dinâmico, Qdrant = ef de construção, hnswlib 10 |
| Distância | L2 (Qdrant: Euclid) | cosseno (padrão do Weaviate; Qdrant e hnswlib não têm padrão) |
| `full_scan_threshold` do Qdrant | 10 KB | não enviado (10.000 KB) |
| Limiar de indexação do Qdrant | 1 KB | não enviado (10.000 KB, decidido): **sem grafo HNSW neste corpus** |

- Medição igual nas duas: carga do protocolo do Xiao (5 % por iteração),
  verdade exata em L2 (com vetores normalizados, ordena igual ao cosseno),
  escada de ef e busca exaustiva de alcançabilidade com ef explícito.
- **Decisão (29/11/2026): o Qdrant fica no limiar padrão (10.000 KB).** Neste
  corpus (~10,5 MB em vários segmentos) nenhum segmento chega ao limiar, então
  o Qdrant da campanha 2 faz **busca exata, sem grafo HNSW** (já visto no
  `q_default_thr10k` da campanha 1: 0 segmentos indexados em 120.775
  iterações). Os resultados dele medem o Qdrant como vem, não envelhecimento
  de HNSW. Para conferir na rodada: colunas `seg_indexed` e
  `coll_indexed_vectors` em 0.
- Qualquer parâmetro ainda pode ser fixado à parte pela própria variável
  (por exemplo `XG_INDEXING_THRESHOLD_KB=1`), mas isso deixa de ser
  "100 % padrão" e precisa ser declarado.
- **Pastas:** a campanha 2 grava em `results/` (a campanha 1 continua em
  `data/xiao_gist/`), com sufixo `def` no nome da rodada (`w24def_…`,
  `q24def_…`, `h24def_…`). Os scripts escolhem raiz e nome quando
  `PROFILE=padrao`; `XG_OUTPUT_ROOT` sobrescreve a raiz. Rodar um perfil numa
  pasta do outro é bloqueado (`config.check_profile`) antes de apagar qualquer
  arquivo. Checkpoints, `unreachable_sets/` e pacotes `.tar.gz` em `results/`
  ficam fora do git (`.gitignore`).
- O perfil e os parâmetros efetivos vão para o `run_metadata.json`.

Execução (uma por vez, depois que a campanha 1 terminar e for salva):

```bash
./xiao_gist/run_24h.sh PROFILE=padrao        # Weaviate  -> results/w24def_pdfs_s42
./xiao_gist/run_q24.sh PROFILE=padrao        # Qdrant    -> results/q24def_pdfs_s42
./xiao_gist/run_h24.sh PROFILE=padrao        # hnswlib   -> results/h24def_pdfs_s42
```

Faça antes um ensaio curto de cada um (`DURATION_H=0.05 NAME=<motor>def_teste`)
e confira no `run_metadata.json` os parâmetros efetivos.
