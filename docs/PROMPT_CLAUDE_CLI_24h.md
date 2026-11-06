# Prompt para o Claude CLI: experimento de 24 h por cenário no Weaviate

> **Como usar:** no notebook, abra um terminal na pasta do projeto e rode
> `claude`. Depois copie tudo o que está entre as linhas `---` abaixo e
> cole como primeira mensagem.

---

Você está no meu notebook Linux (Fedora), na pasta do projeto
`~/pesquisas/laboratorios/rag-aging-experiment`. Quero que você prepare,
execute e acompanhe um experimento de software aging no Weaviate. Leia antes
`docs/ESTADO_ATUAL.md`: ele descreve o projeto, o protocolo, as métricas e as
armadilhas já encontradas.

## O que quero

Rodar o **experimento principal por tempo**: **24 horas para cada cenário**,
um cenário por vez, no **Weaviate em modo padrão**, usando **o meu corpus de
artigos** (dataset `pdfs`: 245 PDFs, 6.990 chunks, já gerado em
`data/datasets/pdfs/`). Nada de GIST e nada de Qdrant agora.

Cenários:
1. **`w_default`**: Weaviate padrão **com churn** (protocolo de Xiao et al.:
   a cada iteração, 5 % dos chunks são deletados e reinseridos).
2. **`w_control`**: Weaviate padrão **sem churn**, com as mesmas medições.
   É o controle.

Os dois devem rodar pela **mesma duração (24 h)**, para que o tempo de
execução não seja um confundidor.

## Passo a passo (explique cada passo antes de executar)

1. **Atualizar o código:** `git checkout claude/xiao-gist-iterations && git pull`.
2. **Verificar o ambiente**, e me dizer o resultado de cada item:
   - venv `.venv-xiao` ativo e `python -c "import numpy, weaviate, pandas, scipy, matplotlib"` funcionando
     (se faltar algo: `pip install -r requirements.txt`; se o `hnswlib` falhar
     para compilar, `sudo dnf install -y python3-devel gcc-c++`);
   - binário do Weaviate em `~/servicos/weaviate-bin/weaviate` (se não existir,
     baixar `weaviate-v1.40.2-linux-amd64.tar.gz` das releases do GitHub; **não**
     usar a imagem de container, que falha por limite do Docker Hub);
   - dataset em `data/datasets/pdfs/pdfs_base.fvecs`;
   - nenhum Weaviate rodando na porta 8080 (`pkill -x weaviate` se houver);
   - container antigo `qdrant-aging` parado (`podman stop qdrant-aging`);
   - **não** rodar `source env-aging.sh` nesse terminal;
   - espaço em disco livre suficiente (pelo menos 10 GB).
3. **Ensaio curto antes do longo:** rodar
   `./xiao_gist/run_24h.sh DURATION_H=0.1 NAME=ensaio_24h` (~6 min por
   cenário) e me mostrar o relatório gerado
   (`data/xiao_gist/ensaio_24h/RELATORIO_24h.md`). Só seguir se os dois
   cenários concluírem (`done.json` presente em cada pasta).
4. **Evitar suspensão durante 48 h:** pedir que eu rode
   `sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`
   e deixe o notebook na tomada com a tampa aberta.
5. **Rodar o experimento de verdade dentro de um tmux**, para não depender
   desta sessão:
   ```bash
   tmux new -d -s w24 'source .venv-xiao/bin/activate && ./xiao_gist/run_24h.sh 2>&1 | tee -a data/xiao_gist/w24.log'
   ```
   O `run_24h.sh` roda `w_default` e depois `w_control`, 24 h cada, com
   semente 42. Se o processo cair, ele retoma sozinho do checkpoint, até 5
   vezes. Ao terminar, gera a análise, o relatório e o pacote
   `data/xiao_gist/w24_pdfs_s42.tar.gz`.
6. **Me ensinar a acompanhar:** `tmux attach -t w24` (sair com Ctrl+B, D),
   `tail -f data/xiao_gist/w24_pdfs_s42/run_24h.log` e como ver a última
   iteração gravada em `data/xiao_gist/w24_pdfs_s42/<cenário>/iterations.csv`.
7. **Verificar nos primeiros minutos** que está tudo certo: aparecem as linhas
   `[weaviate] it N  t=...h  recall@100=...  unreach_q0=...  tombstones=...  index_size=...`,
   e no `w_default` os tombstones sobem e caem a cada ~300 s.
8. **Ao final (~48 h)**, ou quando eu voltar e pedir: ler
   `data/xiao_gist/w24_pdfs_s42/RELATORIO_24h.md` e a figura `fig_24h.png`,
   e me explicar em português, de forma neutra:
   - se o recall@10 e os pontos inalcançáveis mudaram (envelhecimento funcional);
   - se memória residente, heap do Go, disco e capacidade do índice cresceram
     **com churn e não no controle** (envelhecimento de recursos);
   - se o crescimento **continua na 2ª metade** ou estabiliza (saturação);
   - se a latência (p95/p99) tem tendência ou só oscila com os tombstones.

## Regras

- Não alterar `data/pdfs/` nem `data/datasets/pdfs/`.
- Não apagar resultados anteriores (`data/xiao_gist/w_pdfs_s42/` e outros).
  Usar sempre outro `NAME`.
- Não interromper o experimento em andamento sem me perguntar.
- Nas colunas `container_*`, lembrar que no modo binário elas medem a sessão
  inteira, não só o Weaviate. Usar `proc_resident_mb`, `go_heap_*` e
  `w_vector_index_size`.
- Análise neutra: relatar também resultados nulos. Não afirmar causa interna
  do Weaviate sem medida direta ("compatível com", não "causado por").
- Se algo falhar, me mostrar o erro, explicar a causa provável e propor a
  correção antes de mudar código. Correções de código vão em commit no branch
  `claude/xiao-gist-iterations`.

## Depois (não fazer agora, só deixar anotado)

- Réplicas: `./xiao_gist/run_24h.sh SEED=43` e `SEED=44`.
- Teste de rejuvenescimento: reiniciar o Weaviate no meio da execução e ver se
  a memória e a capacidade do índice voltam ao início.

---
