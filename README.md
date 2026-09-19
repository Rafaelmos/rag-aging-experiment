# Software aging em RAG sobre Qdrant/HNSW — pipeline experimental (v6)

Pipeline para testar se um sistema RAG em execução prolongada, com atualização
contínua da base de conhecimento, apresenta **software aging** mensurável no
índice vetorial, mesmo com o corpus ativo de tamanho constante.

O trabalho é uma extensão, no nível de sistema, do fenômeno descrito em
*"Enhancing HNSW Index for Real-Time Updates: Addressing Unreachable Points and
Performance Degradation"* (Xiao et al., arXiv:2407.07871). Xiao et al. medem o
fenômeno **dentro do grafo** do `hnswlib` (acesso de caixa branca, contagem
estrutural de nós com in-degree zero). Aqui o objeto é um banco vetorial de
produção (Qdrant), acessível apenas pela API — o que muda tanto os indicadores
disponíveis quanto o que pode ser afirmado a partir deles. Essa distinção deve
ser mantida explícita em qualquer texto derivado deste pipeline.

---

## 1. Os quatro cenários experimentais

| Cenário | Consultas | Atualizações | Corpus ativo | Pergunta |
|---|---|---|---|---|
| `c0_idle` | não | nenhuma | constante | Existe degradação mesmo sem workload externo? |
| `c1_stable` | fixas | nenhuma | constante | Consultas repetidas, sem atualizações, degradam? |
| `c2_steady_churn` | fixas | regulares (k/ciclo) | constante | Inserts/deletes contínuos degradam cumulativamente? |
| `c3_bursty_churn` | fixas | em rajada (média k) | constante | A *forma temporal* do churn influencia a degradação? |

A progressão C0 → C1 → C2 → C3 permite atribuir uma eventual degradação a uma
camada específica: ambiente, consultas, atualizações, ou distribuição temporal
das atualizações.

### Mudança em relação ao v5 (`control` / `artificial` / `natural`)

Os nomes antigos continuam aceitos como aliases (com aviso), mas há uma
mudança de substância, não só de rótulo:

- `control` → `c1_stable` (equivalente; só o nome mudou)
- `artificial` → `c2_steady_churn` (equivalente; só o nome mudou)
- `natural` → **não** é equivalente a `c3_bursty_churn`

O antigo `natural` variava a intensidade do churn por um fator multiplicativo,
o que fazia seu **volume total** de atualizações divergir do `artificial`. Nas
execuções de 6h isso foi medido: 124.244 itens contra 95.990 (+29,4%), com gap
final 90,5% maior. Ou seja, a diferença entre os dois modos não podia ser
atribuída à forma temporal do churn, porque o volume também diferia —
confundidor clássico.

Em `c3_bursty_churn`, o padrão de rajada tem média **igual** ao k constante de
`c2_steady_churn`, e `scenarios.py` **recusa executar** se essa igualdade não
valer. Os dois cenários passam a diferir apenas pela distribuição temporal.

> Consequência prática: dados do v5 não são comparáveis 1:1 com os do v6 no
> eixo `natural` vs `c3`. As execuções `control`/`artificial` do v5 continuam
> comparáveis com `c1`/`c2`, desde que ambiente e corpus sejam os mesmos.

---

## 2. Indicadores coletados

| Camada | Métricas | Papel |
|---|---|---|
| Primária — aging | `indexed_vector_excess`, `deleted_vectors_total`, `total_optimized_points`, `storage_disk_mb`, `segments_count`, `plain_segments`, `qdrant_rss_mb`, latência de `delete`/`insert` | detectar acúmulo e degradação do mecanismo de atualização |
| Secundária — retrieval | latência de `query` (p50/p95/p99), `recall_at_k`, `sentinel_retrieval_failure_rate` | verificar se o acúmulo chega a afetar a recuperação |
| Contexto | `points_count`, `system_cpu_pct`, `system_mem_used_pct`, `status`, `optimizer_status` | controlar fatores externos e interpretar o resto |

### Estado interno por segmento (novo no v6)

O endpoint `/telemetry?details_level=6` do Qdrant expõe, por segmento, o que a
API de coleção não mostra — e o collector agora coleta:

| Coluna | O que é |
|---|---|
| `deleted_vectors_total` | soma de `num_deleted_vectors`: vetores marcados como deletados **ainda presentes** nos segmentos |
| `deleted_deferred_total` | pontos deletados com remoção adiada |
| `total_optimized_points` | contador **cumulativo** de pontos processados pelo otimizador — mede o trabalho de manutenção que o churn impõe |
| `plain_segments` / `indexed_segments` | segmentos sem índice HNSW vs. com índice |
| `segment_ram_mb` / `segment_disk_mb` | uso reportado por segmento |

Isso muda o estatuto do indicador principal: `deleted_vectors_total` permite
**testar** a interpretação de `indexed_vector_excess` como resíduo, em vez de
assumi-la. Se as duas séries se movem juntas, a leitura fica sustentada
empiricamente; se divergem, a interpretação precisa ser revista — e isso é um
resultado por si só.

> O formato do `/telemetry` não é uma API estável documentada e pode mudar
> entre versões do Qdrant. O parsing é defensivo: qualquer falha devolve campos
> vazios em vez de derrubar a execução. Registre a versão do Qdrant junto dos
> dados (os metadados de execução já fazem isso).

Três ressalvas que devem acompanhar qualquer relato destes dados:

1. **`indexed_vector_excess` = `indexed_vectors_count − points_count`** continua
   sendo um indicador operacional de estado interno, **não** uma contagem de
   tombstones — a API não expõe tombstones sob esse nome. O que mudou no v6 é
   que agora existe `deleted_vectors_total` para confrontá-lo. Até que essa
   comparação seja feita nos dados reais, a leitura do excess como "versões
   antigas aguardando compactação" permanece interpretação.

2. **`sentinel_retrieval_failure_rate` é um proxy comportamental**, não a
   métrica estrutural de Xiao et al. Eles contam nós com in-degree zero no
   grafo; aqui se mede se um artigo nunca tocado pelo churn deixa de se
   auto-encontrar no top-1 de uma busca aproximada. Relacionado, não idêntico.

3. **`qdrant_rss_mb` cresce também sem churn.** Nas execuções de 6h ele subiu
   no controle, onde não há nenhuma escrita — reflete comportamento de processo
   de longa duração (alocador), não o fenômeno específico. Use-o apenas como
   indicador secundário, e sempre em comparação com C0/C1.

---

## 3. Instalação — Linux (Fedora, Podman)

### 3.1 Qdrant isolado para o experimento

Rodar o Qdrant do laboratório separado de qualquer outro Qdrant da máquina,
em porta e storage próprios, evita que dados ou carga externos contaminem a
medição:

```bash
mkdir -p ~/servicos/qdrant-aging/storage

podman run -d \
  --name qdrant-aging \
  -p 127.0.0.1:6334:6333 \
  -v ~/servicos/qdrant-aging/storage:/qdrant/storage:Z \
  docker.io/qdrant/qdrant:v1.19.1

curl -s http://127.0.0.1:6334/ | jq .
```

A resposta deve trazer `"version": "1.19.1"`.

> **Container rootless não sobe sozinho após reboot.** Se a máquina reiniciar,
> rode `podman start qdrant-aging` antes de qualquer coisa — do contrário o
> `ingest.py` falha com `Connection refused`. Para evitar isso numa campanha
> longa, gere um serviço de usuário:
> ```bash
> podman generate systemd --name qdrant-aging --new --files
> mkdir -p ~/.config/systemd/user && mv container-qdrant-aging.service ~/.config/systemd/user/
> systemctl --user enable --now container-qdrant-aging.service
> loginctl enable-linger "$USER"   # permite rodar sem sessão aberta
> ```

### 3.2 Ambiente Python

```bash
cd ~/pesquisas/laboratorios/rag-aging-experiment
python -m venv .venv-aging
source .venv-aging/bin/activate
pip install -r requirements.txt
```

### 3.3 Variáveis de ambiente

O `config.py` lê host, porta e storage do ambiente — não é preciso editar
código para alternar entre máquinas:

```bash
export QDRANT_HOST=127.0.0.1
export QDRANT_PORT=6334
export QDRANT_STORAGE_DIR="$HOME/servicos/qdrant-aging/storage"
```

