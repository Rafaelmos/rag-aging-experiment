# Aging Analysis Package

## Como instalar

No seu `venv`:

```bash
pip install pandas numpy matplotlib scipy pymannkendall
```

Se o seu `requirements.txt` já possui algumas dessas dependências, instale apenas as que faltarem.

## Onde colocar

Copie:

```text
analyze_aging.py
```

para:

```text
RAG-AGING-EXPERIMENT/
```

O script espera encontrar:

```text
RAG-AGING-EXPERIMENT/
├── data/
├── analysis_and_graphics/
├── analyze_aging.py
└── ...
```

## Executar

A partir da raiz do projeto:

```bash
python analyze_aging.py
```

## O que será produzido

```text
analysis_and_graphics/
├── figures/
│   ├── timeseries_*.png
│   ├── latency_delete_p50_ms.png
│   ├── latency_delete_p95_ms.png
│   ├── latency_delete_p99_ms.png
│   ├── latency_insert_*.png
│   ├── latency_query_*.png
│   └── extreme_latency_counts.png
│
├── tables/
│   ├── mann_kendall_sen_all_metrics.csv
│   ├── sen_slope_control_vs_churn.csv
│   ├── summary_primary_metrics.csv
│   ├── latency_15min_aggregated.csv
│   └── extreme_latency_counts.csv
│
├── report/
│   └── analysis_report.txt
│
└── analysis_results.csv
```

## Importante sobre Mann-Kendall

O teste é aplicado às séries temporais das métricas do collector.

Para `delete`, `insert` e `query`, o script não aplica Mann-Kendall diretamente sobre cada operação individual. Ele primeiro calcula P50, P95, P99 e máximo em janelas de 15 minutos.

Isso é intencional: milhares de operações individuais não devem ser tratadas automaticamente como milhares de observações temporais independentes.

## Como interpretar

- `p < 0.05`: evidência estatística de tendência monotônica.
- `Sen > 0`: tendência crescente.
- `Sen < 0`: tendência decrescente.
- Para métricas em que maior valor significa piora, tendência positiva pode ser compatível com degradação.
- Para `recall_at_k`, tendência negativa é compatível com degradação.

Não use "p < 0.05 = aging".

A análise deve considerar:

1. tendência;
2. magnitude da inclinação;
3. persistência;
4. Control vs Natural vs Artificial;
5. indicadores internos;
6. indicadores externos;
7. eventos do optimizer/status;
8. possíveis confundidores.

## Relação com Xiao

O pacote não calcula "unreachable points", porque essa métrica estrutural pertence ao experimento de Xiao e não está disponível diretamente nos CSVs do Qdrant.

O `indexed_points_gap` é tratado apenas como indicador operacional do experimento atual.
