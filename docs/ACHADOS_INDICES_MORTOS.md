# Achados da rodada w24_pdfs_s42: envelhecimento por índices mortos no Weaviate

> Documento de síntese da análise feita entre 10 e 13/11/2026 sobre a rodada
> de 24 h `data/xiao_gist/w24_pdfs_s42`. Reúne a proposta, o desenho, o que
> foi medido, a interpretação, as provas (dados e código-fonte do Weaviate) e
> os testes que faltam para confirmar.
>
> Tudo aqui vale para **uma semente (42)**. É indício forte, não prova
> estatística.

---

## 1. Resumo em uma página

**Pergunta.** Um RAG cujo banco vetorial recebe atualizações contínuas
(remover e reinserir documentos) sofre *software aging*?

**Resposta desta rodada.**

- **Sim, no uso de memória do banco vetorial.** Com os mesmos 6.990 chunks
  vivos, a memória residente do Weaviate foi de 345 MB para 1.001 MB em 24 h
  (+27 MB/h), sem nenhuma hora de queda. O controle sem churn ficou em
  ~215 MB.
- **A causa foi identificada:** o índice HNSW reserva uma posição por id
  interno, e cada reinserção consome um id novo. A capacidade do índice foi
  de 7.000 para 9.086.126 posições, quase todas vazias ("índices mortos").
  Ela só cresce: 32 aumentos e nenhuma redução.
- **Isso está no código do Weaviate v1.40.2:** o contador de ids só sobe e é
  gravado em disco; o índice é ampliado em 25 % quando o id não cabe; a
  limpeza de tombstones esvazia a posição, mas não a devolve.
- **Não houve degradação de qualidade nem de desempenho.** O recall@10 ficou
  em 1,000; só 4 pontos ficaram inalcançáveis em algum momento, e todos se
  recuperaram. A latência dobrou desde a primeira hora, mas ficou estável. A
  hipótese de Xiao et al. (2024) **não** se reproduziu no Weaviate com o
  corpus real.
- **Falta comprovar o rejuvenescimento.** O experimento extra de
  rejuvenescimento a cada 2 h está implementado (`xiao_gist/run_rejuv.sh`; ver
  `docs/BRANCHES_WEAVIATE_QDRANT.md`), mas ainda
  não foi executado.

**Analogia.** É parecido com tuplas mortas no PostgreSQL: a limpeza de
tombstones faz o papel do `VACUUM` e a reconstrução da coleção faria o do
`VACUUM FULL`/`REINDEX`. A diferença é que o PostgreSQL reaproveita o espaço
limpo, e o Weaviate não: ele esvazia a "gaveta", mas nunca a devolve, e cada
inserção nova usa uma gaveta nova no fim.

---

## 2. O que foi proposto

### 2.1 Hipótese original

Sistemas RAG em execução contínua, com consultas constantes e atualizações
sucessivas da base de conhecimento, podem sofrer *software aging*. Em bancos
vetoriais com índices HNSW, inserções, remoções e substituições repetidas
poderiam acumular tombstones, segmentos, pontos inacessíveis ou outros estados
internos, causando com o tempo:

- crescimento de memória e de armazenamento;
- aumento da latência e queda da vazão;
- redução do recall.

### 2.2 Desenho proposto

1. Índice com uma quantidade fixa de documentos.
2. Mesmo conjunto de consultas repetido continuamente.
3. Substituição periódica de 5 % dos documentos (remove a versão antiga e
   insere a nova), mantendo constante o número de documentos ativos.
4. Execução de controle só com consultas.
5. Se houver tendência progressiva e a compactação ou reconstrução recuperar o
   sistema, há evidência de aging e de rejuvenescimento.

### 2.3 Extensão para concept drift

