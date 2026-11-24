# Relatório 24 h: Qdrant, churn × controle (q24_pdfs_s42)

Gerado em 2026-11-24T21:57:21.434414+00:00 por `xiao_gist/weaviate_report.py`.
Leitura automática: confirme nas figuras antes de usar no texto.

## Execuções

| Cenário | Iterações | Horas | Término |
|---|---|---|---|
| `q_control` | 132198 | 24.00 | duration |
| `q_default` | 109920 | 24.00 | duration |
| `q_default_thr10k` | 120775 | 24.00 | duration |

## Métricas (média da 1ª hora → média da última hora)

| Métrica | Cenário | 1ª hora | Última hora | Variação | Inclinação/h | τ | Inclinação/h 2ª metade |
|---|---|---|---|---|---|---|---|
| Memória residente do processo (MB) | `q_control` | 294.1 | 294.5 | 0.12 % | 0.01856 | 0.22 | 0.143 |
| Memória residente do processo (MB) | `q_default` | 447.5 | 390.3 | -12.8 % | -0.9125 | -0.051 | -17.64 |
| Memória residente do processo (MB) | `q_default_thr10k` | 808.8 | 771.7 | -4.59 % | -0.3723 | -0.48 | -0.6834 |
| jemalloc: memória em uso (MB) | `q_control` | 96.18 | 97.19 | 1.04 % | 0.02347 | 0.58 | 0.05006 |
| jemalloc: memória em uso (MB) | `q_default` | 111.1 | 116.1 | 4.44 % | 0.2584 | 0.38 | -0.4466 |
| jemalloc: memória em uso (MB) | `q_default_thr10k` | 99.16 | 100.8 | 1.61 % | 0.04666 | 0.67 | 0.01515 |
| jemalloc: memória alocada (MB) | `q_control` | 69.6 | 70.02 | 0.611 % | 0.01446 | 0.64 | 0.03323 |
| jemalloc: memória alocada (MB) | `q_default` | 79.86 | 82.58 | 3.41 % | 0.1627 | 0.31 | -0.4199 |
| jemalloc: memória alocada (MB) | `q_default_thr10k` | 72 | 73.03 | 1.44 % | 0.02164 | 0.41 | -0.008563 |
| Disco (MB) | `q_control` | 356.5 | 356.5 | 0 % | -0 | — | -0 |
| Disco (MB) | `q_default` | 5255 | 7.614e+04 | 1.35e+03 % | 3107 | 1 | 2811 |
| Disco (MB) | `q_default_thr10k` | 1220 | 1142 | -6.44 % | -0.8342 | -0.6 | -1.272 |
| Vetores nos segmentos (vivos + deletados) | `q_control` | 6990 | 6990 | 0 % | — | — | — |
| Vetores nos segmentos (vivos + deletados) | `q_default` | 7737 | 7805 | 0.871 % | -0.2194 | -0.043 | 5.624 |
| Vetores nos segmentos (vivos + deletados) | `q_default_thr10k` | 7712 | 7710 | -0.0362 % | -0.1067 | -0.28 | -0.008961 |
| Vetores deletados pendentes | `q_control` | 0 | 0 | — % | — | — | — |
| Vetores deletados pendentes | `q_default` | 747.3 | 814.7 | 9.02 % | -0.2194 | -0.043 | 5.626 |
| Vetores deletados pendentes | `q_default_thr10k` | 722.5 | 719.7 | -0.385 % | -0.1067 | -0.28 | -0.008961 |
| Mapeamentos de memória | `q_control` | 482.8 | 485 | 0.459 % | -0 | 0.43 | -0 |
| Mapeamentos de memória | `q_default` | 1290 | 3202 | 148 % | 87.77 | 0.92 | 23.27 |
| Mapeamentos de memória | `q_default_thr10k` | 555.9 | 556.8 | 0.17 % | 0.1307 | 0.32 | -0.1666 |
| Tempo médio de consulta (ms) | `q_control` | 3.366 | 3.366 | 0.00634 % | -0.0001998 | -0.34 | -0.0001132 |
| Tempo médio de consulta (ms) | `q_default` | 3.35 | 3.202 | -4.42 % | -0.005119 | -0.78 | -0.002056 |
| Tempo médio de consulta (ms) | `q_default_thr10k` | 2.775 | 2.929 | 5.52 % | 0.003547 | 0.48 | 6.26e-05 |
| Latência p95 (ms) | `q_control` | 3.941 | 3.941 | 0.0125 % | -0.0002665 | -0.27 | 6.771e-05 |
| Latência p95 (ms) | `q_default` | 4.305 | 4.029 | -6.41 % | -0.01383 | -0.86 | -0.01543 |
| Latência p95 (ms) | `q_default_thr10k` | 3.132 | 3.309 | 5.65 % | 0.00354 | 0.42 | -0.0003412 |
| Latência p99 (ms) | `q_control` | 4.175 | 4.178 | 0.0699 % | -0.0002423 | -0.3 | 0.000142 |
| Latência p99 (ms) | `q_default` | 6.069 | 4.983 | -17.9 % | -0.05358 | -0.64 | -0.07305 |
| Latência p99 (ms) | `q_default_thr10k` | 3.554 | 3.709 | 4.37 % | 0.007576 | 0.52 | 0.0002612 |
| recall@10 | `q_control` | 1 | 1 | 0 % | — | — | — |
| recall@10 | `q_default` | 1 | 1 | -4.26e-05 % | -3.239e-08 | -0.18 | -6.874e-08 |
| recall@10 | `q_default_thr10k` | 1 | 1 | 0 % | — | — | — |
| recall@100 | `q_control` | 1 | 1 | 0 % | — | — | — |
| recall@100 | `q_default` | 1 | 1 | 0.000116 % | -4.652e-09 | -0.022 | 2.869e-08 |
| recall@100 | `q_default_thr10k` | 1 | 1 | 0 % | — | — | — |
| Pontos inalcançáveis | `q_control` | 0 | 0 | — % | — | — | — |
| Pontos inalcançáveis | `q_default` | 0.2246 | 0.01189 | -94.7 % | -0.0001836 | -0.1 | 0.0002447 |
| Pontos inalcançáveis | `q_default_thr10k` | 0 | 0 | — % | — | — | — |
| Já inalcançáveis alguma vez | `q_control` | 0 | 0 | — % | — | — | — |
| Já inalcançáveis alguma vez | `q_default` | 298.2 | 1097 | 268 % | 32.57 | 1 | 33.17 |
| Já inalcançáveis alguma vez | `q_default_thr10k` | 0 | 0 | — % | — | — | — |

