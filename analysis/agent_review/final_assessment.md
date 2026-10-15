# Avaliação final — AutoResearch de software aging no Qdrant (campanha de análise)

> Campanha de **análise** sobre dados já coletados (`program.md` §4). Nenhum
> experimento foi executado, nenhum dado bruto foi alterado. Evidência primária:
> `data/run_72h/`; evidência de apoio: `data/run_24h/`, `data/pilot_30min/`,
> `data/smoke/`.
>
> Artefatos desta avaliação: `analysis/agent_review/` (gerados por
> `autoresearch/agent_analysis.py`). Artefatos do harness fixo: `analysis/`
> (gerados por `prepare.py` via `train.py`). A §0 explica por que os dois existem.

---

## 0. Nota metodológica: limitação do harness fixo

`prepare.py` infere o papel experimental pelo nome do arquivo usando
`SCENARIO_ALIASES`. Os nomes v6 casam só em parte:

| Arquivo | Rótulo do harness | Papel real (README §1) |
|---|---|---|
| `c0_idle` | `c0_idle` (não reconhecido) | baseline ocioso |
| `c1_stable` | `c1_stable` (não reconhecido) | **controle** |
| `c2_steady_churn` | `aging` | churn regular |
| `c3_bursty_churn` | `aging` | churn em rajada |

Consequências: (a) o harness **não encontra grupo controle**, logo as análises
controle × aging e diferença-em-diferenças dele ficam vazias ou degeneradas;
(b) C2 e C3 recebem o mesmo rótulo, embora sejam condições distintas.
Pelas regras da campanha, `prepare.py` não pode ser alterado. As análises
ancoradas em controle exigidas por `program.md` (§13, §14, §18, §25) foram
então feitas em `autoresearch/agent_analysis.py`, usando a semântica de
cenário documentada no README do repositório. O mapeamento é declarado, não
inferido. Ver também §17 (Limitações).

### 0.1 Execução do harness (tentativa 1, perfil `full`)

`python3 train.py` (perfil `full`) foi executado sobre os dados completos e
**foi interrompido por limite de tempo do ambiente** após ~45 min de CPU. O
harness é Python puro e carrega ~2,9 M linhas como dicionários. Ele concluiu a
auditoria, as estatísticas descritivas e a análise temporal/fases/pontos de
mudança (`analysis/audit/`, `analysis/descriptive/`, `analysis/temporal/`), mas
não chegou às comparações, à robustez, às evidências nem ao `final_report.md`.
Por isso não há `autoresearch_results/attempt_0001.json`.

Concordância entre os resultados parciais do harness e esta análise (72 h):

| Métrica | Harness (inclinação/h) | Esta análise | Comentário |
|---|---|---|---|
| `container_mem_kernel_mb` C2 / C3 | 1,227 / 0,606 MB/h | 1,226 / 0,605 MB/h | concordam |
| `qdrant_rss_mb` C2 / C3 | 0,021 / 0,034 MB/h | 0,011 (n.s.) / 0,028 MB/h | mesma ordem; o harness inclui o warm-up |
| `storage_disk_mb` C2 | 0,40 MB/h (p_adj=0,026) | 0,30 MB/h (p_HAC=0,07) | marginal nos dois |
| `recall_at_k` | ≈0 (n.s.) | ≈0 (n.s.) | concordam |
| `latency_ms` C2 / C3 | **+7 % / +10 %** (p≈1e−18) | query p95 **−5 % / −20 %**; escrita: degrau e platô | **divergem: artefato do harness** |

A divergência de latência vem de o harness tratar `latency_ms` como uma série
única, **misturando query, insert e delete** (cujas latências diferem em
5–10×). O degrau das escritas em 3,5 h/14 h desloca a média combinada e parece
uma "tendência". A análise por operação (§7, §9) mostra que não é degradação
cumulativa. Os IC de inclinação do harness em `trends.csv` estão em unidades
por segundo, embora a coluna se chame `slope_ci95_*`. A correção de
autocorrelação aplicada sobre dados brutos de 5 s ainda produz valores-p
extremos para variações de 0,1 % (ex.: RSS de C1), o que reforça o uso de bins
horários com HAC aqui.

