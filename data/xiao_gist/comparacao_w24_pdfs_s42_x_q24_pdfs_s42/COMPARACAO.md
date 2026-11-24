# Comparação Weaviate × Qdrant × hnswlib, 24 h por cenário

weaviate: `data/xiao_gist/w24_pdfs_s42` · qdrant: `data/xiao_gist/q24_pdfs_s42`

## Execuções

| Cenário | Iterações | Horas | Inserções (milhões) |
|---|---|---|---|
| Weaviate com churn (w_default) | 21405 | 24.00 | 7.47 |
| Weaviate controle (w_control) | 60218 | 24.00 | 0.00 |
| Qdrant com churn (q_default) | 109920 | 24.00 | 38.36 |
| Qdrant controle (q_control) | 132198 | 24.00 | 0.00 |
| Qdrant com churn, limiar padrão (suporte) | 120775 | 24.00 | 42.15 |

## Métricas

Início e fim = média da 1ª e da última hora. Por hora = reta ajustada sobre todas as iterações. τ = Kendall sobre as médias horárias. Por milhão de inserções = reta ajustada contra as inserções acumuladas (só churn). Efeito do churn = variação com churn − variação no controle do mesmo motor.

| Métrica | Motor | Churn: início → fim | Churn: por hora | Churn: τ | Churn: por milhão de inserções | Controle: início → fim | Efeito do churn |
|---|---|---|---|---|---|---|---|
| Memória residente (MB) | weaviate | 345.8 → 1.003 | 27.13 | 1 | 87.28 | 213.9 → 218.9 | 651.7 |
| Memória residente (MB) | qdrant | 447.5 → 390.3 | -0.1507 | -0.058 | -0.09246 | 294.1 → 294.5 | -57.51 |
| Alocador: memória alocada (MB) | weaviate | 136 → 553.1 | 17.04 | 0.99 | 54.82 | 67.63 → 73.82 | 410.8 |
| Alocador: memória alocada (MB) | qdrant | 79.87 → 82.58 | 0.1857 | 0.31 | 0.1164 | 69.6 → 70.02 | 2.297 |
| Alocador: memória em uso (MB) | weaviate | 162.4 → 599 | 17.82 | 0.99 | 57.32 | 82.93 → 90.72 | 428.7 |
| Alocador: memória em uso (MB) | qdrant | 111.1 → 116.1 | 0.287 | 0.38 | 0.1798 | 96.19 → 97.19 | 3.929 |
| Tamanho do índice | weaviate | 185.140 → 8.503.788 | 346.312 | 0.98 | 1.113.799 | 7.000 → 7.000 | 8.318.647 |
| Tamanho do índice | qdrant | 7.737 → 7.805 | 1.414 | -0.036 | 0.8841 | 6.990 → 6.990 | 67.54 |
| Deletados pendentes | weaviate | 13.940 → 14.415 | -1.737 | -0.029 | -5.282 | 0 → 0 | 475 |
| Deletados pendentes | qdrant | 747.2 → 814.7 | 1.414 | -0.036 | 0.884 | 0 → 0 | 67.52 |
| Disco (MB) | weaviate | 91.92 → 167.4 | 2.837 | 0.59 | 9.139 | 16.33 → 32.75 | 59.05 |
| Disco (MB) | qdrant | 5.253 → 76.141 | 3.120 | 1 | 1.954 | 356.6 → 356.5 | 70.888 |
| Threads | weaviate | 22 → 23 | 0.01782 | 0.4 | 0.05756 | 22 → 24 | -0.9978 |
| Threads | qdrant | 129.3 → 132.6 | 0.07435 | 0.75 | 0.04657 | 123.5 → 124 | 2.903 |
| Arquivos abertos | weaviate | 10.92 → 10.92 | 0.0001857 | 0.12 | 0.0005891 | 9.032 → 9 | 0.03224 |
| Arquivos abertos | qdrant | 2.027 → 2.065 | 0.0006459 | 0.15 | 0.0004049 | 2 → 2 | 0.03761 |
| Mapeamentos de memória | weaviate | — → — | — | — | — | — → — | — |
| Mapeamentos de memória | qdrant | 1.290 → 3.202 | 91.41 | 0.92 | 57.25 | 482.8 → 485 | 1.910 |
| Memória de kernel do cgroup (MB) | weaviate | 5.002 → 18.49 | 0.5795 | 1 | 1.864 | 16.98 → 18.53 | 11.93 |
| Memória de kernel do cgroup (MB) | qdrant | 14.53 → 42.22 | 0.6701 | 0.56 | 0.4197 | 6.637 → 6.772 | 27.55 |
| Tempo médio de consulta (ms) | weaviate | 9.01 → 9.39 | 0.007938 | 0.36 | 0.0256 | 4.782 → 4.795 | 0.3669 |
| Tempo médio de consulta (ms) | qdrant | 3.35 → 3.202 | -0.005383 | -0.78 | -0.003372 | 3.366 → 3.366 | -0.1484 |
| Latência p95 (ms) | weaviate | 10.87 → 11.37 | 0.01008 | 0.34 | 0.03251 | 5.536 → 5.56 | 0.4718 |
| Latência p95 (ms) | qdrant | 4.305 → 4.029 | -0.01332 | -0.86 | -0.008341 | 3.941 → 3.941 | -0.2767 |
| Latência p99 (ms) | weaviate | 11.35 → 12.05 | 0.0192 | 0.56 | 0.06185 | 5.799 → 5.843 | 0.657 |
| Latência p99 (ms) | qdrant | 6.069 → 4.982 | -0.05451 | -0.64 | -0.03414 | 4.175 → 4.178 | -1.09 |
| recall@10 | weaviate | 1 → 1 | 2.332e-07 | 0.26 | 7.489e-07 | 1 → 1 | 0 |
| recall@10 | qdrant | 1 → 1 | -1.151e-07 | -0.18 | -7.211e-08 | 1 → 1 | -4.249e-07 |
| recall@100 | weaviate | 0.9999 → 0.9999 | -1.954e-07 | -0.029 | -6.223e-07 | 1 → 1 | 1.893e-06 |
| recall@100 | qdrant | 1 → 1 | -9.241e-08 | -0.022 | -5.791e-08 | 1 → 1 | 1.166e-06 |
| Pontos inalcançáveis agora | weaviate | 0 → 0 | -1.409e-05 | -0.1 | -4.492e-05 | 0 → 0 | 0 |
| Pontos inalcançáveis agora | qdrant | 0.2248 → 0.01189 | -0.002276 | -0.11 | -0.001428 | 0 → 0 | -0.2129 |
| Inalcançáveis em algum momento | weaviate | 0 → 4 | 0.1635 | 0.82 | 0.526 | 0 → 0 | 4 |
| Inalcançáveis em algum momento | qdrant | 298.1 → 1.097 | 33.15 | 1 | 20.76 | 0 → 0 | 799 |
| Inserção (ms por ponto) | weaviate | 3.723 → 3.758 | 0.0009913 | 0.47 | 0.003198 | — → — | — |
| Inserção (ms por ponto) | qdrant | 0.1183 → 0.1648 | 0.001 | 0.56 | 0.0006268 | — → — | — |
| Deleção (ms por ponto) | weaviate | 0.04002 → 0.1091 | 0.002449 | 0.86 | 0.007875 | — → — | — |
| Deleção (ms por ponto) | qdrant | 0.02084 → 0.03084 | 0.0001171 | 0.08 | 7.342e-05 | — → — | — |
| Tempo por iteração (s) | weaviate | 3.939 → 4.076 | 0.004571 | 0.64 | 0.01495 | 1.42 → 1.427 | 0.1304 |
| Tempo por iteração (s) | qdrant | 0.7386 → 0.7779 | 0.0004327 | 0.26 | 0.0002716 | 0.6446 → 0.6448 | 0.03908 |

