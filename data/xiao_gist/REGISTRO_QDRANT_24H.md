# Registro: campanha de 24 h do Qdrant (pdfs, semente 42)

Campanha que reproduz para o Qdrant o protocolo do w24 do Weaviate (`data/xiao_gist/w24_pdfs_s42`).
Este documento registra o que foi executado, como, o que saiu e o que ficou fora do git. É um
registro da execução, não a análise dos resultados.

## 1. Identificação

| Item | Valor |
|---|---|
| Branch / commit do código | `exp/qdrant-24h` / `9c4610f` |
| Servidor | Qdrant 1.19.1 (binário oficial, commit `6ab21ca`), sha256 `eef986e7…1085` conferido com a release |
| Cliente | qdrant-client 1.20.0 (o servidor é 1.19.1) |
| Python | 3.14.10 (o w24 usou 3.14.8) |
| Máquina | Fedora 44, kernel 7.2.15, 8 núcleos / 16 lógicos, 16 GB de RAM |
| Dataset | `pdfs`: 6.990 vetores de 384 dimensões, 60 consultas, ground truth `gt_n6990_q60_k100.ivecs` |
| Isolamento | servidor no próprio cgroup (`systemd-run --user --scope`), alvos de suspensão `masked`, container `qdrant-aging` desligado durante a campanha |

## 2. Configuração (igual nas condições, salvo o indicado)

- Distância Euclid; HNSW `m` = 32, `ef_construct` = 600, `full_scan_threshold` = 10 KB.
- Otimizador padrão: `deleted_threshold` 0,2, `vacuum_min_vector_number` 1000, `default_segment_number` 0 (automático: 8 segmentos com 16 CPUs).
- `indexing_threshold` = 1 KB (q_default, q_control) ou 10.000 KB, o padrão do Qdrant (q_default_thr10k).
- Não espera o otimizador entre iterações (`wait_optimizer` = false).
- Churn de 5 % por iteração (349 pontos), ids alternando entre i e i+N; q_control sem churn.
- Consultas uma a uma (`SEQUENTIAL_QUERIES`), recall com ef = 800, inalcançáveis por busca exaustiva,
  autoverificação de 2.000 pontos a cada 10 iterações, escada de ef (50…1600) a cada 100 iterações.
- Duração: 24 h por condição.

As divergências em relação ao w24 levantadas na leitura do código estão em `GUIA_QDRANT_24H.md`
(fora do repositório). Entre elas: a escada de ef e a autoverificação usam consultas em lote.
Além disso, o ef = 50 não equivale ao do Weaviate, porque cada consulta percorre 8 segmentos.

## 3. Execução

Comando único, em sessão tmux, a partir da raiz do clone:

```bash
./xiao_gist/run_q24.sh                               # q_default + q_control
./xiao_gist/run_q24.sh SCENARIOS=q_default_thr10k    # suporte
./xiao_gist/run_rejuv_qdrant.sh                      # rejuvenescimento a cada 2 h
```

Antes houve um ensaio curto (`q_teste`, ~6 min por condição, 19/11). Ele não está no git.
Os ensaios curtos do thr10k e do rejuvenescimento não foram feitos antes da campanha.

| Etapa | Início (UTC) | Fim (UTC) | Encerramento | Iterações |
|---|---|---|---|---|
| q_default | 2026-11-19 16:37 | 2026-11-20 16:37 | `duration`, 24,0 h | 109.920 |
| q_control | 2026-11-20 16:37 | 2026-11-21 16:37 | `duration`, 24,0 h | 132.198 |
| q_default_thr10k | 2026-11-21 16:38 | 2026-11-22 16:38 | `duration`, 24,0 h | 120.775 |
| Rejuvenescimento (q_default) | 2026-11-22 ~16:38 | 2026-11-23 17:04 | 12 ciclos de 2 h | 105.525 no total |

Nenhum Traceback em `q24.log`, `q24_sup.log` e `qrejuv.log`.

## 4. Ocorrência no rejuvenescimento

Em cada um dos 11 reinícios entre ciclos, a primeira tentativa de subir o servidor falhou com
`ERRO: Qdrant não respondeu em 60 s` (espera de `xiao_gist/run_conditions.sh:116-120`). Depois de
60 s, o script tentou de novo com `RESUME=1`, e a segunda tentativa funcionou em todos os casos.

- Efeito: cada ciclo rodou as 2 h completas, mas os ciclos começam a cada ~2,04 h, e não a cada
  2,00 h. Há cerca de 2 min sem carga por reinício.
- Causa: não determinada. O log do servidor é sobrescrito a cada início, então não ficou registro
  da tentativa que falhou. Uma hipótese, não verificada, é que o processo anterior ainda ocupasse
  a porta ou o storage.

## 5. Observações registradas (sem análise)

- **Disco no q_default:** `storage_disk_mb` cresceu de ~5,3 GB para ~78 GB (máximo de 81 GB),
  com τ = 1. No q_default_thr10k, o máximo foi 2,2 GB; no q_control, 0,9 GB. Falta verificar se
  é ocupação real ou tamanho aparente de arquivos esparsos ou mapeados.
- **Inalcançáveis:** no q_default, `unreach_q0` chegou a 303 e `unreach_ever` a ~1.100 no fim.
  No q_default_thr10k e no q_control, ficou em 0. No rejuvenescimento, o máximo por ciclo variou
  de 2 a 492.
- **Recall:** recall@10 mínimo de 0,99 no q_default e 1,0 nas outras duas condições. Nos ciclos
  do rejuvenescimento, o mínimo variou de 0,980 a 0,998. No ensaio curto, recall e inalcançáveis
  ficaram em 1,0 e 0 (8 segmentos de ~870 pontos com ef = 800 tornam a busca quase exaustiva);
  manteve-se assim para não alterar o protocolo.
- **Ritmo:** o Qdrant fez ~0,74–0,78 s por iteração, contra ~4 s do Weaviate. Em 24 h foram
  38 milhões de inserções, contra 7,5 milhões do Weaviate. Compare por milhão de inserções.

Números completos: `comparacao_w24_pdfs_s42_x_q24_pdfs_s42/COMPARACAO.md` e
`qrejuv2h_pdfs_s42/RELATORIO_REJUV.md`.

## 6. O que está no git e o que ficou fora

No git, seguindo o padrão do w24:

- `q24_pdfs_s42/<condição>/`: `iterations.csv`, `ef_ladder.csv`, `done.json`, `run_metadata.json`, `self_search_full.csv`;
- `qrejuv2h_pdfs_s42/`: relatório, resumo, figura, e em `q_default/` os CSVs, `done_ciclo_*.json`, `phase_events.jsonl` e `run_metadata.json`;
- `comparacao_w24_pdfs_s42_x_q24_pdfs_s42/`: relatório, CSV e figuras.

Fora do git, só na máquina de execução:

- os `unreachable_sets/*.npz` (~9.400 arquivos, ~38 MB), que o w24 também não versionou;
- os `checkpoint.npz` (ignorados pelo `.gitignore`);
- os logs `*.log` (ignorados): `q24.log`, `q24_sup.log`, `qrejuv.log`, `q24_pdfs_s42/run_q24.log`, `qrejuv2h_pdfs_s42/run_rejuv.log` e `~/servicos/qdrant-xiao/qdrant_*.log`;
- os pacotes `q24_pdfs_s42.tar.gz` e `qrejuv2h_pdfs_s42.tar.gz`, que repetem o conteúdo acima;
- o ensaio `q_teste/` e a sua comparação.
