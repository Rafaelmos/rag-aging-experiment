
# Plano de Implementação — AutoResearch para Análise de Software Aging em RAG

## 1. Objetivo deste documento

Este documento registra:

- o que já foi projetado e implementado;
- a arquitetura atual do AutoResearch;
- o que ainda falta implementar;
- as decisões metodológicas importantes;
- as restrições que devem ser preservadas;
- os artefatos esperados;
- a ordem recomendada de implementação;
- os critérios para considerar o sistema pronto para execução do AutoResearch.

O objetivo é permitir a retomada futura do projeto sem perder as decisões já tomadas.

---

# 2. Contexto do projeto

O projeto investiga a seguinte hipótese:

> Sistemas RAG submetidos a execução contínua, com consultas sucessivas e alterações/churn na base de conhecimento, podem apresentar comportamento compatível com software aging.

Os dados experimentais **já foram coletados**.

Portanto, esta etapa do AutoResearch **não deve executar novos experimentos no Qdrant**.

O objetivo do AutoResearch é analisar os dados existentes e determinar se eles:

1. apoiam a hipótese de software aging;
2. contradizem a hipótese;
3. apresentam evidências mistas;
4. são inconclusivos;
5. ou são melhor explicados por fatores alternativos.

A análise deve dar prioridade aos experimentos de longa duração, especialmente:

```text
data/run_72h/
```

Os demais dados existentes em:

```text
data/
```

devem ser utilizados como evidência complementar.

---

# 3. Arquitetura planejada

A arquitetura principal é:

```text
                 ┌─────────────────┐
                 │   program.md    │
                 │                 │
                 │ Objetivos       │
                 │ Hipóteses       │
                 │ Regras          │
                 │ Critérios       │
                 └────────┬────────┘
                          │
                          ▼
                 ┌─────────────────┐
                 │    train.py     │
                 │                 │
                 │ Escolhe a       │
                 │ próxima análise │
                 └────────┬────────┘
                          │
                          ▼
                 ┌─────────────────┐
                 │   prepare.py   │
                 │                 │
                 │ Avaliador fixo  │
                 │ e imparcial     │
                 └────────┬────────┘
                          │
                          ▼
                ┌───────────────────┐
                │ Dados existentes  │
                │                   │
                │ data/run_72h/     │
                │ data/...          │
                └─────────┬─────────┘
                          │
                          ▼
                ┌───────────────────┐
                │     Análises      │
                │                   │
                │ Temporal          │
                │ Estatística       │
                │ Controle          │
                │ Robustez          │
                │ Falsificação      │
                └─────────┬─────────┘
                          │
                          ▼
                ┌───────────────────┐
                │ Evidências        │
                │                   │
                │ FOR aging         │
                │ AGAINST aging     │
                │ INCONCLUSIVE      │
                └───────────────────┘
```

---

# 4. Arquivos principais

A arquitetura mínima possui três arquivos:

```text
autoresearch/
├── program.md
├── prepare.py
└── train.py
```

## 4.1 `program.md`

### Status

**IMPLEMENTADO**

### Função

É a especificação científica do AutoResearch.

Define:

- objetivo da pesquisa;
- hipótese;
- hipótese nula;
- princípio de falsificação;
- perguntas de pesquisa;
- dados que devem ser analisados;
- métricas;
- análises;
- testes de robustez;
- explicações alternativas;
- critérios de evidência;
- artefatos esperados;
- relatório final;
- critério de parada.

### Princípio central

O AutoResearch não deve tentar "provar" software aging.

Deve investigar:

> "Os dados existentes sustentam ou contradizem a hipótese de software aging?"

---

# 5. `prepare.py`

### Status

**IMPLEMENTADO — primeira versão**

É o arquivo mais importante a ser expandido futuramente.

Ele funciona como o **avaliador fixo/harness**.

O agente não deve modificar sua lógica científica para favorecer uma conclusão.

## O que já está implementado

### 5.1 Descoberta dos dados

O script consegue procurar datasets existentes em:

```text
data/
```

e priorizar:

```text
data/run_72h/
```

Formatos considerados:

```text
.csv
.json
.jsonl
.tsv
```

---

### 5.2 Carregamento dos dados

Existe suporte para carregar os principais formatos tabulares/estruturados.

O objetivo é permitir que o avaliador trabalhe sobre os arquivos já produzidos pelo experimento.

---

### 5.3 Auditoria dos datasets

Já existe infraestrutura para identificar:

- datasets;
- quantidade de arquivos;
- número de linhas;
- colunas;
- tipos;
- valores ausentes;
- métricas numéricas;
- possíveis colunas temporais.

A auditoria é importante porque o AutoResearch não deve assumir previamente que todos os datasets possuem exatamente o mesmo schema.

---

### 5.4 Identificação de coluna temporal

O avaliador procura automaticamente possíveis colunas relacionadas a tempo.

Isso permite realizar análises como:

```text
métrica × tempo decorrido
```

quando os dados possuem informação temporal suficiente.

---

### 5.5 Classificação de métricas

Existe infraestrutura para identificar categorias de métricas, incluindo conceitos relacionados a:

- memória;
- CPU;
- latência;
- throughput;
- recall;
- precisão;
- recursos;
- qualidade.

Essa classificação deverá ser melhorada futuramente.

---

### 5.6 Estatísticas descritivas

Já existe cálculo de estatísticas básicas para métricas numéricas.

Essas estatísticas servem como primeira visão do comportamento dos dados.

---

### 5.7 Análise temporal básica

Já existe uma análise temporal inicial.

A ideia é verificar se uma métrica apresenta comportamento associado ao tempo de execução.

Exemplo conceitual:

```text
memory ~ elapsed_time
latency ~ elapsed_time
recall ~ elapsed_time
```

Também existe análise simples de comportamento entre partes iniciais e finais da execução.

---

### 5.8 Evidências preliminares

O `prepare.py` já possui uma classificação inicial de evidências.

Porém, essa classificação ainda é **preliminar**.

Ela não deve ser interpretada como uma conclusão científica definitiva sobre software aging.

---

### 5.9 Registro dos resultados

O sistema já possui infraestrutura para gerar resultados dentro de:

```text
analysis/
```

e registrar informações sobre a execução da análise.

---

### 5.10 Proteção contra conclusão automática

Existe uma salvaguarda importante:

```text
aging_confirmed = false
aging_score = None
```

Ou seja, o sistema não deve transformar automaticamente um aumento de latência ou queda de recall em "software aging confirmado".

---

# 6. `train.py`

### Status

**IMPLEMENTADO — primeira versão**

O `train.py` foi adaptado para substituir a lógica original de experimentação.

Ele não deve executar:

```text
Qdrant
ingestão
churn
novas consultas experimentais
novas coletas
```

Sua função é escolher qual análise será executada sobre os dados já existentes.

---

## 6.1 Estrutura atual

O agente pode modificar:

```python
ANALYSIS_PLAN
```

Por exemplo:

```python
ANALYSIS_PLAN = {
    "profile": "full",
    "research_question": "...",
    "primary_scope": "data/run_72h/",
    "secondary_scope": "data/",
    "direction": "neutral",
}
```

---

## 6.2 Princípio de neutralidade

O campo:

```text
direction = neutral
```

é deliberadamente importante.

O agente não deve otimizar para:

```text
evidence_for_aging
```

nem para:

```text
evidence_against_aging
```

O objetivo é maximizar a **qualidade da investigação**, e não uma conclusão específica.

---

# 7. O que ainda NÃO está implementado

Esta é a parte mais importante para a continuação do projeto.

O `program.md` especifica uma análise muito mais completa do que a primeira versão do `prepare.py`.

Portanto, o próximo grande trabalho é expandir o `prepare.py`.

---

# 8. Comparação entre controle e cenário de aging/churn

## Status

**PENDENTE**

É necessário comparar sistematicamente:

```text
controle
vs.
aging/churn
```

para cada métrica relevante.

Exemplos:

```text
RAM
CPU
latência
throughput
recall
tempo de ingestão
tempo de update
tempo de delete
```

A pergunta não deve ser apenas:

> "A latência aumentou?"

Mas:

> "A latência aumentou mais no cenário de aging/churn do que no controle?"

Essa distinção é fundamental.

---

# 9. Effect sizes

## Status

**PENDENTE**

Além de significância estatística, calcular magnitude dos efeitos.

Exemplos:

- diferença absoluta;
- diferença percentual;
- Cohen's d, quando apropriado;
- outras medidas robustas para comparação.

A análise deve responder:

> O efeito é estatisticamente detectável?

e também:

> O efeito é grande o suficiente para ser operacionalmente relevante?

---

# 10. Intervalos de confiança

## Status

**PENDENTE**

Adicionar:

- confidence intervals;
- bootstrap confidence intervals quando apropriado.

Uma estimativa sem incerteza é insuficiente para uma análise científica robusta.

---

# 11. Diferença-em-diferenças

## Status

**PENDENTE**

Quando o desenho dos dados permitir, utilizar uma abordagem semelhante a:

```text
(aging_late - aging_early)
-
(control_late - control_early)
```

Isso ajuda a separar uma tendência temporal geral de uma tendência específica do cenário de aging/churn.

A aplicação deve ser condicionada à estrutura real dos dados.

Não utilizar automaticamente quando as premissas não forem atendidas.

---

# 12. Análise por fases

## Status

**PENDENTE**

Dividir as execuções em fases, por exemplo:

```text
early
middle
late
```

e comparar:

```text
early vs middle
middle vs late
early vs late
```

Isso é particularmente importante para investigar comportamento gradual.

---

# 13. Warm-up

## Status

**PENDENTE**

É necessário verificar se tendências observadas são consequência apenas do período inicial da execução.

Comparar:

```text
com warm-up
vs.
sem warm-up
```

ou realizar análises excluindo o período inicial.

Se o efeito desaparecer após remover o warm-up, isso enfraquece a interpretação de aging.

---

# 14. Sensibilidade a outliers

## Status

**PENDENTE**

Repetir análises:

```text
com todos os dados
vs.
sem outliers
```

O objetivo é descobrir se uma conclusão depende de poucos pontos extremos.

---

# 15. Bootstrap

## Status

**PENDENTE**

Implementar bootstrap para estimar incerteza de:

- médias;
- medianas;
- diferenças;
- slopes;
- efeitos entre fases;
- diferenças entre controle e aging.

---

# 16. Correlações

## Status

**PENDENTE**

Avaliar relações entre métricas.

Exemplos:

```text
memory × latency
CPU × latency
document_count × latency
vector_count × latency
latency × recall
elapsed_time × memory
elapsed_time × latency
```

Usar métodos apropriados, por exemplo:

- Pearson;
- Spearman;
- Kendall.

Não interpretar correlação como causalidade.

---

# 17. Change-point detection

## Status

**PENDENTE**

Investigar mudanças estruturais na série temporal.

Perguntas:

- Existe um momento em que o comportamento muda?
- A degradação começa após determinado período?
- O comportamento é gradual ou episódico?
- Existem recuperações?

Isso pode ajudar a diferenciar:

```text
degradação gradual
```

de:

```text
evento isolado
```

---

# 18. Tendências não lineares

## Status

**PENDENTE**

Não assumir que aging precisa ser linear.

Avaliar:

```text
linear
monotonic
piecewise
segmented
rolling
```

Uma métrica pode:

- aumentar rapidamente e estabilizar;
- crescer lentamente;
- apresentar mudança abrupta;
- oscilar;
- deteriorar e depois recuperar.

---

# 19. Workload-adjusted analysis

## Status

**PENDENTE — MUITO IMPORTANTE**

É necessário controlar, quando possível, variáveis como:

```text
query count
query type
document count
vector count
insert count
update count
delete count
churn rate
batch size
```

Por exemplo:

Se a latência aumentou porque o número de vetores aumentou, isso não é necessariamente evidência de software aging.

A análise deve perguntar:

> A métrica piorou além do que seria esperado pelo crescimento normal do workload/estado?

---

# 20. RAG quality analysis

## Status

**PARCIALMENTE IMPLEMENTADO**

Métricas como recall podem ser analisadas temporalmente, mas ainda é necessário construir uma análise específica.

Possíveis métricas:

```text
Recall
Precision
MRR
nDCG
Hit Rate
```

É fundamental separar:

```text
degradação do sistema
```

de:

```text
mudança na qualidade da recuperação causada pelo próprio conteúdo/churn.
```

---

# 21. Análise de recursos

## Status

**PARCIAL**

Deve ser ampliada para:

```text
RSS/RAM
CPU
swap
disk usage
I/O
threads/processes
collection size
segment count
file size
```

Nem toda métrica estará disponível.

O AutoResearch deve analisar **somente métricas realmente existentes nos dados**.

---

# 22. Análise de performance

## Status

**PARCIAL**

Expandir para:

```text
mean latency
p50
p95
p99
throughput
QPS
insert time
update time
delete time
query time
```

Dar preferência a métricas robustas como medianas e percentis quando apropriado.

---

# 23. Análise de replicação

## Status

**PENDENTE**

Não tratar milhares de observações temporais como milhares de experimentos independentes.

É necessário considerar a unidade experimental real:

```text
run
```

e comparar múltiplas execuções quando disponíveis.

Pergunta principal:

> O padrão aparece em diferentes runs?

Um efeito presente em apenas uma execução deve receber confiança menor.

---

# 24. Evidências contra software aging

## Status

**PENDENTE — PRIORIDADE ALTA**

O sistema precisa procurar explicitamente evidências que enfraqueçam a hipótese.

Exemplos:

### Caso 1

A métrica piora tanto no controle quanto no aging.

Interpretação:

```text
evidência contra uma explicação específica de aging/churn
```

---

### Caso 2

A tendência desaparece quando o workload é controlado.

Interpretação:

```text
possível explicação por workload
```

---

### Caso 3

A tendência aparece somente no warm-up.

Interpretação:

```text
provável efeito de inicialização
```

---

### Caso 4

O efeito desaparece após remover outliers.

Interpretação:

```text
resultado pouco robusto
```

---

### Caso 5

Não existe tendência consistente em múltiplas runs.

Interpretação:

```text
evidência insuficiente para aging
```

---

# 25. Síntese entre métricas

## Status

**PENDENTE**

A conclusão não deve depender de uma única métrica.

Idealmente, procurar convergência entre categorias:

```text
Recursos
      ↓
RAM ↑
      +
Performance
      ↓
latência ↑
      +
Qualidade
      ↓
recall ↓
```

Um padrão convergente é mais informativo do que uma alteração isolada.

Porém, convergência também não prova causalidade automaticamente.

---

# 26. Comparação com runs menores

## Status

**PENDENTE**

Os dados de menor duração devem ser utilizados como contexto.

Perguntas:

- O comportamento observado em 72h já aparece em runs curtas?
- O efeito cresce com a duração?
- Existe um limiar temporal?
- O efeito é específico da execução de 72h?
- O comportamento é consistente?

As execuções de 72h permanecem como foco principal.

---

# 27. Classificação final das evidências

## Status

**PARCIAL**

A classificação final deverá utilizar categorias como:

```text
SUPPORTING
WEAKLY_SUPPORTING
MIXED
INCONCLUSIVE
WEAKLY_AGAINST
AGAINST
```

Essa classificação deve considerar:

- tamanho do efeito;
- consistência temporal;
- controle;
- robustez;
- replicação;
- explicações alternativas;
- relevância prática.

---

# 28. Mecanismos internos do Qdrant

## Regra importante

Não afirmar causalidade de mecanismos que não foram medidos.

Por exemplo, não escrever:

> "HNSW fragmentation caused the degradation."

se o experimento não mediu diretamente fragmentação do HNSW.

Também não afirmar:

> "tombstones caused the aging"

sem dados que demonstrem isso.

A formulação correta é:

> "The observed behavior is compatible with software aging, although the specific internal mechanism was not directly measured."

---

# 29. Estrutura de artefatos desejada

Quando o `prepare.py` estiver completo, a estrutura esperada é:

```text
analysis/
├── audit/
│   ├── dataset_inventory.csv
│   ├── missing_values.csv
│   ├── data_quality.md
│   └── schema_summary.json
│
├── descriptive/
│   ├── summary_statistics.csv
│   └── distributions/
│
├── temporal/
│   ├── trends.csv
│   ├── slopes.csv
│   ├── correlations.csv
│   └── change_points.csv
│
├── comparisons/
│   ├── aging_vs_control.csv
│   ├── effect_sizes.csv
│   └── difference_in_differences.csv
│
├── robustness/
│   ├── bootstrap.csv
│   ├── outlier_sensitivity.csv
│   ├── warmup_sensitivity.csv
│   └── temporal_sensitivity.csv
│
├── evidence/
│   ├── evidence_for_aging.csv
│   ├── evidence_against_aging.csv
│   └── evidence_matrix.csv
│
├── figures/
│   ├── metric_vs_time/
│   ├── control_vs_aging/
│   ├── phase_comparisons/
│   └── correlations/
│
├── research_log/
│   └── analysis_log.csv
│
└── final_report.md
```

---

# 30. Gráficos desejados

Também deverá haver gráficos para:

### Tendências temporais

```text
metric × elapsed time
```

### Controle vs aging

```text
control × aging
```

### Fases

```text
early × middle × late
```

### Distribuições

```text
latency
memory
CPU
recall
```

### Correlações

```text
memory × latency
workload × latency
```

### Robustez

Comparação:

```text
full data
vs.
no warm-up
vs.
no outliers
```

---

# 31. Log de pesquisa

O AutoResearch deverá registrar cada tentativa.

Exemplo:

```text
attempt
date
analysis
question
datasets
method
result
evidence_for
evidence_against
limitations
next_question
```

O objetivo é evitar que o agente repita análises sem necessidade.

---

# 32. Critério de parada

O AutoResearch não deve simplesmente parar depois de um número arbitrário de tentativas.

A campanha pode ser considerada suficientemente explorada quando:

- todas as métricas importantes disponíveis foram analisadas;
- todos os runs de 72h foram analisados;
- controle foi comparado quando possível;
- tendências temporais foram avaliadas;
- efeitos foram quantificados;
- incerteza foi estimada;
- robustez foi testada;
- outliers foram avaliados;
- warm-up foi avaliado;
- workload foi considerado;
- runs menores foram comparados;
- evidências contra aging foram procuradas;
- inconsistências foram investigadas;
- a matriz de evidências está completa;
- nenhuma questão importante não explorada provavelmente mudaria a conclusão.

---

# 33. Ordem recomendada de implementação

Não implementar tudo de uma vez.

A ordem recomendada é:

## Fase 1 — consolidar infraestrutura

1. Melhorar auditoria.
2. Normalizar schemas.
3. Identificar runs.
4. Identificar cenário/control.
5. Identificar timestamps.
6. Identificar métricas.

---

## Fase 2 — análise temporal

7. Tendências lineares.
8. Tendências monotônicas.
9. Rolling statistics.
10. Early/middle/late.
11. Change points.

---

## Fase 3 — comparação experimental

12. Aging vs control.
13. Effect sizes.
14. Confidence intervals.
15. Difference-in-differences quando aplicável.

---

## Fase 4 — robustez

16. Warm-up sensitivity.
17. Outlier sensitivity.
18. Bootstrap.
19. Diferentes definições de fase.
20. Diferentes métodos de tendência.

---

## Fase 5 — explicações alternativas

21. Workload adjustment.
22. Document/vector growth.
23. Query mix.
24. Churn intensity.
25. Data-size effects.

---

## Fase 6 — replicação

26. Comparar runs.
27. Comparar 72h com runs menores.
28. Verificar consistência entre execuções.

---

## Fase 7 — síntese científica

