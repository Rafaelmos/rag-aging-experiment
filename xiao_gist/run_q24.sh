#!/usr/bin/env bash
# ============================================================================
#  run_q24.sh - experimento EQUIVALENTE ao principal do Weaviate (run_24h.sh),
#  agora no Qdrant: cada cenário roda por DURATION_H horas (padrão 24) com o
#  corpus de artigos e as MESMAS regras do w24.
#
#    q_default   Qdrant padrão COM churn (5 % dos chunks por iteração),
#                sem esperar o otimizador antes de medir (como o w_default)
#    q_control   Qdrant padrão SEM churn (mesmas medições; como o w_control)
#    q_default_thr10k   SUPORTE: igual ao q_default, mas com o limiar de
#                indexação padrão do Qdrant (10.000 KB); rode à parte com
#                SCENARIOS=q_default_thr10k
#
#  Igual ao w24: dataset (6.990 chunks, 60 consultas), semente, sorteio das
#  deleções, ids alternando entre i e i+N, M = 32, ef de construção = 600,
#  ef de busca = 800, distância euclidiana, consultas medidas uma a uma,
#  autoverificação de 2.000 pontos a cada 10 iterações, escada de ef a cada
#  100, servidor como binário. Única diferença intencional: a manutenção de
#  cada motor (otimizador do Qdrant × limpeza de tombstones do Weaviate).
#
#  USO (dentro do tmux)
#      ./xiao_gist/run_q24.sh
#      ./xiao_gist/run_q24.sh DURATION_H=0.2 NAME=q_teste            # ensaio curto
#      ./xiao_gist/run_q24.sh SCENARIOS="q_control" NAME=q24_pdfs_s42  # só um cenário
#      ./xiao_gist/run_q24.sh SCENARIOS=q_default_thr10k                # experimento de suporte
#
#  OPÇÕES
#      SCENARIOS="q_default q_control"   DURATION_H=24   SEED=42   PROFILE=xiao|padrao (XG_PROFILE)
#      NAME=q24_<DATASET>_s<SEED>        DATASET=pdfs
#      QDRANT_BIN=$HOME/servicos/qdrant-bin/qdrant
#      STORAGE_ROOT=$HOME/servicos/qdrant-xiao     MAX_RETRIES=5
#      WEAVIATE_RUN=data/xiao_gist/w24_<DATASET>_s<SEED>   (para a comparação no fim)
#      CGROUP_SCOPE=auto   (ver xiao_gist/lib_server.sh)
#
#  Saída: data/xiao_gist/<NAME>/<cenário>/ e, se a execução do Weaviate
#  existir, data/xiao_gist/comparacao_<w24>_x_<NAME>/COMPARACAO.md
# ============================================================================
set -u
SCENARIOS="q_default q_control"
DURATION_H=24
SEED=42
NAME=""
PROFILE="${XG_PROFILE:-xiao}"   # xiao = 1ª campanha; padrao = parâmetros de fábrica
DATASET=pdfs
QDRANT_BIN="$HOME/servicos/qdrant-bin/qdrant"
STORAGE_ROOT="$HOME/servicos/qdrant-xiao"
MAX_RETRIES=5
WEAVIATE_RUN=""
for arg in "$@"; do
  case "$arg" in
    SCENARIOS=*) SCENARIOS="${arg#*=}" ;;
    DURATION_H=*) DURATION_H="${arg#*=}" ;;
    SEED=*) SEED="${arg#*=}" ;;
    NAME=*) NAME="${arg#*=}" ;;
    PROFILE=*) PROFILE="${arg#*=}" ;;
    DATASET=*) DATASET="${arg#*=}" ;;
    QDRANT_BIN=*) QDRANT_BIN="${arg#*=}" ;;
    STORAGE_ROOT=*) STORAGE_ROOT="${arg#*=}" ;;
    MAX_RETRIES=*) MAX_RETRIES="${arg#*=}" ;;
    WEAVIATE_RUN=*) WEAVIATE_RUN="${arg#*=}" ;;
    -h|--help) sed -n '2,37p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
