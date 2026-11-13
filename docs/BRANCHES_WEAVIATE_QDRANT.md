# Branches Weaviate e Qdrant: protocolo de execução

> Como estão organizadas as duas branches da comparação Weaviate × Qdrant, o
> que roda em cada uma, como executar no notebook e como comparar. Os achados
> que motivaram tudo isto estão em `docs/ACHADOS_INDICES_MORTOS.md`.

---

## 1. Resumo

| | Experimento principal (24 h por cenário) | Experimento extra (rejuvenescimento a cada 2 h) |
|---|---|---|
| **Weaviate** (`exp/weaviate-24h`) | **Já feito**: `data/xiao_gist/w24_pdfs_s42` (w_default × w_control). Não precisa rodar de novo. | A rodar: `./xiao_gist/run_rejuv.sh` |
| **Qdrant** (`exp/qdrant-24h`) | A rodar: `./xiao_gist/run_q24.sh` (q_default × q_control) | A rodar: `./xiao_gist/run_rejuv_qdrant.sh` |

**Ordem sugerida:** (1) `run_q24.sh` no Qdrant, ~48 h; (2) `run_rejuv.sh` no
Weaviate, ~24 h; (3) `run_rejuv_qdrant.sh` no Qdrant, ~24 h. Um de cada vez,
sem os dois servidores ligados ao mesmo tempo.

---

## 2. As branches

As duas saem de `claude/xiao-gist-iterations` e compartilham um commit comum.

```
claude/xiao-gist-iterations
   └── commit comum (análise, relatórios, métricas extras, este documento)
         ├── exp/weaviate-24h   + fases e rejuvenescimento no runner do Weaviate
         └── exp/qdrant-24h     + cenários equivalentes, fases e rejuvenescimento no runner do Qdrant
```

### 2.1 Commit comum (está nas duas)

| Arquivo | O que é |
|---|---|
| `docs/ACHADOS_INDICES_MORTOS.md` | Achados da rodada w24: índices mortos, provas nos dados e no código do Weaviate |
| `docs/BRANCHES_WEAVIATE_QDRANT.md` | Este documento |
| `data/xiao_gist/w24_pdfs_s42/plot_series_temporais.py` e `series_temporais.png` | Séries brutas da rodada w24 |
| `xiao_gist/system_stats.py` | Novas colunas, iguais para os dois motores: `*_mmaps`, `*_minflt`, `*_majflt`, `*_cpu_s` |
| `xiao_gist/lib_server.sh` | Inicia o servidor no **próprio cgroup** (ver §5.3) |
| `xiao_gist/rejuv_report.py` | Relatório do rejuvenescimento periódico (funciona com os dois motores) |
| `xiao_gist/compare_engines.py` | Comparação Weaviate × Qdrant nos cenários equivalentes |

### 2.2 `exp/weaviate-24h`

| Arquivo | Mudança |
|---|---|
| `xiao_gist/run_weaviate.py` | Opções `--segment-hours`, `--phase-label`, `--no-churn`, `--rebuild`. Sem elas, comportamento igual ao do w24 |
| `xiao_gist/run_weaviate_conditions.sh` | `EXTRA_ARGS` (repassa as opções) e início do binário pelo `lib_server.sh` |
| `xiao_gist/run_rejuv.sh` | Experimento extra: rejuvenescimento a cada `CYCLE_H` horas |

### 2.3 `exp/qdrant-24h`

| Arquivo | Mudança |
|---|---|
| `xiao_gist/config.py` | Condições `q_default` e `q_control`; opção `XG_SEQUENTIAL_QUERIES` |
| `xiao_gist/metrics.py` | `queries_sequential`: mede recall, tempo e latências como o `run_weaviate.py` |
| `xiao_gist/run.py` | `--duration-hours`, `--segment-hours`, `--phase-label`, `--no-churn`, `--rebuild`, `done.json`, colunas `engine` e `condition` |
| `xiao_gist/run_conditions.sh` | `DURATION_H`, `NO_WAIT`, `EXTRA_ARGS` e início do binário pelo `lib_server.sh` |
| `xiao_gist/run_q24.sh` | Experimento principal do Qdrant (equivalente ao `run_24h.sh`) |
| `xiao_gist/run_rejuv_qdrant.sh` | Experimento extra no Qdrant (espelho do `run_rejuv.sh`) |

---

## 3. Experimento principal: o que é igual e o que é diferente

### 3.1 Regras iguais nos dois motores

