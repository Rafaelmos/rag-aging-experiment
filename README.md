# Experimento de software aging em RAG (Qdrant)

Pipeline pra testar a hipótese: RAG em execução contínua, com churn constante de
documentos, pode envelhecer o índice vetorial (HNSW) — acúmulo de segmentos,
crescimento de memória/disco, queda de recall e throughput.

Testado e validado com PDFs sintéticos + embedding mock. Nas suas máquina real
(Windows 11, Ryzen 5 5600G, 32GB RAM, sem GPU) isso roda tranquilo — o modelo de
embedding usado (`all-MiniLM-L6-v2`, ~80MB, CPU-only) é leve; sem GPU não é
limitação nenhuma nessa escala (~250 artigos reais, ~7000 chunks).

## 1. Instalar o Qdrant (sem Docker — binário nativo)

Existe um `.exe` oficial, não precisa de Docker Desktop:

1. Baixe: https://github.com/qdrant/qdrant/releases/latest → procure
   `qdrant-x86_64-pc-windows-msvc.zip`
2. Extraia numa pasta, ex. `C:\qdrant\`
3. Abra o PowerShell nessa pasta e rode:
   ```powershell
   .\qdrant.exe
   ```
4. Confirme que subiu acessando http://localhost:6333/dashboard no navegador.

Se preferir Docker (alternativa, também funciona bem no Windows com Docker
Desktop + WSL2):
```powershell
docker run -p 6333:6333 -p 6334:6334 -v ${PWD}/qdrant_storage:/qdrant/storage qdrant/qdrant
```

## 2. Preparar o ambiente Python

Requer Python 3.10+.

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```

A primeira execução do `sentence-transformers` baixa o modelo do Hugging Face
(precisa de internet nessa hora; depois fica em cache local).

## 3. Colocar os PDFs reais

Coloque seus PDFs em `data/pdfs/`. Se quiser gerar alguns sintéticos pra testar
o encanamento antes de usar os reais:

```powershell
python make_synthetic_pdfs.py
```

## 4. Carga inicial do índice

```powershell
python ingest.py
python ingest.py --recreate    

```

Isso cria a coleção `rag_aging_experiment` com os thresholds de indexação
forçados (`indexing_threshold=1`, `full_scan_threshold=10` — ver `config.py`),
extrai texto dos PDFs, faz o chunking e embute tudo.

**Os artigos (não os chunks) são divididos em três grupos**, sorteados por
`doc_id`:
- **sentinela** (`config.SENTINEL_FRACTION`, default 10%) — indexados, nunca
  tocados pelo churn.
- **reservatório** (`config.RESERVOIR_FRACTION`, default 20%) — embutidos
  agora, mas **não indexados ainda**; salvos em `config.RESERVOIR_FILE`
  (`data/reservoir.pkl`). Entram no índice ao longo do experimento, conforme
  o `workload.py` os admite durante o churn.
- **ativos** (o restante) — indexados normalmente, sujeitos a serem removidos
  e substituídos por artigos do reservatório.

Isso é proposital: o churn troca **artigos reais completos**, não gera texto
sintético — o corpus permanece semanticamente real a execução inteira. (No
desenho anterior, que inseria texto sintético a cada ciclo, um artigo real
tinha meia-vida de ~15 minutos sob churn agressivo — o corpus virava quase
todo sintético em menos de 1h. Ver histórico do projeto se quiser o cálculo.)

Ao final, confira no log: `indexed_vectors_count` deve ficar igual a
`points_count` depois de alguns segundos (o otimizador roda em background —
rode `python -c "from ingest import get_client; import config; print(get_client().get_collection(config.COLLECTION_NAME))"`
de novo se quiser confirmar).

## 5. Rodar o experimento (dois processos em paralelo)

Abra dois terminais (dois PowerShell com o venv ativado):

**Terminal 1 — gerador de carga (consultas + churn):**
```powershell
python workload.py --mode artificial --duration 3600   # 1h, ajuste como quiser
```
Três modos:
- `control` — só consultas, zero churn. **Rode isso primeiro, como linha de
  base** — sem essa referência não dá pra saber se a degradação observada nos
  outros modos vem do churn ou de qualquer outro efeito de ficar rodando.