case "$PROFILE" in xiao) SUF="" ; ROOT="data/xiao_gist" ;; padrao) SUF="def" ; ROOT="results" ;; *) echo "PROFILE inválido: $PROFILE (use xiao ou padrao)"; exit 1 ;; esac
[[ -z "$NAME" ]] && NAME="q24${SUF}_${DATASET}_s${SEED}"
[[ -z "$WEAVIATE_RUN" ]] && WEAVIATE_RUN="$ROOT/w24${SUF}_${DATASET}_s${SEED}"
cd "$(dirname "$0")/.."
export XG_PROFILE="$PROFILE" XG_OUTPUT_ROOT="$ROOT"
export XG_SEED="$SEED"
# mesma forma de medir do run_weaviate.py
export XG_SEQUENTIAL_QUERIES=1   # recall, tempo e latências das mesmas 60 consultas, uma a uma
export XG_SELF_FULL_EVERY=0      # o Weaviate não faz a autoverificação completa periódica
OUT="$ROOT/$NAME"
mkdir -p "$OUT"
LOG="$OUT/run_q24.log"
HTTP_PORT="${QDRANT_PORT:-6333}"

say() { echo "[q24 $(date '+%F %T')] $*" | tee -a "$LOG"; }

# --- verificações antes de começar ------------------------------------------
[[ -x "$QDRANT_BIN" ]] || { say "ERRO: binário do Qdrant não encontrado em $QDRANT_BIN (ver docs/BRANCHES_WEAVIATE_QDRANT.md)"; exit 1; }
DSDIR="${XG_DATASET_DIR:-data/datasets/$DATASET}"
[[ -f "$DSDIR/${DATASET}_base.fvecs" ]] || { say "ERRO: dataset $DATASET ausente (rode python -m xiao_gist.prepare_pdf_dataset)"; exit 1; }
python -c "import numpy, qdrant_client, pandas, scipy, matplotlib" 2>/dev/null || { say "ERRO: dependências Python ausentes (ative .venv-xiao e pip install -r requirements.txt)"; exit 1; }
if curl -sf "http://127.0.0.1:${HTTP_PORT}/" >/dev/null; then
  say "ERRO: já há um Qdrant na porta ${HTTP_PORT} (o container qdrant-aging do v6?); pare-o antes"; exit 1
fi
if curl -sf "http://127.0.0.1:8080/v1/.well-known/ready" >/dev/null; then
  say "AVISO: há um Weaviate rodando; rodar os dois juntos distorce a comparação"
fi
FREE_GB=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc '0-9')
say "início: perfil=$PROFILE, cenários=[$SCENARIOS] duração=${DURATION_H}h cada, semente=$SEED, dataset=$DATASET, disco livre=${FREE_GB}GB, $("$QDRANT_BIN" --version 2>/dev/null | head -1)"

for sc in $SCENARIOS; do
  dir="$OUT/$sc"
  if [[ -f "$dir/done.json" ]]; then
    say "$sc já concluído ($(tr -d '\n ' < "$dir/done.json")); pulando"
    continue
  fi
  attempt=0
  while true; do
    resume=0
    [[ -f "$dir/checkpoint.npz" ]] && resume=1
    say "$sc: tentativa $((attempt + 1)) (RESUME=$resume)"
    XG_DATASET="$DATASET" ./xiao_gist/run_conditions.sh CONDITIONS="$sc" NAME="$NAME" \
      DURATION_H="$DURATION_H" RESUME="$resume" ENGINE=binary QDRANT_BIN="$QDRANT_BIN" STORAGE_ROOT="$STORAGE_ROOT" \
      2>&1 | tee -a "$LOG" | grep --line-buffered -vE "ResourceWarning|tracemalloc"
    if [[ -f "$dir/done.json" ]]; then
      say "$sc concluído: $(tr -d '\n ' < "$dir/done.json")"
      break
    fi
    attempt=$((attempt + 1))
    if (( attempt > MAX_RETRIES )); then
      say "ERRO: $sc não concluiu após $MAX_RETRIES retomadas; veja $LOG"
      break
    fi
    say "$sc parou antes do fim; retomando em 60 s"
    pkill -x qdrant 2>/dev/null
    sleep 60
  done
done

say "gerando comparação"
python -m xiao_gist.compare_engines --weaviate "$WEAVIATE_RUN" --qdrant "$OUT" 2>&1 | tee -a "$LOG" || say "aviso: comparação falhou"
tar czf "$OUT.tar.gz" --exclude='checkpoint*' --exclude='unreachable_sets' --exclude='self_search_failures' \
  "$OUT" "$DSDIR/${DATASET}_info.json" 2>/dev/null
say "fim. Pacote para enviar: $OUT.tar.gz"
