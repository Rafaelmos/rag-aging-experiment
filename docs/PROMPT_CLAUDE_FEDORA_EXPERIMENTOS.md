# Prompt para o Claude CLI no Fedora: preparar os experimentos Weaviate, Qdrant e hnswlib

> **Como usar:** no notebook Fedora, abra um terminal na pasta do projeto
> (`~/pesquisas/laboratorios/rag-aging-experiment`) e rode `claude`. Copie
> tudo o que está entre as linhas `---` abaixo e cole como primeira mensagem.
>
> O Claude **prepara e valida** tudo (código, ambiente, binários, ensaios
> curtos) e no fim te entrega os comandos. **As rodadas longas você inicia
> manualmente**, uma de cada vez.

---

Você está no meu notebook Linux (Fedora), na pasta do projeto
`~/pesquisas/laboratorios/rag-aging-experiment`. É a mesma máquina onde rodei
o experimento w24 do Weaviate (`data/xiao_gist/w24_pdfs_s42`). Quero que você
**prepare e valide** a próxima bateria de experimentos, para que eu execute as
rodadas longas **manualmente**. Não inicie nenhuma rodada longa (de horas).

Antes de tudo, leia:

1. `docs/BRANCHES_WEAVIATE_QDRANT.md`: as três branches, os 10 experimentos,
   as regras de parâmetros e o protocolo.
2. `docs/ACHADOS_INDICES_MORTOS.md`: o que o w24 encontrou.
3. `docs/PROMPT_CLAUDE_CLI_24h.md`: como o w24 foi preparado. Os novos
   experimentos devem rodar **nas mesmas condições**.

## Os experimentos (para você ter o quadro todo)

| # | Motor | O que | Branch | Script |
|---|---|---|---|---|
| 1–2 | Weaviate | `w_default` × `w_control`, 24 h cada | `exp/weaviate-24h` | **já feito** (w24) |
| 3–4 | Qdrant | `q_default` × `q_control`, 24 h cada | `exp/qdrant-24h` | `run_q24.sh` |
| 5–6 | hnswlib | `h_default` × `h_control`, 24 h cada | `exp/hnswlib-24h` | `run_h24.sh` |
| 7 | Weaviate | rejuvenescimento a cada 2 h, 24 h | `exp/weaviate-24h` | `run_rejuv.sh` |
| 8 | Qdrant | rejuvenescimento a cada 2 h, 24 h | `exp/qdrant-24h` | `run_rejuv_qdrant.sh` |
| 9 | hnswlib | rejuvenescimento a cada 2 h, 24 h | `exp/hnswlib-24h` | `run_rejuv_hnswlib.sh` |
| 10 | Qdrant | suporte: limiar de indexação padrão, 24 h | `exp/qdrant-24h` | `run_q24.sh SCENARIOS=q_default_thr10k` |

## Condições que precisam ser iguais às do w24 (isolamento)

- **Um experimento por vez.** Nunca dois servidores (Weaviate, Qdrant) nem um
  servidor e o hnswlib ao mesmo tempo. Nada pesado rodando no notebook.
- **Mesma máquina, mesmo venv** (`.venv-xiao`), **mesmo dataset**
  (`data/datasets/pdfs`, 6.990 chunks, 60 consultas), **semente 42**,
  **24 h por cenário**.
- **Servidores como binário**, não container. Cada cenário começa com o
  servidor reiniciado e o storage limpo (os scripts fazem isso).
- **Sem suspensão**, na tomada, tampa aberta (como no w24).
- **Dentro do tmux**, com `tee` para um log, como no w24.
- **Não trocar de branch enquanto um experimento roda.** O bash lê o script
  aos poucos; trocar a branch no meio pode quebrar a execução. Os resultados
  (`data/xiao_gist/<execução>/`) não são versionados, então continuam na pasta
  ao trocar de branch entre um experimento e outro.

## Passo a passo (explique cada passo antes de executar e me diga o resultado)

### 1. Código

```bash
git status                      # se houver mudanças locais, me mostre e pergunte antes de seguir
git fetch origin
git checkout exp/qdrant-24h  && git pull
git checkout exp/hnswlib-24h && git pull
git checkout exp/weaviate-24h && git pull
```

Confirme que as três branches existem e que cada uma tem o seu script
(`run_q24.sh`, `run_h24.sh`, `run_rejuv.sh`).

### 2. Ambiente

Verifique e me diga o resultado de cada item:

- `source .venv-xiao/bin/activate` e
  `python -c "import numpy, pandas, scipy, matplotlib, psutil, qdrant_client, weaviate, hnswlib"`.
  Se faltar algo: `pip install -r requirements.txt` (se o `hnswlib` não
  compilar: `sudo dnf install -y python3-devel gcc-c++`, peça para eu rodar).