- `artificial` — churn agressivo em ciclo fixo (pior caso). A cada ciclo, troca
  `CHURN_DELETE_PER_CYCLE` artigo(s) ativo(s) por `CHURN_INSERT_PER_CYCLE`
  artigo(s) do reservatório — o artigo removido volta pro reservatório
  (nunca é descartado, pode voltar ao índice depois).
- `natural` — mesma troca de artigos, mas a quantidade por ciclo varia ao
  longo do tempo (proxy simples de workload shift).

Cada consulta e cada operação de escrita (`delete`/`insert`) tem a latência
cronometrada individualmente e gravada em `data/query_latency.csv`
(timestamp, modo, ciclo, operação, latency_ms, success) — dá pra calcular
p50/p95/p99 e throughput por janela depois, e comparar `control` vs.
`artificial`/`natural` na mesma escala de tempo.

**Retomando após uma interrupção** (ex.: o PC desligar no meio de uma
execução longa): pode simplesmente rodar `workload.py` de novo com a mesma
duração restante, **sem** `ingest.py --recreate` — ele reconstrói o estado
ativo/reservatório direto do Qdrant + do `reservoir.pkl` mais recente (que é
regravado a cada ciclo, não só no ingest). Se detectar inconsistência (um
artigo que o arquivo diz estar no reservatório mas já está ativo no Qdrant —
sinal de retomada), avisa no log e corrige sozinho, sem duplicar conteúdo.

**Terminal 2 — coletor de telemetria:**
```powershell
python collector.py --duration 3600 --qdrant-storage-dir C:\qdrant\storage
```
Ajuste `--qdrant-storage-dir` para a pasta de storage real do seu Qdrant (é
onde ele guarda os dados — usada aqui só para medir uso de disco).

Os scripts geram `data/metrics_timeseries.csv` (estado do índice, sistema,
recall, auto-alcançabilidade) e `data/query_latency.csv` (latência por
operação — `query`, `delete`, `insert` — com `query_id` fixo repetido em todo
ciclo para as consultas, e `n_items` para o nº de chunks envolvidos em cada
operação de escrita). Compare as séries do modo `control` contra
`artificial`/`natural` na mesma janela de tempo para ver se há degradação
progressiva — tanto na latência de consulta quanto na de update.

### Sobre o teste de auto-alcançabilidade (`sentinel_retrieval_failure_rate`)

Baseado no artigo *"Enhancing HNSW Index for Real-Time Updates"* (Xiao et al.,
arXiv:2407.07871), que documenta o **"unreachable points phenomenon"**: pontos
existentes podem ficar estruturalmente presos no grafo HNSW como **dano
colateral** de updates em pontos *vizinhos* — não precisam ser eles mesmos
tocados pelo churn.

Pra isolar esse efeito, `ingest.py` marca uma fração dos documentos iniciais
(`config.SENTINEL_FRACTION`, default 10%) como **sentinela** — nunca são
escolhidos pro churn em `workload.py`. O `collector.py` testa periodicamente
uma amostra de sentinelas buscando cada uma pelo **próprio vetor**: como a
distância de um ponto a si mesmo é zero, ele deveria aparecer trivialmente no
top-1.

**Atenção metodológica**: essa é uma métrica **proxy comportamental**, não a
métrica estrutural do Xiao et al. No paper deles, "unreachable" é definido
diretamente no grafo (nó com in-degree zero em todas as camadas, verificado
por acesso interno ao HNSW). Aqui não temos esse acesso — o Qdrant não expõe
a estrutura do grafo. O que medimos é comportamental: a busca aproximada deixa
de retornar o próprio ponto. É relacionado, mas não idêntico — trate como um
proxy explícito na análise/artigo, não como "a mesma métrica do Xiao et al.".

### Sobre o custo do mecanismo de update: primário vs. auxiliar

`delete` e `insert` (em `query_latency.csv`) são as métricas **primárias** de
custo de update — correspondem ao "update time" do Xiao et al. (No desenho
anterior havia também um `scroll_candidates` auxiliar, pra descobrir quais IDs
deletar; o churn por artigo eliminou essa etapa — o `workload.py` já sabe em
memória quais artigos/pontos estão ativos, sem precisar perguntar ao Qdrant a
cada ciclo.)

Se quiser um custo agregado por ciclo (`delete + insert`) ou contadores
cumulativos de operações, isso é uma soma/cumsum trivial em cima do CSV já
salvo (`df.groupby("cycle")["latency_ms"].sum()` no pandas) — não adicionamos
isso como coluna nova de propósito, pra não inflar o CSV com derivações que
são triviais na análise.