Unidade estatística: **uma run por (duração, cenário)**. As séries foram
agregadas em bins de 1 h (72 h e 24 h) ou 1 min (piloto). Toda incerteza
reportada é **intra-run** (erros-padrão HAC/Newey–West, bootstrap em blocos
móveis de 6 h). Nada disso é incerteza entre réplicas, porque não há réplicas
da mesma condição na mesma duração. Milhares de amostras de latência **não**
são milhares de experimentos.

---

## 1. Sumário executivo

**Classificação geral: evidência mista, com inclinação contra aging no nível
do processo Qdrant, do índice, do desempenho e da qualidade RAG. Confiança:
moderada para os achados negativos de desempenho e qualidade, baixa para
generalizar.**

- **Um sinal cumulativo robusto, específico do churn e replicado:** a memória
  de kernel do cgroup do container (`container_mem_kernel_mb`) cresce de forma
  linear e sem desacelerar sob churn: +1,226 MB/h em C2 e +0,605 MB/h em C3,
  contra ~0 em C0/C1. Isso dá +88 MB e +43 MB em 72 h, com `container_mem_mb`
  +21 % e +13 % entre o início e o fim. A taxa se repete de forma quase exata
  na run de 24 h (1,227 e 0,611 MB/h, derivada como
  `mem − anon − file`). Praticamente **100 % desse crescimento é
  `container_slab_reclaimable_mb`**, isto é, cache de kernel reclamável, e não
  memória do processo. O crescimento acompanha o **número de execuções do
  otimizador e de operações de escrita** (~0,7–0,8 KB por execução do
  otimizador, nos dois cenários), e não o volume de itens (C2 e C3 têm o
  mesmo volume, mas taxas diferentes). Esse padrão é **compatível** com
  envelhecimento de recurso no nível SO/container. Que ele degrade algo não
  foi demonstrado: nenhuma métrica de desempenho ou qualidade o acompanha, e
  não houve pressão de memória que testasse a recuperação desse cache.
- **Memória do processo Qdrant: sem acúmulo relevante.** `qdrant_rss_mb` e
  `container_mem_anon_mb` estabilizam nas primeiras horas. A deriva residual
  depois do warm-up fica em ≤1 % em 72 h. Em C2 ela não é significativa. Em C3
  ela é pequena mas persistente: +0,028 MB/h, também presente na segunda metade
  (+0,033 MB/h, p=0,01), ≈2 MB em 72 h. É estatisticamente detectável e
  operacionalmente desprezível no horizonte observado.
- **Estado do índice: limitado, sem acúmulo.** `deleted_vectors_total` e
  `indexed_vector_excess` oscilam em torno de ~1.050 (C2) e ~1.150 (C3) do
  início ao fim. `segments_count` fica em 8,0–8,2. `storage_disk_mb` é
  estável em C3 e tem deriva marginal em C2 (+1 % em 72 h, p_HAC≈0,07).
- **Desempenho: transições de regime determinísticas, não degradação
  cumulativa.** A latência de insert e delete sobe em **degraus** (C2 em
  ~3,5 h; C3 em ~14 h) e fica estável depois: a inclinação após o ponto de
  mudança é ≈0 em todas as métricas. Os degraus ocorrem **no mesmo instante
  na run de 24 h**, o que aponta para eventos deterministicamente ligados à
  sequência de churn semeada, e não para acúmulo com o tempo. A latência de
  **consulta melhora** sob churn (p95 −23 % a −35 % no ponto de mudança,
  também replicado em 24 h). No controle C1 a latência de consulta é estável
  (Δ p95 < 0,3 %).
- **Qualidade RAG: estável.** recall@10 fica em 0,997 (C2/C3) contra 0,998
  (C1), sem tendência (DiD ≈ +2×10⁻⁵, IC inclui 0). A taxa de falha de
  sentinelas é ≤0,05 %, com aumento minúsculo e não robusto em C3.