| Item | Valor |
|---|---|
| Dataset | `data/datasets/pdfs`: 6.990 chunks MiniLM 384 d, 60 consultas, verdade exata em cache |
| Carga | Protocolo do Xiao: a cada iteração, 5 % (349) dos chunks ainda alcançáveis são deletados e reinseridos com o mesmo vetor e id alternando entre `i` e `i+N` |
| Sorteio | Semente 42 (mesma sequência de deleções) |
| Índice | M = 32, ef de construção = 600, ef de busca = 800, distância euclidiana (L2² no Weaviate) |
| HNSW de fato | Weaviate sempre usa HNSW; no Qdrant a indexação é forçada (`indexing_threshold` = 1 KB) para os pontos não ficarem em busca por força bruta |
| Duração | 24 h por cenário, pelo relógio |
| Controle | Mesmo motor e mesmas medições, sem churn (`w_control`, `q_control`) |
| Medição por iteração | 60 consultas uma a uma (recall@1/10/100, tempo médio, p50/p95/p99), busca exaustiva de alcançabilidade (5 consultas), métricas do servidor e do sistema |
| Autoverificação | 2.000 pontos a cada 10 iterações |
| Escada de ef | a cada 100 iterações |
| Servidor | binário, no mesmo notebook |

### 3.2 O que fica diferente de propósito

Cada motor roda com a **sua manutenção padrão e sem esperar por ela** antes de
medir:

- **Weaviate `w_default`:** limpeza de tombstones a cada 300 s.
- **Qdrant `q_default`:** otimizador padrão (`deleted_threshold` = 0,2,
  `vacuum_min_vector_number` = 1.000).

Esperar o otimizador a cada iteração (como na condição `default` antiga do
v7) seria o equivalente ao `w_cleanup`, não ao `w_default`.

### 3.3 O que não dá para igualar

- **Número de iterações:** cada motor faz quantas conseguir em 24 h. Compare
  por hora **e** por milhão de inserções (o `compare_engines.py` faz os dois).
- **Grandezas internas:** a "capacidade do índice" do Weaviate não existe no
  Qdrant. O equivalente mais próximo é o total de vetores nos segmentos (vivos
  + deletados ainda não limpos). Compare a tendência, não o valor.
- **Execuções em dias diferentes:** o w24 rodou em 06–08/11; o Qdrant vai
  rodar depois. Evite outros processos pesados no notebook durante a rodada.

---

## 4. Equivalência de métricas

| Métrica comum | Weaviate (`iterations.csv`) | Qdrant (`iterations.csv`) | Observação |
|---|---|---|---|
| Memória residente do servidor | `server_rss_mb` | `qdrant_rss_mb` | psutil, mesmo método |
| Alocador: memória alocada | `go_heap_alloc_mb` | `jemalloc_allocated_mb` | Go × jemalloc |
| Alocador: memória em uso | `go_heap_inuse_mb` | `jemalloc_active_mb` | Go × jemalloc |
| Alocador: memória retida | `go_heap_idle_mb − go_heap_released_mb` | `jemalloc_retained_mb` | aproximado |
| Tamanho do índice | `w_vector_index_size` | `seg_vectors` | grandezas diferentes (§3.3) |
| Deletados pendentes | `w_tombstones` | `seg_deleted_vectors` | |
| Manutenção executada | `w_tombstone_cleaned_total`, `w_maintenance_ms` | `opt_count_total`, `opt_total_duration_s` | contadores |
| Pontos vivos | `coll_points`, `w_object_count` | `coll_points` | |
| Disco | `storage_disk_mb` | `storage_disk_mb` | `du` da pasta de dados |
| Threads, arquivos abertos | `server_threads`, `server_open_files` | `qdrant_threads`, `qdrant_open_files` | psutil |
| Mapeamentos de memória | `server_mmaps` | `qdrant_mmaps` | novo; `/proc/<pid>/maps` |
| Page faults | `server_minflt`, `server_majflt` | `qdrant_minflt`, `qdrant_majflt` | novo; `/proc/<pid>/stat` |
| CPU do servidor (s) | `server_cpu_s` | `qdrant_cpu_s` | novo; psutil |
| Memória do cgroup (anon, page cache, kernel, slab) | `container_*` | `container_*` | só valem com cgroup próprio (§5.3) |
| Qualidade e desempenho | `recall_at_*`, `query_time_avg_ms`, `lat_*`, `unreach_*`, `self_*`, `*_ms_per_point`, `iter_wall_s` | mesmas colunas | mesmo cálculo |