## Suporte: Qdrant com o limiar de indexação padrão (10.000 KB)

| Métrica | q_default (limiar 1 KB) | q_default_thr10k (limiar padrão) |
|---|---|---|
| Memória residente (MB) | 447.5 → 390.3 | 808.7 → 771.7 |
| Alocador: memória alocada (MB) | 79.87 → 82.58 | 72 → 73.03 |
| Alocador: memória em uso (MB) | 111.1 → 116.1 | 99.17 → 100.8 |
| Tamanho do índice | 7.737 → 7.805 | 7.712 → 7.710 |
| Deletados pendentes | 747.2 → 814.7 | 722.4 → 719.7 |
| Disco (MB) | 5.253 → 76.141 | 1.220 → 1.142 |
| Threads | 129.3 → 132.6 | 127.6 → 129.1 |
| Arquivos abertos | 2.027 → 2.065 | 2.03 → 2.035 |
| Mapeamentos de memória | 1.290 → 3.202 | 555.9 → 556.8 |
| Memória de kernel do cgroup (MB) | 14.53 → 42.22 | 10.2 → 58.23 |
| Tempo médio de consulta (ms) | 3.35 → 3.202 | 2.775 → 2.929 |
| Latência p95 (ms) | 4.305 → 4.029 | 3.132 → 3.309 |
| Latência p99 (ms) | 6.069 → 4.982 | 3.554 → 3.709 |
| recall@10 | 1 → 1 | 1 → 1 |
| recall@100 | 1 → 1 | 1 → 1 |
| Pontos inalcançáveis agora | 0.2248 → 0.01189 | 0 → 0 |
| Inalcançáveis em algum momento | 298.1 → 1.097 | 0 → 0 |
| Inserção (ms por ponto) | 0.1183 → 0.1648 | 0.1158 → 0.1337 |
| Deleção (ms por ponto) | 0.02084 → 0.03084 | 0.02813 → 0.03383 |
| Tempo por iteração (s) | 0.7386 → 0.7779 | 0.6585 → 0.7242 |