- **Critério operacional do README (§9):** nenhum indicador *primário*
  listado (excess, deleted vectors, disco, segmentos, RSS, latência de
  insert/delete) mostra tendência de degradação sustentada na segunda metade
  e ausente no controle, com magnitude relevante. A memória de kernel não
  consta da lista primária original (foi adicionada depois da run de 24 h).
  Pelo critério pré-definido, o resultado é **C — sem aging observável nos
  indicadores primários**, com um achado secundário relevante de
  acúmulo de recurso no nível de kernel.

---

## 2. Pergunta de pesquisa

> Execução prolongada e churn contínuo no Qdrant produzem degradação
> cumulativa mensurável de recursos, desempenho ou qualidade RAG que seja
> compatível com software aging, e mais forte sob churn do que sob controle?

---

## 3. Dados experimentais

| Run | Cenários | Duração | Ordem de execução | Observações |
|---|---|---|---|---|
| `run_72h` (**primária**) | C0, C1, C2, C3 | 72,00 h cada | C2 (30/set) → C3 (03/out) → C1 (06/out) → C0 (09/out) | 46,2–46,4 mil polls; 0,64–0,87 M operações por cenário |
| `run_24h` | C0, C1, C2, C3 | 24,00 h cada | C0 → C1 → C2 → C3 (20–24/set) | sem colunas `container_mem_kernel/slab/pagetables` |
| `pilot_30min` | C0, C1, C2, C3 | 0,5 h | C0 → C1 → C2 → C3 | contexto apenas |
| `smoke` | C2 | 300 s | — | só verificação mecânica |

Configuração idêntica entre 24 h e 72 h (`run_metadata`): Qdrant 1.19.1,
all-MiniLM-L6-v2 (384 d), `hnsw_ef` de busca 32, k=10, 1 artigo/ciclo (C2), padrão
de rajada `[0,0,3,0,0,1,0,4,0,2]` (C3), ciclo de 2 s, sementes fixas de partição
(42) e churn (1234), restart do container antes de cada cenário. Volume de churn
em 72 h: C2 = 124.701 artigos (249.402 operações de escrita, 7,14 M itens);
C3 = 125.464 artigos (100.372 operações, 7,19 M itens). São **volumes
equivalentes**, com granularidade de operação ~2,5× diferente.

Os ZIPs (`run_24h.zip`, `smoke*.zip`) são cópias ou versões anteriores à
correção; não foram analisados separadamente.

---

## 4. Auditoria de dados

Detalhes em `analysis/audit/` (harness) e nas tabelas desta avaliação.

- Timestamps monotônicos, sem duplicatas. Intervalo de poll mediano de 5,53 s
  (máx. 6,6 s) e nenhuma lacuna >30 s nas runs de 72 h.
- `status`: C0/C1 100 % `green`. C2 tem 23,8 % de polls `yellow` e C3 6,2 %
  (otimização em curso: esperado sob churn, não é falha). `optimizer_status`
  fica `ok` em 100 % dos polls.
- `recall_*` e `sentinel_*` são medidos a cada 12 polls (~60 s): 91,7 % de NA
  **por desenho**, não por perda.
- `success=True` em 100 % das operações. A contagem de "gaps" do harness nos
  arquivos de latência é artefato: as operações são irregulares por desenho.
- `points_count` em C2/C3 varia entre 5.520 e 5.650 porque artigos têm números
  diferentes de chunks; o corpus ativo em artigos é constante.
- **Interpretação incerta:** `opt_fail_count`/`opt_fail_ratio` já valem 80/89
  (0,89) no baseline ocioso, antes de qualquer churn. A semântica desse
  contador da telemetria não está estabelecida, então ele não foi usado como
  evidência. `total_optimized_points` e `opt_count` são contadores cumulativos
  de trabalho. Crescem por definição e não indicam degradação.
- **Confundidor de calendário:** os cenários rodaram em sequência (72 h:
  C2→C3→C1→C0). Diferenças de *nível* entre cenários misturam condição e
  momento. Por isso as comparações usam *mudanças dentro da run* (DiD), que
  são menos sensíveis a isso.

---

## 5. Análise primária de 72 h

Fases: terços normalizados do período pós-warm-up (warm-up = 2 h). Inclinação:
OLS com erro HAC (6 lags) sobre bins horários; também Theil–Sen e Kendall.
Tabela completa: `trends_all_runs.csv`.