## Churn × controle: `q_default` (diferença das variações)

| Métrica | Δ q_default | Δ q_control | Diferença (churn − controle) |
|---|---|---|---|
| Memória residente do processo (MB) | -57.16 | 0.354 | -57.52 |
| jemalloc: memória em uso (MB) | 4.93 | 1.004 | 3.926 |
| jemalloc: memória alocada (MB) | 2.721 | 0.4254 | 2.296 |
| Disco (MB) | 7.089e+04 | 0 | 7.089e+04 |
| Vetores nos segmentos (vivos + deletados) | 67.42 | 0 | 67.42 |
| Vetores deletados pendentes | 67.4 | 0 | 67.4 |
| Mapeamentos de memória | 1912 | 2.214 | 1910 |
| Tempo médio de consulta (ms) | -0.148 | 0.0002135 | -0.1482 |
| Latência p95 (ms) | -0.276 | 0.0004944 | -0.2765 |
| Latência p99 (ms) | -1.086 | 0.002919 | -1.089 |
| recall@10 | -4.262e-07 | 0 | -4.262e-07 |
| recall@100 | 1.164e-06 | 0 | 1.164e-06 |
| Pontos inalcançáveis | -0.2127 | 0 | -0.2127 |
| Já inalcançáveis alguma vez | 798.9 | 0 | 798.9 |

## Leitura automática: `q_default`

- Memória residente do processo (MB): sem tendência clara atribuível ao churn (τ = -0.05).
- jemalloc: memória em uso (MB): sem tendência clara atribuível ao churn (τ = 0.38).
- **Disco (MB)**: cresce com churn (τ = 1.00) muito mais que no controle, e continua crescendo na 2ª metade.
- Vetores nos segmentos (vivos + deletados): sem tendência clara atribuível ao churn (τ = -0.04).
- **Mapeamentos de memória**: cresce com churn (τ = 0.92) muito mais que no controle, e continua crescendo na 2ª metade.
- Latência p95 (ms): sem tendência clara atribuível ao churn (τ = -0.86).
- Latência p99 (ms): sem tendência clara atribuível ao churn (τ = -0.64).
- recall@10 com churn: mínimo 0.99, máximo 1.
- Pontos inalcançáveis com churn: mínimo 0, máximo 303.

Critério usado: tendência por hora com τ de Kendall > 0,6 e variação ao menos 3× a do controle. Unidade estatística = execução; com uma semente, isto é indício, não prova. Confirmar com réplicas (SEED=43, 44).

## Churn × controle: `q_default_thr10k` (diferença das variações)

| Métrica | Δ q_default_thr10k | Δ q_control | Diferença (churn − controle) |
|---|---|---|---|
| Memória residente do processo (MB) | -37.11 | 0.354 | -37.46 |
| jemalloc: memória em uso (MB) | 1.594 | 1.004 | 0.5902 |
| jemalloc: memória alocada (MB) | 1.034 | 0.4254 | 0.6083 |
| Disco (MB) | -78.54 | 0 | -78.54 |
| Vetores nos segmentos (vivos + deletados) | -2.791 | 0 | -2.791 |
| Vetores deletados pendentes | -2.782 | 0 | -2.782 |
| Mapeamentos de memória | 0.9439 | 2.214 | -1.271 |
| Tempo médio de consulta (ms) | 0.1533 | 0.0002135 | 0.1531 |
| Latência p95 (ms) | 0.177 | 0.0004944 | 0.1765 |
| Latência p99 (ms) | 0.1553 | 0.002919 | 0.1523 |
| recall@10 | 0 | 0 | 0 |
| recall@100 | 0 | 0 | 0 |
| Pontos inalcançáveis | 0 | 0 | 0 |
| Já inalcançáveis alguma vez | 0 | 0 | 0 |

## Leitura automática: `q_default_thr10k`

- Memória residente do processo (MB): sem tendência clara atribuível ao churn (τ = -0.48).
- jemalloc: memória em uso (MB): sem tendência clara atribuível ao churn (τ = 0.67).
- Disco (MB): sem tendência clara atribuível ao churn (τ = -0.60).
- Vetores nos segmentos (vivos + deletados): sem tendência clara atribuível ao churn (τ = -0.28).
- Mapeamentos de memória: sem tendência clara atribuível ao churn (τ = 0.32).
- Latência p95 (ms): sem tendência clara atribuível ao churn (τ = 0.42).
- Latência p99 (ms): sem tendência clara atribuível ao churn (τ = 0.52).
- recall@10 com churn: mínimo 1, máximo 1.
- Pontos inalcançáveis com churn: mínimo 0, máximo 0.

Critério usado: tendência por hora com τ de Kendall > 0,6 e variação ao menos 3× a do controle. Unidade estatística = execução; com uma semente, isto é indício, não prova. Confirmar com réplicas (SEED=43, 44).

![médias por hora](fig_24h.png)