## O que cada linha compara

| Métrica | Weaviate | Qdrant | hnswlib | Observação |
|---|---|---|---|---|
| Memória residente (MB) | `server_rss_mb` | `qdrant_rss_mb` | `client_rss_mb` | psutil; no hnswlib é o processo Python que contém o índice |
| Alocador: memória alocada (MB) | `go_heap_alloc_mb` | `jemalloc_allocated_mb` | — | Go heap alloc × jemalloc allocated |
| Alocador: memória em uso (MB) | `go_heap_inuse_mb` | `jemalloc_active_mb` | — | Go heap in-use × jemalloc active |
| Tamanho do índice | `w_vector_index_size` | `seg_vectors` | `hnsw_element_count` | Weaviate: posições reservadas; Qdrant: vetores nos segmentos (vivos + deletados); hnswlib: elementos no índice (máximo fixo em N) |
| Deletados pendentes | `w_tombstones` | `seg_deleted_vectors` | `struct_n_deleted_slots` | tombstones × vetores deletados nos segmentos × posições marcadas como deletadas (a cada 100 iterações) |
| Disco (MB) | `storage_disk_mb` | `storage_disk_mb` | `index_file_mb` | pasta de dados; no hnswlib, o arquivo do índice salvo |
| Threads | `server_threads` | `qdrant_threads` | `proc_threads` | psutil |
| Arquivos abertos | `server_open_files` | `qdrant_open_files` | — | psutil |
| Mapeamentos de memória | `server_mmaps` | `qdrant_mmaps` | `proc_mmaps` | /proc/<pid>/maps |
| Memória de kernel do cgroup (MB) | `container_mem_kernel_mb` | `container_mem_kernel_mb` | — | só vale se o servidor rodou no próprio cgroup |
| Tempo médio de consulta (ms) | `query_time_avg_ms` | `query_time_avg_ms` | `query_time_avg_ms` | 60 consultas, uma a uma |
| Latência p95 (ms) | `lat_p95_ms` | `lat_p95_ms` | `lat_p95_ms` |  |
| Latência p99 (ms) | `lat_p99_ms` | `lat_p99_ms` | `lat_p99_ms` |  |
| recall@10 | `recall_at_10` | `recall_at_10` | `recall_at_10` | ef = 800 |
| recall@100 | `recall_at_100` | `recall_at_100` | `recall_at_100` | ef = 800 |
| Pontos inalcançáveis agora | `unreach_q0` | `unreach_q0` | `unreach_q0` | busca exaustiva (ef = N) |
| Inalcançáveis em algum momento | `unreach_ever` | `unreach_ever` | `unreach_ever` |  |
| Inserção (ms por ponto) | `insert_ms_per_point` | `insert_ms_per_point` | `insert_ms_per_point` |  |
| Deleção (ms por ponto) | `delete_ms_per_point` | `delete_ms_per_point` | `delete_ms_per_point` |  |
| Tempo por iteração (s) | `iter_wall_s` | `iter_wall_s` | `iter_wall_s` |  |

Ressalvas: uma semente por cenário; execuções em sequência; cada motor faz quantas iterações conseguir em 24 h, por isso compare também por milhão de inserções. O "tamanho do índice" não é a mesma grandeza nos três motores; compare a tendência, não o valor.

![séries](fig_series.png)

![por inserções](fig_por_insercoes.png)