| Métrica (72 h) | C1 controle: início→fim | C2: início→fim (Δ%) | C3: início→fim (Δ%) | Forma |
|---|---|---|---|---|
| `container_mem_kernel_mb` | 5,79→5,80 (+0,1 %) | 24,2→81,8 (+238 %) | 14,9→43,3 (+191 %) | linear, sem desaceleração |
| `container_mem_mb` | 163,4→163,1 (−0,2 %) | 287→347 (+20,9 %) | 236→266 (+12,7 %) | linear (dirigido pelo kernel) |
| `qdrant_rss_mb` | 192,8→192,6 | 240,1→240,4 (+0,16 %) | 217,1→218,2 (+0,54 %) | estável após ~3 h |
| `container_mem_anon_mb` | 102,4→102,7 (+0,26 %) | 117,2→117,9 (+0,62 %) | 119,2→120,4 (+1,0 %) | estável; C3 com 2ª metade plana |
| `storage_disk_mb` | 354,2 (constante) | 1306→1319 (+1,0 %, p=0,07) | 686→686 (−0,06 %) | estável/oscilante |
| `deleted_vectors_total` | 0 | 1054→1030 (−2,3 %) | 1153→1162 (+0,8 %) | estacionário, limitado |
| `segments_count` | 8 | 8,17→8,17 | 8,03→8,05 | degrau inicial, depois plano |
| `query_p95_ms` | 4,85→4,87 (+0,2 %) | 6,99→6,66 (−4,6 %) | 7,24→5,77 (−20,2 %) | degrau para **baixo** |
| `query_p99_ms` | 5,32→5,32 | 8,48→7,89 (−7,0 %) | 9,15→7,92 (−13,5 %) | degrau para baixo |
| `insert_p95_ms` | — | 34,0→34,5 (+1,4 %) | 58,1→63,0 (+8,5 %) | degrau em ~14 h (C3), depois plano |
| `delete_p95_ms` | — | 25,4→25,8 (+1,4 %) | 28,2→33,5 (+18,7 %) | degrau em ~14 h (C3), depois plano |
| `recall_at_k` | 0,998 | 0,9973→0,9974 | 0,9971→0,9973 | estável |
| throughput de consultas (q/h) | 8.926 | 8.658→8.659 | 8.725→8.706 (−0,2 %) | estável |

---

## 6. Controle × churn (C1 e C0 como controles)

Diferença-em-diferenças `(tardio − inicial)_churn − (tardio − inicial)_C1`,
com IC 95 % por bootstrap em blocos (`difference_in_differences.csv`).

| Métrica | C2 − C1 (IC 95 %) | C3 − C1 (IC 95 %) | Leitura |
|---|---|---|---|
| `container_mem_kernel_mb` | **+57,6 MB** (48,4; 66,4) | **+28,4 MB** (24,1; 32,9) | efeito grande, específico do churn |
| `container_mem_mb` | **+60,2 MB** (51,5; 69,1) | **+30,3 MB** (25,6; 35,0) | idem (≈ kernel) |
| `qdrant_rss_mb` | +0,59 MB (0,13; 1,28) | +1,38 MB (1,02; 2,00) | detectável, ≤0,6 % do nível: desprezível |
| `container_mem_anon_mb` | +0,46 MB (0,14; 0,83) | +0,93 MB (0,62; 1,22) | detectável, <1 %: desprezível |
| `storage_disk_mb` | +13,6 MB (2,5; 28,7) | −0,4 MB (−7,4; 4,8) | só C2, ~1 %, oscilação alta |
| `system_cpu_pct` | +0,74 pp (0,13; 1,28) | ≈0 | só C2; ver §12 (não é CPU do Qdrant) |
| `query_p95_ms` | −0,34 ms (−0,71; 0,01) | **−1,47 ms** (−2,79; −0,14) | churn **melhora** a cauda |
| `query_p99_ms` | −0,59 ms (−1,27; −0,03) | −1,23 ms (−2,44; 0,25) | idem |
| `recall_at_k` | +2×10⁻⁵ (−3×10⁻⁴; 3×10⁻⁴) | +2×10⁻⁴ (−7×10⁻⁵; 5×10⁻⁴) | nulo |
| `sentinel_failure_rate` | +5×10⁻⁵ (−5×10⁻⁵; 1,4×10⁻⁴) | +3×10⁻⁴ (−1,3×10⁻⁴; 4,8×10⁻⁴) | nulo/minúsculo |