29. Evidências favoráveis.
30. Evidências contrárias.
31. Evidências inconclusivas.
32. Cross-metric synthesis.
33. Limitações.
34. Conclusão.

---

# 34. Regra científica central

A regra mais importante para toda a implementação futura é:

> **Não transformar uma tendência observada em uma afirmação causal de software aging sem eliminar explicações alternativas plausíveis.**

Exemplo:

```text
latência aumentou
```

não significa automaticamente:

```text
software aging ocorreu
```

É necessário investigar:

```text
latência aumentou
        │
        ├── workload aumentou?
        │
        ├── dataset aumentou?
        │
        ├── query mix mudou?
        │
        ├── warm-up?
        │
        ├── outliers?
        │
        ├── controle também aumentou?
        │
        ├── ocorre em outras runs?
        │
        └── efeito é robusto?
```

Somente depois disso a evidência pode ser classificada.

---

# 35. O que NÃO fazer

O AutoResearch não deve:

- coletar novos dados;
- executar novos experimentos no Qdrant;
- alterar os dados brutos;
- escolher análises apenas porque produzem resultados favoráveis;
- tratar correlação como causalidade;
- tratar significância estatística como prova de aging;
- tratar queda de recall isoladamente como aging;
- tratar milhares de observações temporais como milhares de experimentos;
- afirmar mecanismos internos não medidos;
- ignorar o controle;
- ignorar explicações alternativas;
- ignorar evidências contra a hipótese.

---

# 36. Estado atual resumido

| Componente | Estado |
|---|---|
| `program.md` | Implementado |
| `prepare.py` | Implementado — primeira versão |
| `train.py` | Implementado — primeira versão |
| Dataset discovery | Implementado |
| Auditoria | Implementado |
| Estatísticas descritivas | Implementado |
| Tendência temporal básica | Implementado |
| Evidência preliminar | Implementado |
| Controle vs aging | Pendente |
| Effect sizes | Pendente |
| Confidence intervals | Pendente |
| Difference-in-differences | Pendente |
| Análise por fases | Pendente |
| Warm-up | Pendente |
| Outliers | Pendente |
| Bootstrap | Pendente |
| Correlações | Pendente |
| Change points | Pendente |
| Workload adjustment | Pendente |
| Replicação | Pendente |
| Runs menores | Pendente |
| Evidências contra aging | Pendente |
| Síntese cross-metric | Pendente |
| Gráficos completos | Pendente |
| Relatório científico final automatizado | Pendente |

---

# 37. Próximo passo

O próximo trabalho recomendado é:

> **Expandir o `prepare.py` para implementar as análises pendentes, mantendo o `prepare.py` como avaliador fixo e imparcial.**

A sequência ideal é:

```text
prepare.py
    ↓
auditoria robusta
    ↓
normalização dos datasets
    ↓
temporal analysis
    ↓
control vs aging
    ↓
effect sizes + CI
    ↓
robustness
    ↓
workload adjustment
    ↓
replication
    ↓
falsification
    ↓
evidence synthesis
    ↓
final report
```

Somente depois disso o AutoResearch deverá ser executado de forma completa.

---

# 38. Estado conceitual final desejado

A arquitetura final deverá permitir que o agente faça algo como:

```text
Tentativa 1
    ↓
Auditar dados

Tentativa 2
    ↓
Analisar tendências de 72h

Tentativa 3
    ↓
Comparar controle vs aging

Tentativa 4
    ↓
Investigar workload

Tentativa 5
    ↓
Testar robustez

Tentativa 6
    ↓
Investigar change points

Tentativa 7
    ↓
Comparar replicações

Tentativa 8
    ↓
Buscar evidências contra aging

Tentativa 9
    ↓
Resolver inconsistências

Tentativa 10
    ↓
Síntese final
```

O agente deve escolher a próxima análise com base em:

> **qual análise tem maior potencial de reduzir a incerteza científica atual?**

e não:

> **qual análise tem maior probabilidade de confirmar software aging?**

Esse princípio deve permanecer inalterado durante toda a evolução do AutoResearch.