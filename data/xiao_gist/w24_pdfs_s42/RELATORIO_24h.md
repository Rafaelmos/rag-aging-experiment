# Relatório 24 h: Weaviate, churn × controle (w24_pdfs_s42)

Gerado em 2026-11-08T03:34:51.038337+00:00 por `xiao_gist/weaviate_report.py`.
Leitura automática: confirme nas figuras antes de usar no texto.

## Execuções

| Cenário | Iterações | Horas | Término |
|---|---|---|---|
| `w_control` | 60218 | 24.00 | duration |
| `w_default` | 21405 | 24.00 | duration |

## Métricas (média da 1ª hora → média da última hora)

| Métrica | Cenário | 1ª hora | Última hora | Variação | Inclinação/h | τ | Inclinação/h 2ª metade |
|---|---|---|---|---|---|---|---|
| Memória residente do processo (MB) | `w_control` | 213.6 | 218.3 | 2.21 % | 0.2857 | 0.81 | 0.3675 |
| Memória residente do processo (MB) | `w_default` | 345.3 | 1002 | 190 % | 27.38 | 1 | 22.67 |
| Heap do Go em uso (MB) | `w_control` | 82.92 | 90.73 | 9.41 % | 0.08697 | 0.53 | 0.09064 |
| Heap do Go em uso (MB) | `w_default` | 162.6 | 599 | 268 % | 18.18 | 0.99 | 16 |
| Heap do Go alocado (MB) | `w_control` | 67.62 | 73.83 | 9.18 % | 0.07563 | 0.41 | 0.07542 |
| Heap do Go alocado (MB) | `w_default` | 136.2 | 553.1 | 306 % | 17.3 | 0.99 | 15.6 |
| Disco (MB) | `w_control` | 16.33 | 32.75 | 101 % | 0.4327 | 0.82 | -0 |
| Disco (MB) | `w_default` | 92.23 | 167.1 | 81.2 % | 2.833 | 0.59 | -0.2196 |
| Capacidade do índice | `w_control` | 7000 | 7000 | 0 % | — | — | — |
| Capacidade do índice | `w_default` | 1.863e+05 | 8.508e+06 | 4.47e+03 % | 3.49e+05 | 0.98 | 3.286e+05 |
| Tombstones pendentes | `w_control` | 0 | 0 | — % | — | — | — |
| Tombstones pendentes | `w_default` | 1.396e+04 | 1.439e+04 | 3.1 % | -1.906 | -0.065 | 0.2975 |
| Tempo médio de consulta (ms) | `w_control` | 4.782 | 4.794 | 0.269 % | 0.0007406 | 0.64 | 0.0004244 |
| Tempo médio de consulta (ms) | `w_default` | 9.015 | 9.386 | 4.11 % | 0.007837 | 0.39 | -0.003074 |
| Latência p95 (ms) | `w_control` | 5.536 | 5.56 | 0.434 % | 0.001117 | 0.62 | 0.0005103 |
| Latência p95 (ms) | `w_default` | 10.88 | 11.36 | 4.45 % | 0.009918 | 0.37 | -0.006279 |
| Latência p99 (ms) | `w_control` | 5.8 | 5.843 | 0.745 % | 0.001342 | 0.65 | 0.0009061 |
| Latência p99 (ms) | `w_default` | 11.36 | 12.05 | 6.08 % | 0.01857 | 0.57 | 0.005706 |
| recall@10 | `w_control` | 1 | 1 | 0 % | — | — | — |
| recall@10 | `w_default` | 1 | 1 | 0 % | -0 | 0.26 | -0 |
| recall@100 | `w_control` | 1 | 1 | 0 % | — | — | — |
| recall@100 | `w_default` | 0.9999 | 0.9999 | 0.000124 % | -1.135e-07 | -0.043 | -2.024e-06 |
| Pontos inalcançáveis | `w_control` | 0 | 0 | — % | — | — | — |
| Pontos inalcançáveis | `w_default` | 0 | 0 | — % | -0 | -0.1 | -0 |
| Já inalcançáveis alguma vez | `w_control` | 0 | 0 | — % | — | — | — |
| Já inalcançáveis alguma vez | `w_default` | 0 | 4 | — % | 0.1429 | 0.82 | -0 |

## Churn × controle (diferença das variações)

| Métrica | Δ w_default | Δ w_control | Diferença (churn − controle) |
|---|---|---|---|
| Memória residente do processo (MB) | 656.2 | 4.716 | 651.5 |
| Heap do Go em uso (MB) | 436.4 | 7.806 | 428.6 |
| Heap do Go alocado (MB) | 416.9 | 6.208 | 410.7 |
| Disco (MB) | 74.86 | 16.42 | 58.44 |
| Capacidade do índice | 8.322e+06 | 0 | 8.322e+06 |
| Tombstones pendentes | 433.4 | 0 | 433.4 |
| Tempo médio de consulta (ms) | 0.3701 | 0.01285 | 0.3573 |
| Latência p95 (ms) | 0.4843 | 0.02404 | 0.4602 |
| Latência p99 (ms) | 0.6904 | 0.04318 | 0.6473 |
| recall@10 | 0 | 0 | 0 |
| recall@100 | 1.243e-06 | 0 | 1.243e-06 |
| Pontos inalcançáveis | 0 | 0 | 0 |
| Já inalcançáveis alguma vez | 4 | 0 | 4 |

## Leitura automática

- **Memória residente do processo (MB)**: cresce com churn (τ = 1.00) muito mais que no controle, e continua crescendo na 2ª metade.
- **Heap do Go em uso (MB)**: cresce com churn (τ = 0.99) muito mais que no controle, e continua crescendo na 2ª metade.
- Disco (MB): sem tendência clara atribuível ao churn (τ = 0.59).
- **Capacidade do índice**: cresce com churn (τ = 0.98) muito mais que no controle, e continua crescendo na 2ª metade.
- Latência p95 (ms): sem tendência clara atribuível ao churn (τ = 0.37).
- Latência p99 (ms): sem tendência clara atribuível ao churn (τ = 0.57).
- recall@10 com churn: mínimo 0.9983, máximo 1.
- Pontos inalcançáveis com churn: mínimo 0, máximo 4.

Critério usado: tendência por hora com τ de Kendall > 0,6 e variação ao menos 3× a do controle. Unidade estatística = execução; com uma semente, isto é indício, não prova. Confirmar com réplicas (SEED=43, 44).

![médias por hora](fig_24h.png)