Premissas do DiD: mesma duração, mesmo protocolo, mesma semente e restart antes
de cada cenário, o que torna a comparação de *mudanças* razoável. Violação
declarada: runs sequenciais em dias diferentes (tendências paralelas do host
não são testáveis com n=1) e ausência de réplicas, de modo que o IC é só
intra-run. Latência de insert/delete não tem contrapartida em C1 (não há
escritas no controle), então DiD não se aplica; usam-se forma temporal e
ponto de mudança.

---

## 7. Tendências temporais e forma

Ponto de mudança (melhor divisão única por mínimos quadrados) e inclinação
**depois** dele (`change_points.csv`):

| Métrica | Cenário | Ponto de mudança 72 h | 24 h | Salto | Inclinação após o ponto (72 h) |
|---|---|---|---|---|---|
| `insert_p50_ms` | C2 | 3,5 h | 3,5 h | +30 % | +0,0008 ms/h (p=0,36) |
| `delete_p50_ms` | C2 | 3,5 h | 3,5 h | +52 % | −0,0009 ms/h (p=0,27) |
| `query_p95_ms` | C2 | 7,5 h | 10,5 h | −23 % | +0,00005 ms/h (p=0,89) |
| `insert_p50_ms` | C3 | 14,5 h | 13,5 h | +25 % | −0,006 ms/h (p=0,49) |
| `delete_p95_ms` | C3 | 14,5 h | 13,5 h | +46 % | +0,0015 ms/h (p=0,91) |
| `query_p95_ms` | C3 | 13,5 h | 13,5 h | −35 % | −0,0006 ms/h (p=0,61) |
| `segments_count` | C3 | 14,5 h | 14,5 h | +0,4 % | ≈0 |
| `container_mem_kernel_mb` | C2/C3 | sem degrau (linear) | — | — | 1,23 / 0,60 MB/h (p≈0) |

Leitura: a latência mostra **mudança de regime em degrau** (com consulta ficando
mais rápida e escrita mais lenta ao mesmo tempo, junto com `segments_count`/
`plain_segments` em C3) e **platô** depois. Esse é o padrão "step-like /
transient → stable" de `program.md` §10, não degradação gradual. A
coincidência temporal entre 24 h e 72 h, com a mesma semente de churn,
sugere uma configuração de segmentos atingida deterministicamente. O mecanismo
interno **não foi medido** e fica como hipótese.

Nota: na run de 24 h, o rótulo automático "monotonic_accelerating" para insert
em C3 é artefato de janela. O degrau de ~13,5 h cai dentro do terço
intermediário de uma run de 24 h. Na de 72 h o mesmo degrau aparece como
platô.

---

## 8. Comportamento de recursos

- **Kernel/slab:** ver §1. `container_slab_reclaimable_mb` explica +88,1 MB dos
  +87,6 MB de kernel em C2 (e +43,4 de +43,4 em C3). `slab_unreclaimable`
  sobe só +0,15–0,19 MB. Normalização (`kernel_memory_vs_operations.csv`):
  0,70 KB por execução do otimizador (C2) e 0,80 KB (C3); 0,36 e 0,44 KB por
  operação de escrita; 12,6 e 6,2 KB por 1.000 itens. A taxa acompanha o
  **número de operações e otimizações**, não o volume de dados.
- **RSS/anon do Qdrant:** platô. Os níveis diferem entre cenários (C0 173 MB,
  C1 193 MB, C3 218 MB, C2 240 MB), mas são fixados nas primeiras horas.
  São níveis, não tendências.
- **Page cache (`container_mem_file_mb`):** maior sob churn (C2 ~144 MB) e
  estável. É cache de arquivo, não aging.