Coloque essas três linhas num `env-aging.sh` e faça `source env-aging.sh` em
**cada terminal** usado no experimento.

### 3.4 Evitar suspensão durante execuções longas

```bash
# desativa suspensão automática enquanto durar a campanha
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
# reverter depois:  systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

Se for rodar pelo terminal com risco de a sessão cair, use `tmux`:

```bash
sudo dnf install -y tmux
tmux new -s aging          # ctrl+b d para desanexar, tmux attach -t aging para voltar
```

---

## 4. Instalação — Windows

### 4.1 Qdrant nativo (sem Docker)

1. Baixe `qdrant-x86_64-pc-windows-msvc.zip` de
   `https://github.com/qdrant/qdrant/releases/tag/v1.19.1`
2. Extraia em `C:\qdrant\`
3. No PowerShell, dentro dessa pasta:
   ```powershell
   .\qdrant.exe
   ```
4. Em outro PowerShell, confirme:
   ```powershell
   Invoke-RestMethod http://127.0.0.1:6333/
   ```
   Use a porta **6333** (REST). A 6334 é gRPC e não responde a HTTP simples.

Deixe esse terminal aberto durante todo o experimento. O storage fica em
`C:\qdrant\storage`.

### 4.2 Ambiente Python

```powershell
cd C:\Users\<usuario>\Documents\rag-aging-experiment
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Se o PowerShell bloquear a ativação:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

### 4.3 Variáveis de ambiente

```powershell
$env:QDRANT_HOST = "127.0.0.1"
$env:QDRANT_PORT = "6333"
$env:QDRANT_STORAGE_DIR = "C:\qdrant\storage"
```

> Use sempre o IP literal `127.0.0.1`, nunca `localhost`. Em Windows, resolver
> o nome pode tentar IPv6 antes de cair para IPv4, somando ~2 segundos fixos a
> **toda** chamada de API — suficiente para mascarar completamente qualquer
> sinal de latência. Isso foi diagnosticado numa execução real de 3h do v4.

### 4.4 Evitar suspensão

`Configurações` → `Sistema` → `Energia` → suspender após: **Nunca**.
Em notebook, também `Painel de Controle` → `Opções de Energia` → ao fechar a
tampa: **Não fazer nada**. Convém pausar atualizações automáticas do Windows,
que podem reiniciar a máquina sozinhas no meio de uma execução de 24h.