Depois de confirmado o aging, as atualizações passariam a mudar o conhecimento
válido (por exemplo, uma resposta que muda de "30 segundos" para "60
segundos"). A pergunta seria se a adaptação contínua ao drift acelera o aging
do banco vetorial, e como mitigar os dois juntos (por exemplo, ADWIN para o
drift e uma política de compactação para o aging).

### 2.4 Justificativa

- **Continuidade da pesquisa:** o trabalho anterior estudou como mudanças na
  carga (*workload shift*) afetam a detecção e a previsão de aging. Este
  avança para a evolução da base de conhecimento (*knowledge drift*) num
  ecossistema moderno de IA.
- **Base na literatura:** Xiao et al. (2024, arXiv:2407.07871) mostraram que,
  no `hnswlib`, deletar e reinserir pontos repetidamente cria pontos
  inalcançáveis e derruba o recall.
- **Lacuna prática:** RAGs em produção atualizam documentos continuamente,
  mas os bancos vetoriais costumam ser avaliados em cargas estáticas.

---

## 3. O experimento executado

| Item | Valor |
|---|---|
| Banco vetorial | Weaviate 1.40.2, binário (sem container), no notebook Fedora (16 threads, 16 GB) |
| Corpus | 245 PDFs sobre software aging, rejuvenation e concept drift → **6.990 chunks** |
| Embedding | `all-MiniLM-L6-v2`, 384 dimensões, normalizado |
| Consultas | 60 consultas de domínio, com verdade exata por força bruta |
| Índice | HNSW, distância L2², M = 32, ef de construção = 600, ef de busca = 800 |
| Limpeza de tombstones | a cada 300 s (padrão do Weaviate) |
| Indexação assíncrona | desligada (`ASYNC_INDEXING=false`) |
| Churn (`w_default`) | por iteração: deleta 5 % dos chunks (349) e reinsere os mesmos vetores com **UUID novo** |
| Controle (`w_control`) | mesmas medições, sem deletar nem inserir |
| Duração | 24 h cada, em sequência: `w_default` de 06/11 03:34 a 07/11 03:34 (UTC), `w_control` de 07/11 a 08/11 |
| Iterações | `w_default`: 21.405; `w_control`: 60.218 |
| Medições por iteração | recall@1/10/100, latências, pontos inalcançáveis, métricas Prometheus do Weaviate, memória e disco |
| Autoverificação | a cada 10 iterações, 2.000 buscas de cada ponto pelo próprio vetor |

**Papel de cada cenário.** O `w_default` é o experimento (o que acontece com
churn). O `w_control` mostra o que muda só com o tempo e as consultas. O que
cresce no primeiro e fica parado no segundo é atribuído ao churn. O controle
recebeu ~3× mais consultas (cada iteração dele é mais rápida), o que reforça a
conclusão: mais leitura não causou crescimento.

---

## 4. O que foi descoberto

### 4.1 Hipótese contra resultado

| O que a proposta previa | O que a rodada mostrou | Situação |
|---|---|---|
| Crescimento de memória com corpus constante | 345 → 1.001 MB; controle 214 → 218 MB | **Confirmado** |
| Crescimento do índice | 7.000 → 9.086.126 posições para 6.990 objetos | **Confirmado** (é a causa da memória) |
| Acúmulo de tombstones | Dente de serra entre 0 e ~28 mil, zerado a cada ciclo | Não acumulam |
| Crescimento de armazenamento | Disco oscila entre ~50 e ~300 MB (τ = 0,59) | Inconclusivo |
| Aumento progressivo da latência | 4,8 → 9,0 ms já na 1ª hora, depois estável | É custo do churn, não aging |
| Queda da vazão | Tempo por iteração 3,94 → 4,08 s (+3,5 %) | Muito fraco |
| Pontos inacessíveis (Xiao) | 4 de 6.990, todos transitórios | **Não reproduzido** |
| Redução do recall | recall@10 = 1,000; mínimo 0,9983 | **Não reproduzido** |
| Controle estável | Estável em todas as métricas do processo | Confirmado |
| Rejuvenescimento recupera | — | **Não testado ainda** |

### 4.2 Memória (média da 1ª hora → média da última hora)

| Métrica | `w_default` | MB/h (reta ajustada) | `w_control` MB/h |
|---|---|---|---|
| Memória residente do processo | 345 → 1.001 MB | 27,1 | 0,26 |
| Heap do Go em uso | 162 → 599 MB | 17,8 | 0,17 |
| Heap do Go alocado | 136 → 553 MB | 17,0 | 0,13 |
| Memória do Go obtida do sistema | 321 → 1.338 MB | 42,8 | 0,03 |
| Cliente Python (o medidor) | 192 → 193 MB | 0,03 | 0,07 |

Por janelas de 2 h, a memória residente do `w_default` cresceu entre 10,6 e
40,0 MB/h, **nunca zero ou negativo**. No controle ficou entre −0,8 e +1 MB/h.

### 4.3 Capacidade do índice

- 7.000 → 9.086.126 posições; **0 quedas**, 32 aumentos em 21.406 iterações.
- Os últimos aumentos são sempre de 1,25×: por exemplo, 7.268.901 → 9.086.126
  na iteração 20.808.
- No fim, a capacidade era 1,22× o total de inserções feitas (~7,5 milhões).
- Correlação de Spearman: capacidade × inserções acumuladas = 0,992;
  capacidade × memória residente = 0,979; capacidade × heap em uso = 0,904.
- Os degraus de memória coincidem com os degraus de capacidade (por exemplo,
  776 → 982 MB na iteração 13.310).

### 4.4 Decomposição da memória

| Camada | Crescimento em 24 h | O que é |
|---|---|---|
| Memória viva (piso do heap logo após a coleta) | 64 → 329 MB | Estruturas mantidas pelo Weaviate; ~32 bytes por posição reservada |
| Lixo à espera da próxima coleta | ~+170 MB | O Go deixa o heap crescer em proporção à memória viva |
| Memória ociosa retida pelo processo | 54 → 222 MB | Blocos liberados, mas não devolvidos ao sistema (provavelmente os vetores descartados a cada ampliação) |

Sinais de que o acúmulo é de poucas estruturas grandes, e não de muitos itens
pequenos esquecidos:

- objetos no heap cresceram 2,5× (560 mil → 1,39 milhão), enquanto os bytes
  cresceram 4×; o tamanho médio por objeto subiu de 304 para 451 bytes;
- as coletas de lixo caíram de ~1.900 para ~630 por hora, o que acontece
  quando a memória viva aumenta.

Taxas úteis: **~77 MB de memória residente por milhão de posições** e **~90 MB
por milhão de escritas**.

### 4.5 O que se descartou como causa

| Suspeita | Por que não é |
|---|---|
| Tombstones acumulando | Oscilam entre 0 e ~28 mil, sem tendência |
| Carga de consultas | O controle teve ~3× mais consultas e não cresceu |
| Instrumento de medição | O cliente Python ficou em 192–193 MB |
| Vazamento de threads ou arquivos | Goroutines ~130, threads ~23, descritores ~27, estáveis |
| Só lixo do coletor | O piso do heap após a coleta também sobe (64 → 329 MB) |

### 4.6 A memória chega a cair?

- A capacidade do índice, nunca.
- A memória do Go obtida do sistema, nunca.
- A memória residente cai em 24 % das iterações (até 222 MB de uma vez), mas a
  média horária nunca caiu e o piso de cada hora subiu de 193 para 872 MB.
  As quedas são a oscilação do coletor de lixo, não liberação permanente.
- Nem a limpeza de tombstones nem o coletor desfizeram o acúmulo.

### 4.7 Qualidade e desempenho

- **recall@10:** 1,000; abaixo disso em só 28 iterações, com mínimo 0,9983
  (1 vizinho errado em 600).
- **Pontos inalcançáveis:** apareceram em 3 iterações (2 pontos na hora 2,0; 4
  na hora 12,3; 3 na hora 13,2) e sumiram na medição seguinte. Acumulado: 4
  pontos distintos. No controle: zero.
- **Autoverificação:** zero falhas em 2.140 verificações de 2.000 buscas.
- **Latência:** média 9,0 → 9,4 ms (τ = 0,39) e p99 11,4 → 12,0 ms
  (τ = 0,57), contra 4,8 e 5,8 ms no controle. É um salto de patamar ligado
  aos tombstones pendentes, não uma tendência.
- **Iterações lentas (20–34 s):** são a autoverificação, mais cara com muitos
  tombstones (Spearman 0,84). Não indicam degradação.

---

## 5. Interpretação

### 5.1 O mecanismo

1. Cada reinserção com UUID novo é, para o Weaviate, um objeto novo e recebe
   um **id interno novo** de um contador que só sobe.
2. O índice HNSW e o cache de vetores guardam uma entrada **por id**. Quando o
   id não cabe, os dois são ampliados em 25 %.
3. A limpeza de tombstones libera o vetor e as conexões do nó, mas deixa a
   entrada vazia no lugar. Ela nunca é reaproveitada.
4. Resultado: um índice de 9 milhões de posições para guardar 7 mil chunks,
   mais de 99,9 % de espaço morto, e memória que cresce com o total de
   escritas, não com o tamanho do corpus.

### 5.2 É envelhecimento?

**Sim, envelhecimento de recursos do componente de armazenamento do RAG.**

| Critério (Huang et al.; Grottke, Matias e Trivedi) | Atende? |
|---|---|
| O estado interno acumula com a execução | Sim |
| O acúmulo é monotônico, sem estabilizar | Sim |
| É causado pela carga, não pelo crescimento do corpus | Sim |
| Não ocorre só por manter o sistema ligado (controle) | Sim |
| Tem causa no software (limitação de projeto) | Sim, confirmada no código |
| Leva a uma falha | Não observado em 24 h |
| O rejuvenescimento recupera o estado | Pendente |

Não é degradação de qualidade (o recall não cai) nem de desempenho (a latência
não piora com o tempo). Também não é um vazamento clássico: a memória está
formalmente "em uso" pelo índice, mas o espaço já não serve para nada, o que
caracteriza um **vazamento lógico** ou **inchaço do espaço de ids**.

### 5.3 O que isso significa para um RAG

- O RAG continua respondendo certo; o envelhecimento fica na infraestrutura.
- Um detector sobre a qualidade das respostas (como o ADWIN da proposta) **não
  veria** esse aging. Ele precisa de um sinal de infraestrutura (memória ou
  capacidade do índice).
- O efeito é proporcional ao número de escritas. Na carga do experimento, cada
  chunk foi trocado ~1.000 vezes em 24 h, o que é extremo. Uma atualização
  típica (por exemplo, 1 % do corpus por dia) produziria um efeito
  desprezível. O achado importa para RAGs com ingestão contínua e intensa.
- Estimativa (não medida): cada escrita deixa ~94 bytes mortos, contra
  ~1,5 KB de um vetor de 384 dimensões; o espaço morto empataria com o vivo
  depois de ~16 trocas completas do corpus.

### 5.4 Ponte para o drift

A ponte continua válida e ficou mais concreta: adaptar o RAG ao drift
significa reescrever documentos, e cada reescrita consome espaço de id que só
volta com reconstrução do índice. Quanto mais o RAG se adapta, mais rápido
envelhece. Isso implica dois gatilhos distintos: qualidade das respostas
para atualizar o conhecimento, e memória ou capacidade para reconstruir o
índice.

---

## 6. Comprovação

### 6.1 Nos dados

| Afirmação | Evidência |
|---|---|
| A memória cresce com churn e não sem ele | `w_default` 27,1 MB/h × `w_control` 0,26 MB/h (`iterations.csv` de cada cenário) |
| O índice só cresce | `w_vector_index_size`: 0 quedas em 21.406 iterações |
| A capacidade segue as escritas | Spearman 0,992 com as inserções acumuladas |
| A memória segue a capacidade | Spearman 0,979; degraus simultâneos |
| A memória viva é de ~32 bytes por posição | Piso do heap 64 → 329 MB em ~8,3 milhões de posições |
| Não há rejuvenescimento espontâneo | Piso da memória residente sobe de 193 para 872 MB |
| A qualidade não degrada | recall@10 mínimo 0,9983; 4 inalcançáveis transitórios |

Figura com as séries brutas (uma medição por iteração):
[`series_temporais.png`](../data/xiao_gist/w24_pdfs_s42/series_temporais.png),
gerada por
[`plot_series_temporais.py`](../data/xiao_gist/w24_pdfs_s42/plot_series_temporais.py).

### 6.2 No código-fonte do Weaviate v1.40.2

| Passo do mecanismo | Arquivo e função | O que o código faz |
|---|---|---|
| Id interno novo para objeto novo | `adapters/repos/db/shard_write_put.go`, `determineInsertStatus` | Se o objeto não existia, chama `s.counter.GetAndInc()` |
| O contador só sobe e é persistido | `adapters/repos/db/indexcounter/counter.go`, `GetAndInc` | `c.count++` e grava no arquivo `indexcount` |
| Ampliação do índice | `adapters/repos/db/vector/hnsw/maintenance.go`, `growIndexToAccomodateNode` | Se o id não cabe em `h.nodes`, cria um vetor maior e copia; `indexGrowthRate = 1.25` |
| Ampliação do cache de vetores | `adapters/repos/db/vector/cache/sharded_lock_cache.go`, `Grow` | Mesmo padrão: `make([][]T, newSize)` e cópia |
| Limpeza não devolve a posição | `adapters/repos/db/vector/hnsw/delete.go`, `removeTombstonesAndNodes` | `h.nodes[id] = nil` e `h.cache.Delete(id)`: esvazia, não remove |
| Encolhimento só com índice vazio | `adapters/repos/db/vector/hnsw/delete.go`, `resetUnlocked` | Único ponto que recria `h.nodes` com tamanho inicial |
| Métrica "capacidade do índice" | `hnsw/maintenance.go` + `hnsw/metrics.go` | `h.metrics.SetSize(len(h.nodes))` |
| Métrica `w_maintenance_ms` | `hnsw/metrics.go`, `GrowDuration` | Tempo da operação `grow`; só anda nos degraus |

**Os números do código batem com os medidos:**

- **Capacidade inicial de 7.000:** tamanho inicial de 1.000 (`InitialSize`) e
  crescimento de 2.000 em 2.000 (`MinimumIndexGrowthDelta`) enquanto pequeno:
  1.000 + 3 × 2.000 = 7.000.
- **Degraus de 1,25×:** a constante `indexGrowthRate`.
- **32 bytes por posição:** um ponteiro em `h.nodes` (8 bytes) mais um
  cabeçalho de fatia no cache (24 bytes).

---

## 7. Limitações

- **Uma semente (42).** Faltam réplicas.
- **Execuções em sequência:** `w_default` e `w_control` rodaram em dias
  seguidos, não ao mesmo tempo.
- **Carga extrema:** ~1.000 trocas de cada chunk em 24 h.
- **UUID novo a cada reinserção:** não sei ainda se uma atualização com o
  mesmo UUID e vetor alterado também consome id (não li
  `compareObjsForInsertStatus`).
- **Sem falha observada:** a memória chegou a ~1 GB de 16 GB.
- **Código lido parcialmente:** não li o carregamento do índice após reinício
  nem procurei por toda a base uma rotina de compactação.
- **Contador de tombstones limpos sem explicação:** marca ~1,73 milhão contra
  ~7,5 milhões de deleções, embora os tombstones zerem a cada ciclo.
- **Métricas `container_*`:** não são exclusivas do Weaviate e ficaram fora
  das conclusões.

---

## 8. Testes para confirmar

Ordem sugerida por prioridade. "Pronto" = roda com o código atual.

| # | Teste | Pergunta | Como | Duração | Confirma se… |
|---|---|---|---|---|---|
| 1 | **Rejuvenescimento** | Reinício e reconstrução devolvem memória e capacidade? | Pronto: `./xiao_gist/run_rejuv.sh` (a cada 2 h por 24 h; `MODE=rebuild` ou `MODE=restart`) | ~24 h | Cada reconstrução devolve a capacidade para ~7.000 e a memória para ~350 MB, e o início de cada ciclo não sobe ao longo da execução |
| 2 | **Réplicas** | O resultado se repete com outras sementes? | Pronto: `run_24h.sh SEED=43` e `SEED=44`; e `run_rejuv.sh SEED=43` e `SEED=44` | 48 h por semente (24 h) ou 24 h (rejuv) | Inclinações de memória e de capacidade semelhantes entre sementes |
| 3 | **Taxa de churn** | A memória depende do total de escritas, e não do tempo? | Pronto: `XG_DELETE_FRACTION=0.01` / `0.05` / `0.10` com `run_24h.sh SCENARIOS=w_default DURATION_H=6 NAME=taxa<x>_s42` | 6 h por taxa | MB por milhão de escritas ~constante (~90) nas três taxas. Comparar por escrita, não por hora: o tempo da iteração é dominado pela medição |
| 4 | **Atualização estilo RAG** | Atualizar o mesmo UUID consome id? | Precisa de código: condição nova que faz *replace* no mesmo UUID (a) com vetor alterado e (b) com o mesmo vetor | 6 h cada | (a) a capacidade cresce como hoje; (b) não cresce. Define se o achado vale para atualizações reais de documentos |
| 5 | **Reinício no código** | Ao reiniciar, o índice volta com a capacidade inflada? | Leitura do código de carregamento do HNSW (commit log / startup) | ~1 h | Prevê o resultado da fase `pos_reinicio` antes de rodar |
| 6 | **Até a falha** | O acúmulo leva a falha (aging-related failure)? | Limitar a memória do Weaviate (ex.: `systemd-run --user --scope -p MemoryMax=1500M`) ou rodar 72 h | até falhar | Falha por falta de memória num tempo previsível pela taxa de ~90 MB por milhão de escritas |
| 7 | **Configuração padrão** | O acúmulo depende das escolhas do projeto? | `XG_HNSW_M`, `XG_HNSW_EF_CONSTRUCT`, `XG_SEARCH_EF` com valores padrão do Weaviate; e `ASYNC_INDEXING=true` (editar `SERVER_ENV`) | 6 h cada | Capacidade cresce do mesmo jeito; só muda o custo por posição |
| 8 | **Contador de tombstones** | Por que os limpos (1,73 M) são bem menos que as deleções (~7,5 M)? | Leitura de `CleanUpTombstonedNodes` e de onde `CleanedUp()` é chamado; comparar com `w_tombstone_delete_list_size` | ~1 h | Explicação de qual contador mede o quê |
| 9 | **Escala do corpus** | O custo por escrita independe de N? | Corpus sintético maior (ex.: 20 mil × 384) ou corpus de PDFs ampliado | 6 h | ~32 bytes por posição e ~90 MB por milhão de escritas também com N maior |
| 10 | **Qdrant equivalente** | Com as mesmas regras, o Qdrant acumula? | Pronto na branch `exp/qdrant-24h`: `./xiao_gist/run_q24.sh` | 48 h (2 cenários) | Diz se o achado é do Weaviate ou dos bancos com HNSW em geral |
| 11 | **Ponte para o drift** | A adaptação ao drift acelera o aging? | Corpus com fatos que mudam, perguntas com resposta conhecida, ADWIN sobre a qualidade, política de reconstrução por memória | etapa nova | Mais atualização → mais memória; reconstrução por limite de memória mantém o RAG estável |

**Mínimo para sustentar o artigo:** testes 1, 2 e 3, mais o 4, porque ele
define se o achado vale para atualizações reais de um RAG.

---

## 9. Arquivos relacionados

| Arquivo | O que é |
|---|---|
| `data/xiao_gist/w24_pdfs_s42/` | Dados brutos, relatório automático `RELATORIO_24h.md` e figuras |
| `data/xiao_gist/w24_pdfs_s42/plot_series_temporais.py` | Gera `series_temporais.png` (séries brutas, `w_default` × `w_control`) |
| `xiao_gist/run_rejuv.sh` | Experimento extra: rejuvenescimento a cada 2 h no Weaviate |
| `xiao_gist/rejuv_report.py` | Relatório e figura do rejuvenescimento periódico (os dois motores) |
| `xiao_gist/compare_engines.py` | Comparação Weaviate × Qdrant nos cenários equivalentes |
| `docs/BRANCHES_WEAVIATE_QDRANT.md` | Branches, protocolo de execução e equivalência de métricas |
| `xiao_gist/run_weaviate.py` | Laço do protocolo; ganhou `--segment-hours`, `--phase-label`, `--no-churn` e `--rebuild` |
| `docs/ESTADO_ATUAL.md` | Retrato do projeto antes desta análise |