- **CPU:** a CPU do container (`container_cpu_s` por hora) é estável em C2
  (279→274 s/h, levemente decrescente) e sobe 3,8 % em C3 (degrau em 14,5 h,
  depois plana). A CPU do *sistema* sobe 9 % em C2 (degrau até ~15 h), mas a
  do container não acompanha: isso é atividade fora do Qdrant (workload/
  coletor ou host). É confundidor de medição, não aging do Qdrant.

## 9. Comportamento de desempenho

Latência de consulta p50 estável (Δ ≤ 0,6 % em todos os cenários). p95/p99
**caem** sob churn depois do degrau. Throughput de consultas é estável (±0,2 %).
Latência de insert/delete por item (`insert_per_item_p50_ms`) fica estável em
C2 (+0,4 %) e tem degrau de +10 % em C3 (14 h), depois plana. Modelos de
workload (`workload_adjusted_latency_72h.csv`, latência ~ tempo + n_items +
points_count + segments + deleted_vectors, bins de 10 min, HAC): em C2, a
inclinação temporal é ≈0 com e sem ajuste. Em C3 ela persiste após o ajuste
(+0,07 ms/h para insert), mas é produzida pelo degrau de 14 h. Com a inclinação
calculada só depois do ponto de mudança, ela desaparece (§7).

## 10. Qualidade RAG

recall@10 com ef=32: 0,998 (C1), 0,997 (C2/C3), sem tendência em nenhum cenário
e em nenhuma duração. Escada de ef (16/32/128) estável. Sentinelas: falha ≤
0,05 % do tempo. Aumentos relativos grandes ("+183 %") correspondem a variações
absolutas de 3×10⁻⁴, eventos isolados, não reproduzidos com forma consistente
entre 24 h e 72 h. **Não há evidência de degradação de qualidade.** A pequena
diferença de nível (0,998 × 0,997) já existe no início e não cresce.

## 11. Robustez e sensibilidade

Para cada métrica: inclinação completa × pós-warm-up (2 h) × após descartar 6 h ×
sem bins outlier (3 MAD da mediana móvel) × Theil–Sen × segunda metade apenas.

- Memória de kernel: idêntica em todas as variantes (1,225–1,226 MB/h em C2;
  0,601–0,605 em C3). Persistente na segunda metade. **Robusto.**
- `qdrant_rss_mb` em C3: +0,025 a +0,033 MB/h em todas as variantes, inclusive
  na segunda metade. Robusto e persistente, mas pequeno (≈2 MB em 72 h, ~1 %).
  Pode ser um vazamento lento ou o lento assentamento do alocador. Sem réplica
  não dá para distinguir, então fica como `neutral` e item para monitorar em
  runs mais longas.
- `container_mem_anon_mb` em C3: a inclinação da segunda metade é −0,001 MB/h
  (p=0,63). A deriva some na segunda metade, então **não é persistente**.
- `storage_disk_mb` em C2: p varia de 0,07 a 0,23 entre variantes. **Não robusto.**
- Latências: inclinação pós-ponto-de-mudança ≈0. As "tendências" de C3 dependem
  inteiramente do degrau. **Não persistentes.**
- Partições alternativas: terços do período pós-warm-up; 1–24/24–48/48–72 h; e
  metades. A conclusão não muda.

## 12. Workload e explicações alternativas

- **Crescimento do dataset:** descartado. O corpus ativo é constante e
  `points_count` oscila sem tendência.
- **Taxa de operações:** confundida com o tempo por desenho (churn a taxa
  constante: tempo ∝ churn acumulado). A separação vem do contraste C2×C3,
  que tem **mesmo volume** e granularidade diferente. O kernel escala com
  operações e otimizações, e a latência não acompanha o kernel (Spearman
  pós-degrau entre kernel e p95: −0,13 a +0,19, n.s.).
- **CPU do sistema:** subida não explicada pela CPU do container (§8).
- **Ordem de calendário:** pode afetar níveis entre cenários, não a forma
  dentro de cada run. A replicação 24 h/72 h, feita em ordens diferentes,
  reduz essa preocupação para as formas temporais.
- **Instrumento:** o coletor dispara ~200 buscas por minuto de checagem nos
  quatro cenários (efeito de bloco). Pode afetar níveis absolutos, não
  contrastes.