- Dataset: `ls -la data/datasets/pdfs/` com `pdfs_base.fvecs`,
  `pdfs_query.fvecs` e o cache da verdade exata `gt_n6990_q60_k100.ivecs`.
  **Não** gere o dataset de novo.
- Binário do Weaviate em `~/servicos/weaviate-bin/weaviate`: deve ser o mesmo
  do w24 (1.40.2, registrado em
  `data/xiao_gist/w24_pdfs_s42/w_default/run_metadata.json`, campo
  `server.version`). Não troque a versão.
- **Binário do Qdrant 1.19.1** em `~/servicos/qdrant-bin/qdrant`. Se não
  existir, me peça confirmação e baixe o arquivo oficial para Linux x86_64 da
  página de releases do Qdrant no GitHub (release `v1.19.1`, arquivo
  `qdrant-x86_64-unknown-linux-gnu.tar.gz`; confira o nome na página). Extraia
  em `~/servicos/qdrant-bin/` e mostre `./qdrant --version`.
- Nada rodando nas portas 8080 (Weaviate), 6333/6334 (Qdrant) e 2112:
  `ss -ltnp | grep -E ':(8080|6333|6334|2112)\b'`. O container antigo do v6
  (`qdrant-aging`) costuma ocupar a 6333: `podman stop qdrant-aging`.
- **Não** rodar `source env-aging.sh` neste terminal (variáveis do v6).
- Cgroup próprio para os servidores:
  `systemd-run --user --scope --quiet true && echo ok`. Se falhar, me diga; a
  correção costuma ser `loginctl enable-linger $USER`.
- Disco livre: `df -h ~` (preciso de pelo menos 20 GB; o hnswlib gera CSVs de
  centenas de MB).
- `tmux` instalado.

### 3. Ensaios curtos (obrigatórios)

Rode um de cada vez, na branch indicada, com o venv ativo. Cada um leva poucos
minutos. Depois de cada ensaio, confira o que está listado e me mostre um
resumo.

```bash
git checkout exp/qdrant-24h
./xiao_gist/run_q24.sh DURATION_H=0.1 NAME=q_teste
./xiao_gist/run_q24.sh DURATION_H=0.1 NAME=q_teste SCENARIOS=q_default_thr10k
./xiao_gist/run_rejuv_qdrant.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=qrejuv_teste

git checkout exp/hnswlib-24h
./xiao_gist/run_h24.sh DURATION_H=0.1 NAME=h_teste
./xiao_gist/run_rejuv_hnswlib.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=hrejuv_teste

git checkout exp/weaviate-24h
./xiao_gist/run_rejuv.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=rejuv_teste
```

O que conferir:

- **Todos:** `done.json` (ou `done_ciclo_XX.json`) em cada pasta de cenário e
  nenhum `Traceback` no log.
- **Qdrant:** o log diz `iniciado no próprio cgroup`; no `iterations.csv`, as
  colunas `qdrant_rss_mb`, `seg_vectors`, `seg_deleted_vectors`,
  `jemalloc_allocated_mb`, `qdrant_mmaps` e `container_mem_kernel_mb`
  preenchidas; `telemetry_error` e `metrics_error` vazias.
- **Suporte (`q_default_thr10k`):** `coll_indexed_vectors` perto de zero
  (sem grafo HNSW). Isso é o esperado.
- **hnswlib:** `client_rss_mb`, `hnsw_element_count`, `proc_mmaps` e, nas
  iterações múltiplas de 100, `struct_unreach_bfs` preenchidos;
  `n_available_pool` diminuindo só se aparecerem pontos inalcançáveis.
- **Weaviate:** o log diz `iniciado no próprio cgroup`; `server_rss_mb`,
  `w_vector_index_size` e `server_mmaps` preenchidos.
- **Rejuvenescimento:** `phase_events.jsonl` com uma linha por ciclo a partir
  do 2º, `rebuilt: true`, e `RELATORIO_REJUV.md` gerado. No Weaviate, a
  capacidade do índice (`w_vector_index_size`) volta para perto de 7.000 no
  início de cada ciclo.

Se algo falhar: me mostre o erro, explique a causa provável e proponha a
correção **antes** de mudar código. Correções vão em commit na branch onde o
problema apareceu, com mensagem clara.

Depois dos ensaios, apague as pastas de teste:

```bash
rm -rf data/xiao_gist/{q_teste,qrejuv_teste,h_teste,hrejuv_teste,rejuv_teste}*
```