### Sobre alinhar `metrics_timeseries.csv` com `query_latency.csv`

Os dois processos rodam em **relógios independentes**: `collector.py` faz
polling a cada `COLLECTOR_POLL_INTERVAL_SECONDS` (default 5s), `workload.py`
roda ciclos a cada `CYCLE_INTERVAL_SECONDS` (default 2s). Por isso
`metrics_timeseries.csv` tem uma coluna `poll_idx` (numeração própria do
collector), **não** uma coluna `cycle` — não haveria correspondência real com
o `cycle` do `workload.py`, e criar essa coluna sugeriria um alinhamento que
não existe de fato.

A chave de junção correta entre os dois CSVs é `timestamp` (ambos gravam
`time.time()`), por proximidade — em pandas:
```python
import pandas as pd
metrics = pd.read_csv("data/metrics_timeseries.csv").sort_values("timestamp")
latency = pd.read_csv("data/query_latency.csv").sort_values("timestamp")
aligned = pd.merge_asof(metrics, latency, on="timestamp", direction="nearest")
```



## 6. Ajustar a escala e os "diais" do experimento

Tudo centralizado em `config.py`:
- `CHURN_INSERT_PER_CYCLE` / `CHURN_DELETE_PER_CYCLE` / `CYCLE_INTERVAL_SECONDS`
  — intensidade e ritmo do churn. **Atenção**: agora contam DOCUMENTOS
  (artigos) por ciclo, não chunks — cada artigo tem em média ~20-30 chunks,
  então mesmo `1` já é um volume substancial. Ajuste pra baixo (não dá, mínimo
  é 1/ciclo) ou aumente `CYCLE_INTERVAL_SECONDS` se quiser ciclos mais espaçados.
- `RESERVOIR_FRACTION` — fração dos artigos não-sentinela mantida fora do
  índice inicial, disponível pro churn admitir ao longo do experimento. Não
  precisa ser grande: o reservatório roda em ciclo fechado (o que sai do índice
  volta pra ele), então mesmo 15-20% já sustenta um experimento de 24h inteiro
  sem esgotar.
- `OPTIMIZER_DELETED_THRESHOLD` / `OPTIMIZER_VACUUM_MIN_VECTOR_NUMBER` — política
  de "limpeza"/rejuvenescimento. Aumentar esses valores atrasa a limpeza e deve
  acentuar o acúmulo de segmentos/pontos deletados — é a variável independente
  natural para comparar "com" vs. "sem" rejuvenescimento no mesmo experimento.
- `RECALL_CHECK_EVERY_N_POLLS` / `RECALL_K` — frequência e profundidade da
  checagem de recall (ela roda buscas extras, então não convém fazer a cada poll
  se a coleção for grande).
- `SENTINEL_FRACTION` / `SENTINEL_CHECK_EVERY_N_POLLS` /
  `SENTINEL_CHECK_SAMPLE_SIZE` — tamanho da população de sentinelas e
  frequência/amostra do teste de auto-alcançabilidade.

## Observação sobre a validação feita aqui

Testei o pipeline inteiro (criação de coleção, partição sentinela/reservatório/
ativos, ingest, churn por artigo, retomada após interrupção simulada,
telemetria e recall) rodando de verdade contra um Qdrant local, com 12 PDFs
sintéticos e um embedder mock (determinístico, sem baixar nada — só pra
validar a mecânica, sem significado semântico). Coisas que vale saber, já
corrigidas no código:

1. `full_scan_threshold` tem mínimo de `10` na API — `0` é rejeitado.
2. `indexing_threshold=0` **não** significa "sempre indexa" — na prática o
   Qdrant trata isso como desligado e o HNSW nunca é construído. O valor que
   realmente força indexação imediata é `1`. Isso não está claro na
   documentação e eu só descobri testando.
3. Reiniciar `workload.py` sem `ingest.py --recreate` (retomada após queda)
   costumava dessincronizar o reservatório do estado real do Qdrant, causando
   reinserção duplicada de conteúdo. Corrigido: `workload.py` persiste o
   reservatório a cada ciclo (`data/reservoir.pkl`) e, ao carregar o estado,
   detecta e remove qualquer artigo que já esteja ativo mas ainda apareça
   como "reservatório" no arquivo salvo.