## 13. Evidências a favor de aging

| ID | Achado | Classificação |
|---|---|---|
| F1 | Kernel/slab reclamável cresce linearmente sob churn, ausente em C0/C1, replicado em 24 h na mesma taxa, robusto e persistente | `weakly_supports_aging` (recurso; reclamável; sem impacto medido) |
| F2 | `qdrant_rss_mb` C3 +0,028 MB/h robusto; DiD +1,4 MB | `neutral` (estatisticamente detectável, praticamente desprezível) |
| F3 | Degraus de latência de insert/delete (+25–50 %) só sob churn | `neutral` (transição de regime com platô; não cumulativo) |
| F4 | `storage_disk_mb` C2 +1 % | `inconclusive` (não robusto) |

## 14. Evidências contra aging

| ID | Achado | Classificação |
|---|---|---|
| A1 | Latência de consulta p50 estável, p95/p99 **melhoram** sob churn; replicado em 24 h | `against_aging` |
| A2 | Latência de escrita plana após o ponto de mudança; degraus nos mesmos instantes em 24 h e 72 h (determinísticos, não cumulativos) | `weakly_against_aging` |
| A3 | `deleted_vectors_total`/`indexed_vector_excess` limitados e estacionários por 72 h (o otimizador acompanha o churn) | `against_aging` |
| A4 | RSS/anon do Qdrant em quase-platô; deriva ≤1 % em 72 h (RSS C3 com deriva residual ~0,03 MB/h); anon C3 plano na 2ª metade | `weakly_against_aging` |
| A5 | recall@k e sentinelas estáveis em todas as durações | `against_aging` (para qualidade) |
| A6 | Throughput de consultas estável | `weakly_against_aging` |
| A7 | Subida de CPU do sistema em C2 não aparece na CPU do container | `weakly_against_aging` (artefato/confundidor) |
| A8 | O único sinal cumulativo (kernel) é reclamável e não se correlaciona com latência ou qualidade | `weakly_against_aging` (para a relevância operacional de F1) |

## 15. Síntese entre métricas

Não há convergência do tipo "recurso ↑ + latência ↑ + qualidade ↓". O único
recurso que cresce de modo cumulativo (kernel/slab) não se acompanha de piora de
latência, throughput ou recall. As métricas que mudam (latências de escrita e de
cauda de consulta) mudam **juntas num degrau** e em direções opostas (escrita
mais lenta, consulta mais rápida). Isso caracteriza uma transição de estado do
índice, não deterioração. `container_mem_mb` e `container_mem_kernel_mb` não são
evidências independentes: a primeira contém a segunda.

## 16. Comparação com runs mais curtas

| Achado (72 h) | 24 h | Piloto 30 min |
|---|---|---|
| Kernel cresce ~1,23 (C2) / ~0,61 (C3) MB/h | **reproduzido** (1,227 / 0,611 MB/h, derivado) | curto demais |
| Degraus de latência C2 3,5 h, C3 ~14 h, depois platô | **reproduzido** (3,5 h; 13,5 h) | só o início do degrau de C2 |
| p95/p99 de consulta caem sob churn | **reproduzido** (−32 % / −34 %) | leve queda |
| RSS/anon em platô, deriva ≤1 % | reproduzido (+0,5–0,7 %) | inconclusivo (warm-up) |
| Recall estável | reproduzido | reproduzido |
| CPU do sistema sobe em C2 | reproduzido (+23 %, degrau) | — |

As runs curtas **reproduzem** os achados de 72 h e não indicam limiar além de
24 h. O que muda entre 24 h e 72 h é só a extensão do platô.

## 17. Limitações

1. **n = 1 run por condição e duração.** Nenhuma incerteza entre réplicas. O
   IC é temporal intra-run. A replicação 24 h × 72 h é uma replicação
   parcial (mesma semente, mesmo host, outro dia).
2. Cenários sequenciais, sem randomização de ordem nem blocos intercalados.
3. Um host (Fedora, 16 GB), um corpus (246 artigos), uma versão do Qdrant, um
   conjunto de parâmetros HNSW/otimizador e uma semente de churn.