### 4. Deixar a máquina pronta

- Peça para eu rodar
  `sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`
  (se ainda estiver ativo desde o w24, só confirme com
  `systemctl status sleep.target`).
- Deixe o venv ativo e nenhum servidor rodando ao final
  (`pkill -x weaviate; pkill -x qdrant`).

### 5. Me entregar os comandos das rodadas longas

**Não execute.** Escreva para mim, nesta ordem, o bloco de comandos de cada
experimento, no formato abaixo, e explique como acompanhar e como saber que
terminou:

```bash
# 1) Qdrant principal: q_default e q_control, 24 h cada (~48 h)
git checkout exp/qdrant-24h
tmux new -d -s q24 'source .venv-xiao/bin/activate && ./xiao_gist/run_q24.sh 2>&1 | tee -a data/xiao_gist/q24.log'

# 2) Qdrant suporte: limiar de indexação padrão (~24 h)
git checkout exp/qdrant-24h
tmux new -d -s q24sup 'source .venv-xiao/bin/activate && ./xiao_gist/run_q24.sh SCENARIOS=q_default_thr10k 2>&1 | tee -a data/xiao_gist/q24_sup.log'

# 3) hnswlib principal: h_default e h_control, 24 h cada (~48 h)
git checkout exp/hnswlib-24h
tmux new -d -s h24 'source .venv-xiao/bin/activate && ./xiao_gist/run_h24.sh 2>&1 | tee -a data/xiao_gist/h24.log'

# 4) Weaviate rejuvenescimento a cada 2 h (~24 h)
git checkout exp/weaviate-24h
tmux new -d -s wrejuv 'source .venv-xiao/bin/activate && ./xiao_gist/run_rejuv.sh 2>&1 | tee -a data/xiao_gist/wrejuv.log'

# 5) Qdrant rejuvenescimento a cada 2 h (~24 h)
git checkout exp/qdrant-24h
tmux new -d -s qrejuv 'source .venv-xiao/bin/activate && ./xiao_gist/run_rejuv_qdrant.sh 2>&1 | tee -a data/xiao_gist/qrejuv.log'

# 6) hnswlib rejuvenescimento a cada 2 h (~24 h)
git checkout exp/hnswlib-24h
tmux new -d -s hrejuv 'source .venv-xiao/bin/activate && ./xiao_gist/run_rejuv_hnswlib.sh 2>&1 | tee -a data/xiao_gist/hrejuv.log'
```

Para cada um, inclua:

- **Como acompanhar:** `tmux attach -t <sessão>` (sair com Ctrl+B, D) e
  `tail -f` do log da execução (`data/xiao_gist/<NAME>/run_*.log`).
- **Como saber que terminou:** a sessão do tmux some e aparece o `done.json`
  de cada cenário (ou `done_ciclo_12.json` no rejuvenescimento).
- **O que fazer se cair:** rodar o mesmo comando de novo; os scripts retomam
  do checkpoint e mantêm o relógio.
- **Só iniciar o próximo depois que o anterior terminar**, e conferir com
  `ss -ltnp` que nenhum servidor ficou de pé.

### 6. Depois de cada experimento (quando eu voltar e pedir)

- Ler o relatório gerado (`COMPARACAO.md` na pasta `comparacao_*` ou
  `RELATORIO_REJUV.md`) e as figuras, e me explicar em português, de forma
  neutra: memória e tamanho do índice com churn × controle, recall e pontos
  inalcançáveis, latência, e (no rejuvenescimento) quanto cada ciclo devolveu.
- Gerar a comparação completa quando os principais terminarem:
  ```bash
  python -m xiao_gist.compare_engines --weaviate data/xiao_gist/w24_pdfs_s42 \
      --qdrant data/xiao_gist/q24_pdfs_s42 --hnswlib data/xiao_gist/h24_pdfs_s42
  ```
- Os scripts geram um `.tar.gz` por execução em `data/xiao_gist/`; é o que eu
  vou mandar para análise.

## Regras

- Não alterar `data/pdfs/` nem `data/datasets/pdfs/`.
- Não apagar resultados anteriores (`data/xiao_gist/w24_pdfs_s42/` e
  outros); usar sempre outro `NAME`. Só apague as pastas de ensaio do passo 3.
- Não iniciar nem interromper rodadas longas sem eu pedir.
- Nas colunas `container_*`: só valem se o log disse `iniciado no próprio
  cgroup`. No w24 elas mediam a sessão inteira e não servem.
- Análise neutra: relatar também resultados nulos; "compatível com", não
  "causado por", quando não houver medida direta.
- Não fazer `git push` sem eu pedir.

---