**O w24 (semente 42) não tem as colunas novas** (`*_mmaps`, page faults, CPU)
e rodou sem cgroup próprio. A comparação com ele usa só as métricas que os
dois têm. As réplicas (sementes 43 e 44) terão tudo, nos dois motores.

---

## 5. Protocolo de execução (no notebook)

### 5.1 Preparação (uma vez)

```bash
cd ~/pesquisas/laboratorios/rag-aging-experiment
git fetch origin
source .venv-xiao/bin/activate
pip install -r requirements.txt          # garante qdrant-client e weaviate-client
podman stop qdrant-aging 2>/dev/null     # container do v6, se estiver ligado (porta 6333)
pkill -x weaviate 2>/dev/null            # nenhum Weaviate rodando
ls data/datasets/pdfs/pdfs_base.fvecs    # dataset já gerado
```

**Binário do Qdrant** (o v6 usou container; aqui usamos binário, como o
Weaviate). Baixe a mesma versão do v6/v7, 1.19.1, da página de releases do
Qdrant no GitHub (arquivo para Linux x86_64, `qdrant-x86_64-unknown-linux-gnu.tar.gz`;
confira o nome na página):

```bash
mkdir -p ~/servicos/qdrant-bin && cd ~/servicos/qdrant-bin
tar xzf ~/Downloads/qdrant-x86_64-unknown-linux-gnu.tar.gz
./qdrant --version
cd -
```

### 5.2 Ensaios curtos antes das rodadas longas

Cada ensaio leva poucos minutos e pega erros de ambiente antes de gastar 24 h.

```bash
git checkout exp/qdrant-24h
./xiao_gist/run_q24.sh DURATION_H=0.1 NAME=q_teste
./xiao_gist/run_rejuv_qdrant.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=qrejuv_teste

git checkout exp/weaviate-24h
./xiao_gist/run_rejuv.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=rejuv_teste
```

Conferir em cada ensaio:

- o log diz `iniciado no próprio cgroup` (se disser `AVISO: sem cgroup próprio`, ver §5.3);
- `iterations.csv` tem `qdrant_rss_mb`/`server_rss_mb`, `seg_vectors` (Qdrant) ou `w_vector_index_size` (Weaviate) preenchidos;
- nos ensaios de rejuvenescimento, `phase_events.jsonl` tem uma linha por ciclo e o `RELATORIO_REJUV.md` foi gerado.

Depois, apague as pastas de ensaio (`data/xiao_gist/*teste*`).

### 5.3 Cgroup próprio (métricas `container_*`)

No modo binário, o servidor herdava o cgroup da sessão do usuário, e as
métricas `container_*` mediam a sessão inteira (no w24 elas não servem). Agora
o `lib_server.sh` inicia o servidor com `systemd-run --user --scope`, que cria
um cgroup só para ele, como o container do v6. Assim dá para medir a memória
de kernel/slab, o único sinal cumulativo que o Qdrant mostrou no v6.

- `CGROUP_SCOPE=auto` (padrão): usa se funcionar; senão avisa no log e segue.
- `CGROUP_SCOPE=1`: exige (falha se não der).
- `CGROUP_SCOPE=0`: desliga.

Se o aviso aparecer numa sessão SSH, geralmente falta a sessão de usuário do
systemd: `loginctl enable-linger $USER` resolve. Isso não muda o
comportamento dos bancos, só a contabilidade.

### 5.4 Experimento principal do Qdrant (~48 h)

```bash
git checkout exp/qdrant-24h
tmux new -s q24
./xiao_gist/run_q24.sh            # q_default 24 h, depois q_control 24 h
```

- Saída: `data/xiao_gist/q24_pdfs_s42/q_default/` e `q_control/`.
- Ao final, gera a comparação com o w24 em
  `data/xiao_gist/comparacao_w24_pdfs_s42_x_q24_pdfs_s42/COMPARACAO.md`
  (o w24 já está na pasta `data/` desta branch).
- Se cair, rode o mesmo comando: ele retoma do checkpoint e mantém o relógio.

### 5.5 Experimento extra: rejuvenescimento a cada 2 h (~24 h cada)

```bash
git checkout exp/weaviate-24h
tmux new -s rejuv
./xiao_gist/run_rejuv.sh                 # Weaviate, 12 ciclos de 2 h, MODE=rebuild

git checkout exp/qdrant-24h
./xiao_gist/run_rejuv_qdrant.sh          # Qdrant, 12 ciclos de 2 h, MODE=rebuild
```

Como funciona cada ciclo:

1. O servidor é parado e iniciado de novo (o script espera ele encerrar de fato).
2. No `MODE=rebuild`, a coleção é apagada e recarregada com os mesmos chunks e
   ids; no Qdrant, espera o índice ficar pronto. O tempo da reconstrução fica
   em `phase_events.jsonl` e **não** conta nas 2 h do ciclo.
3. Churn por 2 h, igual ao cenário principal (mesma semente, o sorteio continua
   de onde parou).

`MODE=restart` (só reiniciar, sem reconstruir) é uma variante útil para separar
os dois efeitos; rode depois, se o tempo permitir.

O relatório (`RELATORIO_REJUV.md`, `fig_rejuv.png`) coloca por baixo, em cinza,
a execução contínua do mesmo motor (w24 ou q24), quando ela existe.

### 5.6 Sobre os 2 h: é suficiente?

- **Weaviate: sim.** As 2 primeiras horas foram as de crescimento mais rápido
  no w24 (+38 MB/h; a capacidade passou de ~780 mil posições). Cada ciclo tem
  ~1.800 iterações, então o dente de serra deve ficar claro nas médias. Use
  médias por ciclo, não valores soltos: a memória oscila até ±100 MB entre
  iterações por causa do coletor de lixo.
- **Qdrant: curto.** No v6, a memória do Qdrant levou ~3 h para estabilizar
  depois de cada início. Com ciclos de 2 h, cada ciclo pode terminar ainda no
  aquecimento, e o dente de serra pareceria envelhecimento quando é só o
  aquecimento recomeçando. Além disso, o único sinal cumulativo do v6
  (memória de kernel, ~1,2 MB/h) daria ~2,4 MB por ciclo, abaixo do ruído.
  **Recomendação:** rode com 2 h para a comparação direta, mas interprete
  junto com as 2 primeiras horas do q24 contínuo; se ficar ambíguo, repita com
  `CYCLE_H=6`.
- **Custo:** 11 reinícios e reconstruções em 24 h; cada um leva de segundos a
  poucos minutos, fora do tempo dos ciclos.

### 5.7 Comparação manual

```bash
python -m xiao_gist.compare_engines --weaviate data/xiao_gist/w24_pdfs_s42 --qdrant data/xiao_gist/q24_pdfs_s42
python -m xiao_gist.rejuv_report --run-name rejuv2h_pdfs_s42 --continuous data/xiao_gist/w24_pdfs_s42/w_default/iterations.csv
```

Os dados de cada experimento ficam na branch onde ele rodou. Para comparar
tudo num lugar só, copie as pastas `data/xiao_gist/<execução>/` de uma branch
para a outra (ou use os `.tar.gz` que os scripts geram).

### 5.8 Réplicas

Repetir com `SEED=43` e `SEED=44`, nos dois motores:

```bash
./xiao_gist/run_24h.sh SEED=43          # Weaviate (exp/weaviate-24h)
./xiao_gist/run_q24.sh SEED=43          # Qdrant   (exp/qdrant-24h)
```

---

## 6. O que cada resultado significaria

| Resultado | Leitura |
|---|---|
| Qdrant com memória e tamanho do índice estáveis sob churn, e Weaviate crescendo | O acúmulo é do mecanismo do Weaviate (ids internos sem reaproveitamento), não de bancos HNSW em geral |
| Qdrant também crescendo | O acúmulo é mais geral; investigar o mecanismo do Qdrant |
| Rejuvenescimento do Weaviate com recuperação ~100 % e início de ciclo estável | Envelhecimento com rejuvenescimento confirmado (a definição da proposta) |
| Recuperação só com `rebuild`, não com `restart` | O estado acumulado está persistido; reiniciar não basta |
| Rejuvenescimento do Qdrant sem efeito visível | Esperado se o Qdrant não acumula; serve de controle negativo |

---

## 7. O que foi testado e o que não foi

- **Testado aqui (Windows):** sintaxe de todos os scripts; o `run.py` do
  Qdrant de ponta a ponta com o cliente em memória do `qdrant-client`
  (q_default por duração, fases, reconstrução, retomada na mesma fase sem
  reconstruir de novo, q_control sem churn); `rejuv_report.py` e
  `compare_engines.py` com os dados reais do w24.
- **Não testado:** nada rodou contra servidores reais do Qdrant ou do
  Weaviate depois das mudanças; a telemetria do Qdrant (`seg_vectors`,
  `jemalloc_*`) e o `systemd-run --user --scope` só podem ser confirmados no
  notebook. Por isso os ensaios curtos da §5.2 são obrigatórios.