4. Sem pressão de memória e sem limite de cgroup: a recuperabilidade do slab
   nunca foi exercitada, então o impacto operacional de F1 é desconhecido.
5. 72 h podem ser curtas para manifestações de aging de horizonte maior. A
   memória de kernel não mostra saturação até 72 h, e a extrapolação
   (~29 MB/dia em C2) é só aritmética.
6. Mecanismos internos (HNSW, tombstones, segmentos, dentries) **não foram
   medidos**.
7. O harness fixo não reconheceu o controle (§0). As análises de controle vêm
   de um script do agente, cujo código está versionado para auditoria.
8. Semântica de `opt_fail_count` incerta. Não foi usado.

## 18. O que os dados estabelecem

- Sob churn contínuo e de volume constante, a memória de kernel reclamável do
  container cresce de forma linear, específica do churn e reprodutível, numa
  taxa proporcional ao número de operações e otimizações.
- O estado de deleções do índice fica limitado e a memória do processo Qdrant
  estabiliza.
- Latência e qualidade de recuperação não pioram cumulativamente em 72 h. A
  latência passa por transições em degrau reprodutíveis e depois fica estável.

## 19. O que os dados não estabelecem

- Que o crescimento de slab seja um *leak* ou que leve a falha, lentidão ou
  OOM.
- Qualquer mecanismo interno do Qdrant (fragmentação HNSW, tombstones,
  compactação, fragmentação do alocador).
- Generalização para outros corpora, escalas, parâmetros, versões, hosts ou
  horizontes muito maiores que 72 h.
- Que a ausência de degradação de desempenho valha sob outras taxas de churn.

## 20. Avaliação final

> **Com base nos dados experimentais existentes, quão fortemente as observações
> são compatíveis com software aging no sistema baseado em Qdrant?**

**Fracamente, e de forma localizada.**

- *Observado:* um acúmulo linear e replicado de memória de kernel reclamável
  dirigido pelo churn; platôs de memória do processo; estado de deleção
  limitado; degraus de latência determinísticos seguidos de estabilidade;
  latência de consulta e recall estáveis ou melhores.
- *Compatível com aging:* o acúmulo de kernel/slab (cresce com o tempo de
  operação sob churn, não satura em 72 h, não aparece no controle).
- *Evidência contra aging:* ausência de degradação cumulativa de desempenho,
  throughput e qualidade; RSS em platô; índice sem acúmulo de resíduo;
  replicação das formas em 24 h.
- *Não estabelecido:* o impacto operacional do slab, os mecanismos e a
  generalidade.
- *Confiança:* **moderada** para "não há degradação cumulativa de desempenho/
  qualidade em 72 h nesta configuração" (formas replicadas, controles limpos,
  efeitos grandes em relação ao ruído). **Baixa** para qualquer
  generalização e para a relevância do slab (n=1, um host, sem pressão de
  memória).

Classificação de campanha: **mixed evidence** (inclinação contra aging do
processo, do índice e do serviço; um sinal de recurso compatível com aging no
nível SO/container).

## 21. Experimentos futuros recomendados

1. **Réplicas** de C1/C2/C3 com outras sementes de churn e ordem
   randomizada ou intercalada, para obter incerteza entre runs.
2. **Teste de pressão de memória** (cgroup `memory.max` modesto ou
   `memory.high`) para verificar se o slab é recuperado sem impacto na
   latência. Esse é o teste decisivo para F1.
3. Instrumentar `/proc/slabinfo` ou `memory.stat` (`slab_reclaimable` por
   cache: dentry, inode, xfs/ext4) e a contagem de arquivos de segmento
   criados/removidos, para testar a hipótese de dentries/inodes, hoje não
   medida.
4. Medir o estado de segmentos no instante dos degraus (3,5 h / 14 h) para
   explicar a transição de regime.
5. Runs >72 h (ex.: 7 dias) só para C1 e C2, para checar saturação do slab.
6. Variar a taxa de churn (k) e os limiares do otimizador para obter
   dose-resposta.
7. Condição de rejuvenescimento (restart do container a cada N h) para testar
   se o slab volta ao baseline.