> **Limitação conhecida no Windows:** numa execução de 6h, a varredura de disco
> do collector colidiu com o otimizador do Qdrant renomeando arquivos de
> segmento, gerando ~468 medições em `status=red` ("Failed to remove segment...
> Acesso negado, os error 5") e inflando artificialmente o crescimento de
> `storage_disk_mb` no trecho final. O v6 reduz a frequência dessa varredura
> (`STORAGE_CHECK_EVERY_N_POLLS`), o que mitiga mas não elimina o risco.
> **Para o experimento principal, prefira Linux** — não porque Linux "envelhece
> menos", mas para eliminar o sistema de arquivos como variável de confusão.

---

## 5. Corpus

Coloque os PDFs em `data/pdfs/`. O `ingest.py` particiona os **artigos** (não os
chunks) em três grupos, com seed fixa (`PARTITION_RANDOM_SEED`), de modo que
todos os cenários partam exatamente da mesma partição:

- **sentinela** (`SENTINEL_FRACTION`, 10%) — indexados, nunca tocados pelo churn
- **reservatório** (`RESERVOIR_FRACTION`, 20%) — embutidos mas fora do índice
  inicial; entram e saem durante o churn
- **ativos** (restante) — indexados, sujeitos a substituição

O churn troca **artigos reais completos** entre índice e reservatório, em ciclo
fechado (o que sai volta e pode ser readmitido). O corpus permanece semântico
do começo ao fim da execução.

> O reservatório precisa comportar o **maior lote** do cenário. Com o padrão de
> rajada default (máximo 4 artigos) e 246 artigos no corpus, o reservatório tem
> ~49 — folga suficiente. Se for menor, o workload avisa e contabiliza os lotes
> truncados, porque truncamento silencioso reintroduziria o confundidor de
> volume entre C2 e C3.

Para validar a mecânica sem corpus real: `python make_synthetic_pdfs.py`.

---

## 6. Conjunto de consultas

`data/queries.json` traz consultas reais do domínio do corpus (software aging,
rejuvenation, concept drift), em inglês. O **mesmo arquivo** alimenta o
workload (série de latência) e o collector (recall@k).

No v5, ambos geravam texto sintético aleatório — vocabulário de 13 palavras em
português — contra um corpus de artigos científicos em inglês. Um embedding de
texto aleatório cai numa região arbitrária do espaço vetorial e o top-k
devolvido é praticamente insensível ao estado do índice, o que ajuda a explicar
o `recall_at_k` saturado em 1,0 por horas seguidas. Se você trocar o corpus de
domínio, **troque também este arquivo**.

---

## 7. Protocolo de execução

Para cada cenário, nesta ordem, sem reboot entre eles:

```text
RESET (ingest --recreate) → VALIDAÇÃO → COLLECTOR + WORKLOAD → ENCERRAMENTO
```

Regra fixa: **nunca** rodar `ingest.py --recreate` durante uma execução.

### Linux — exemplo completo de um cenário

```bash
source env-aging.sh
source .venv-aging/bin/activate

# 1) reset
python ingest.py --recreate

# 2) validação — espera o índice ficar green e indexed == points
python validate.py

# 3) terminal A: collector
python collector.py \
  --scenario c2_steady_churn \
  --duration 86400 \
  --out data/metrics_c2_24h.csv

# 4) terminal B: workload
python workload.py \
  --scenario c2_steady_churn \
  --duration 86400 \
  --latency-out data/query_latency_c2_24h.csv
```

### Windows — mesmo cenário

```powershell
python ingest.py --recreate
python validate.py

# terminal A
python collector.py --scenario c2_steady_churn --duration 86400 --out data\metrics_c2_24h.csv

# terminal B
python workload.py --scenario c2_steady_churn --duration 86400 --latency-out data\query_latency_c2_24h.csv
```

Repita para `c0_idle`, `c1_stable` e `c3_bursty_churn`. `86400` = 24h;
`21600` = 6h; `1800` = 30 min (piloto).

> **Duração e período da rajada:** para que C2 e C3 tenham volume de churn
> exatamente igual, a duração deve cobrir um número inteiro de períodos do
> padrão (10 ciclos × `CYCLE_INTERVAL_SECONDS` = 20s). Em execuções longas a
> diferença residual é desprezível (<0,01% em 24h), mas o número real de
> artigos churnados fica registrado nos metadados de cada execução.

### Retomada após interrupção

Se a execução cair (queda de energia, reboot), **não** rode `ingest --recreate`
— isso descartaria o churn já acumulado. Basta reexecutar `workload.py` e
`collector.py` com a duração restante. O workload reconstrói o estado
ativo/reservatório a partir do Qdrant e do `reservoir.pkl` (regravado a cada
ciclo), detecta inconsistências de uma retomada e corrige sozinho.

---

## 8. Saídas

```text
data/metrics_<cenário>.csv        # série temporal do collector
data/query_latency_<cenário>.csv  # uma linha por operação do workload
data/run_metadata/*.json          # ambiente, versões, parâmetros e seeds de cada execução
```

Os metadados são gravados por processo (workload e collector) no início e
completados no fim com duração real, ciclos executados e lotes truncados.
Registram versão do Qdrant, SO, CPU/RAM, versões de biblioteca e todos os
parâmetros do experimento — é o que sustenta a reprodutibilidade dos resultados.

### Alinhamento entre os dois CSVs

Os processos rodam em relógios independentes, então `metrics_*.csv` tem
`poll_idx` (contagem própria do collector) e **não** um `cycle`. A junção
correta é por timestamp:

```python
import pandas as pd
m = pd.read_csv("data/metrics_c2_24h.csv").sort_values("timestamp")
q = pd.read_csv("data/query_latency_c2_24h.csv").sort_values("timestamp")
aligned = pd.merge_asof(m, q, on="timestamp", direction="nearest")
```

---

## 9. Critério de decisão

Não basta um indicador se mover. O critério proposto para este estudo (é um
critério operacional definido aqui, não uma definição universal de aging):

- **A — aging observável:** ≥2 indicadores primários com tendência
  significativa na direção de degradação, ausente em C0/C1, sustentada na
  segunda metade da execução, **e** com efeito em pelo menos um indicador
  secundário (latência de consulta ou recall).
- **B — aging interno sem impacto externo:** mesma condição nos primários, sem
  efeito nos secundários. Resultado positivo e interessante por si só, não nulo.
- **C — sem aging observável:** nenhum primário com tendência significativa.
  Também é resultado válido — especialmente se o volume de churn alcançado for
  alto em relação ao corpus, o que permitiria discutir a diferença entre o
  comportamento do `hnswlib` (Xiao et al.) e o de um banco de produção.

Sugestão de análise: Mann-Kendall para tendência monotônica, regressão com erro
robusto a autocorrelação para magnitude, e comparação de inclinações contra
C0/C1 — sempre reportando a diferença **em relação ao controle**, nunca o valor
absoluto isolado.

---

## 10. Parâmetros ajustáveis (`config.py`)

| Parâmetro | Efeito |
|---|---|
| `CHURN_DOCS_PER_CYCLE` | k de C2 e média-alvo de C3 (unidade: **artigos**, não chunks) |
| `CHURN_BURST_PATTERN` | forma da rajada de C3; a média **deve** ser igual a k |
| `CYCLE_INTERVAL_SECONDS` | ritmo dos ciclos |
| `RESERVOIR_FRACTION` | tamanho do reservatório; precisa comportar o maior lote |
| `SENTINEL_FRACTION` | população do teste de auto-alcançabilidade |
| `OPTIMIZER_DELETED_THRESHOLD`, `OPTIMIZER_VACUUM_MIN_VECTOR_NUMBER` | política de limpeza — variável independente natural para uma futura condição de rejuvenescimento |
| `RECALL_QUERY_COUNT`, `RECALL_K` | profundidade da checagem de recall |
| `PARTITION_RANDOM_SEED` | fixa a partição sentinela/reservatório/ativos entre cenários |
| `CHURN_RANDOM_SEED` | fixa as escolhas de churn; varie entre réplicas |

### Réplicas e generalização

Manter a partição fixa (`PARTITION_RANDOM_SEED`) isola o churn como única
diferença **dentro** de um bloco de cenários — isso fortalece a comparação
C0/C1/C2/C3. Não substitui replicação: para falar de generalidade, repita o
bloco inteiro com outra seed (e, se possível, outro corpus ou outros parâmetros
de HNSW) e verifique se o padrão se repete. Xiao et al. fazem isso repetindo o
mesmo protocolo em quatro datasets, não variando parâmetros dentro de um
experimento.

---

## 11. Armadilhas já diagnosticadas neste pipeline

| Sintoma | Causa | Situação |
|---|---|---|
| Toda operação leva ~2s, igual em todos os cenários | `localhost` resolvendo IPv6 antes de IPv4 no Windows | corrigido — `QDRANT_HOST=127.0.0.1` |
| `indexing_threshold=0` e o HNSW nunca é construído | Qdrant trata 0 como "desligado", não como "sempre indexa" | corrigido — valor mínimo real é 1 |
| `full_scan_threshold=0` rejeitado pela API | mínimo aceito é 10 | corrigido |
| `TypeError: TextEncodeInput...` no meio do ingest | PDFs LaTeX com fonte sem mapeamento Unicode completo | corrigido — `sanitize_text()` + isolamento por chunk |
| `ReadTimeout` derrubando execução longa | timeout de cliente baixo, sem retry | corrigido — `resilience.py` + timeout 30s + coluna `success` |
| `FileNotFoundError` na varredura de disco | corrida com o otimizador criando/apagando temporários | corrigido |
| `status=red`, "Acesso negado (os error 5)" | varredura de disco colidindo com rename de segmento no Windows | mitigado — varredura menos frequente; preferir Linux |
| C2 e C3 com volumes de churn diferentes | fator multiplicativo do antigo `natural` | corrigido — média do padrão validada contra k |
| `recall_at_k` saturado em 1,0 | consultas sintéticas sem relação com o corpus | corrigido — `data/queries.json` com consultas de domínio |
| Corpus real diluído por texto sintético em minutos | churn inseria `random_text()` | corrigido no v5 — churn troca artigos reais via reservatório |
