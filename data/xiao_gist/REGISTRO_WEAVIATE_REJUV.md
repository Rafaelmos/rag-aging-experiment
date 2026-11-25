# Registro e resumo: rejuvenescimento do Weaviate (w_default, rebuild a cada 2 h, pdfs, semente 42)

Rodada de 24 h do cenário w_default do w24, rejuvenescido a cada 2 h por reconstrução: o servidor
é reiniciado e a coleção é apagada e recarregada com os 6.990 pontos atuais. Ela é comparada com
a execução contínua `w24_pdfs_s42/w_default`, que é o mesmo cenário sem rejuvenescimento. Os
números completos por ciclo estão em `rejuv2h_pdfs_s42/RELATORIO_REJUV.md`.

## 1. Identificação

| Item | Valor |
|---|---|
| Branch / commit do código | `exp/weaviate-24h` / `7f51e57` (lógica idêntica à do w24: `config.py`, `metrics.py`, `weaviate_ops.py`, `datasets.py` e `telemetry.py` sem diferenças) |
| Servidor | Weaviate 1.40.2, binário, o mesmo do w24 |
| Comando | `./xiao_gist/run_rejuv.sh STORAGE_ROOT=$HOME/servicos/weaviate-rejuv` (padrão: 24 h, ciclos de 2 h, `MODE=rebuild`) |
| Período | 2026-11-24 13:01 → 2026-11-25 13:04 (horário local) |
| Isolamento | servidor no próprio cgroup (`systemd-run --user --scope`); consultas uma a uma |

Diferenças em relação ao w24:

- **cgroup próprio:** o w24 rodou o servidor sem cgroup próprio. Por isso, as colunas `container_*`
  medem só o servidor aqui e a sessão inteira no w24, e não são comparáveis entre os dois.
- **colunas extras:** o `system_stats.py` desta branch acrescenta `server_cpu_s`, `server_mmaps`,
  `server_minflt` e `server_majflt`.
- **storage separado:** o storage foi para `~/servicos/weaviate-rejuv`, para não apagar o storage
  final do w24 nem usar o `weaviate.pid` antigo dele.

## 2. Execução

| Item | Resultado |
|---|---|
| Ciclos | 12 de ~2,00 h (1.813 a 1.824 iterações cada; 21.820 no total, contra 21.405 no contínuo) |
| Rejuvenescimentos | 11 rebuilds de ~2,6 s; em cada um, o índice volta de ~640 mil para 7.000 posições |
| Falhas | nenhum Traceback, nenhum `ERRO`; todos os ciclos completaram na 1ª tentativa |
| Ensaio prévio | `rejuv_teste` (3 ciclos de 6 min), correto; o ciclo 1 reproduziu o w24 (`index_size` 42.910 na iteração 97 nos dois) |

**Primeira tentativa descartada.** Em 24/11, às 09:44, o ensaio e a rodada longa foram iniciados
juntos. Os dois scripts acharam a porta livre e cada um subiu um servidor, mas só um ficou de pé.
Os dois clientes passaram a usar esse mesmo servidor e a mesma coleção. A parada entre ciclos
falhou (`o Weaviate não encerrou em 180 s`), porque o `weaviate.pid` apontava para o processo que
tinha morrido. Os resultados foram separados em `rejuv2h_pdfs_s42_INVALIDO/` e
`rejuv_teste_INVALIDO/`, só na máquina de execução, e ficaram fora do git. Depois disso, o ensaio
e a rodada foram refeitos um de cada vez.

## 3. Resumo dos resultados

Contínuo: média da 1ª e da última hora. Rejuvenescimento: média das 150 primeiras e das 150
últimas iterações de cada ciclo (~10 min), com a faixa entre os 12 ciclos.

| Métrica | Contínuo: 1ª h → últ. h | Rejuv: início dos ciclos | Rejuv: fim dos ciclos | Recuperação por ciclo* |
|---|---|---|---|---|
| Memória residente (MB) | 346 → 1.003 | 299–308 | 406–428 | 95–97 % |
| Go heap em uso (MB) | 162 → 599 | 141–152 | 190–200 | 93–105 % |
| Tamanho do índice (posições) | 185 mil → 8,5 milhões | 37,6 mil | 670–682 mil | 100 % |
| Tombstones | 13.940 → 14.415 | 13.115–13.886 | 13.473–14.561 | — |
| Disco (MB) | 92 → 167 | 45–51 | 111–120 | 94–99 % |
| Tempo médio de consulta (ms) | 9,01 → 9,39 | 8,39–8,76 | 8,86–9,22 | — |
| Latência p99 (ms) | 11,35 → 12,05 | 10,43–11,01 | 11,17–11,70 | — |
| Tempo por iteração (s) | 3,94 → 4,08 | 3,76–3,87 | 3,91–4,02 | — |
| Deleção (ms por ponto) | 0,040 → 0,109 | 0,038–0,039 | 0,041–0,044 | — |
| recall@10 mínimo | 0,998 | 0,998–1,0 por ciclo | | — |
| Inalcançáveis (máx.) | 4 | 0–6 por ciclo | | — |

\* Do `RELATORIO_REJUV.md`, com janelas de 20 iterações:
(fim do ciclo anterior − início deste) ÷ (fim do ciclo anterior − início do 1º ciclo).

**Leitura:**

- **Crescimento em 24 h:** na execução contínua, a memória residente quase triplica (346 → 1.003 MB)
  e o índice cresce sem parar (185 mil → 8,5 milhões de posições).
- **Com rejuvenescimento:** cada ciclo repete o mesmo crescimento de 2 h (memória ~300 → ~420 MB;
  índice ~38 mil → ~680 mil). O rebuild devolve 95–100 % do que acumulou.
- **Nenhuma deriva entre ciclos:** o início do ciclo 12 está no mesmo nível do início do ciclo 1
  (memória 252 contra 240 MB; índice 11,8 mil contra 11,5 mil; na janela de 20 iterações do relatório). Isso indica
  que o acúmulo vem do estado do índice, e não do processo em si, e que ele é revertido pela
  reconstrução.
- **Busca:** recall e inalcançáveis não mudam em nenhuma das duas execuções. O tempo de consulta e
  a latência crescem pouco no contínuo (+4–6 %), e o rejuvenescimento os mantém um pouco abaixo.
- **Ressalva:** uma semente e uma execução de cada tipo. É indício, não prova.

## 4. O que está no git e o que ficou fora

No git:
- este registro;
- `rejuv2h_pdfs_s42/`: `RELATORIO_REJUV.md`, `resumo_rejuv.csv`, `fig_rejuv.png`;
- `rejuv2h_pdfs_s42/w_default/`: `iterations.csv`, `ef_ladder.csv`, `done_ciclo_*.json`,
  `phase_events.jsonl`, `run_metadata.json`, `run_metadata_resume.json`.

Fora do git, só na máquina de execução:
- os `unreachable_sets/` (o w24 também não versionou);
- os `checkpoint.npz` e os logs (ignorados pelo `.gitignore`);
- o pacote `rejuv2h_pdfs_s42.tar.gz`;
- o ensaio `rejuv_teste/`;
- as pastas `*_INVALIDO`.
