#!/usr/bin/env bash
# ============================================================================
#  run_24h.sh - experimento principal por tempo: cada cenário roda por
#  DURATION_H horas (padrão 24) no Weaviate padrão, com o corpus de artigos.
#
#    w_default   Weaviate padrão COM churn (5 % dos chunks por iteração)
#    w_control   Weaviate padrão SEM churn (mesmas medições)
#
#  Os dois rodam pela MESMA duração, o que elimina a diferença de tempo de
#  execução entre churn e controle. Se o processo cair, o script retoma do
#  checkpoint (RESUME=1) até MAX_RETRIES vezes; o tempo conta a partir do
#  início original. No fim gera o relatório comparativo.
#
#  USO (dentro do tmux)
#      ./xiao_gist/run_24h.sh
#      ./xiao_gist/run_24h.sh DURATION_H=2 NAME=teste_2h          # ensaio curto
#      ./xiao_gist/run_24h.sh SCENARIOS="w_control" NAME=w24_s42    # só um cenário
#
#  OPÇÕES
#      SCENARIOS="w_default w_control"   DURATION_H=24   SEED=42   PROFILE=xiao|padrao (XG_PROFILE)
#      NAME=w24_pdfs_s<SEED>             DATASET=pdfs
#      WEAVIATE_BIN=$HOME/servicos/weaviate-bin/weaviate
#      MAX_RETRIES=5
#
#  Saída: data/xiao_gist/<NAME>/<cenário>/  +  data/xiao_gist/<NAME>/RELATORIO_24h.md
# ============================================================================
set -u
SCENARIOS="w_default w_control"
DURATION_H=24
SEED=42
NAME=""
PROFILE="${XG_PROFILE:-xiao}"   # xiao = 1ª campanha; padrao = parâmetros de fábrica
DATASET=pdfs
WEAVIATE_BIN="$HOME/servicos/weaviate-bin/weaviate"
MAX_RETRIES=5
for arg in "$@"; do
  case "$arg" in
    SCENARIOS=*) SCENARIOS="${arg#*=}" ;;
    DURATION_H=*) DURATION_H="${arg#*=}" ;;
    SEED=*) SEED="${arg#*=}" ;;
    NAME=*) NAME="${arg#*=}" ;;
    PROFILE=*) PROFILE="${arg#*=}" ;;
    DATASET=*) DATASET="${arg#*=}" ;;
    WEAVIATE_BIN=*) WEAVIATE_BIN="${arg#*=}" ;;
    MAX_RETRIES=*) MAX_RETRIES="${arg#*=}" ;;
    -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
case "$PROFILE" in xiao) SUF="" ; ROOT="data/xiao_gist" ;; padrao) SUF="def" ; ROOT="results" ;; *) echo "PROFILE inválido: $PROFILE (use xiao ou padrao)"; exit 1 ;; esac
[[ -z "$NAME" ]] && NAME="w24${SUF}_${DATASET}_s${SEED}"
cd "$(dirname "$0")/.."
export XG_PROFILE="$PROFILE" XG_OUTPUT_ROOT="$ROOT"
export XG_SEED="$SEED"
OUT="$ROOT/$NAME"
mkdir -p "$OUT"
LOG="$OUT/run_24h.log"

say() { echo "[24h $(date '+%F %T')] $*" | tee -a "$LOG"; }

# --- verificações antes de começar ------------------------------------------
[[ -x "$WEAVIATE_BIN" ]] || { say "ERRO: binário do Weaviate não encontrado em $WEAVIATE_BIN"; exit 1; }
DSDIR="${XG_DATASET_DIR:-data/datasets/$DATASET}"
[[ -f "$DSDIR/${DATASET}_base.fvecs" ]] || { say "ERRO: dataset $DATASET ausente (rode python -m xiao_gist.prepare_pdf_dataset)"; exit 1; }
python -c "import numpy, weaviate, pandas, scipy, matplotlib" 2>/dev/null || { say "ERRO: dependências Python ausentes (ative .venv-xiao e pip install -r requirements.txt)"; exit 1; }
if curl -sf "http://127.0.0.1:8080/v1/.well-known/ready" >/dev/null; then
  say "ERRO: já há um Weaviate na porta 8080; pare-o (pkill -x weaviate) antes"; exit 1
fi
FREE_GB=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc '0-9')
say "início: perfil=$PROFILE, cenários=[$SCENARIOS] duração=${DURATION_H}h cada, semente=$SEED, dataset=$DATASET, disco livre=${FREE_GB}GB"

for sc in $SCENARIOS; do
  dir="$OUT/$sc"
  if [[ -f "$dir/done.json" ]]; then
    say "$sc já concluído ($(cat "$dir/done.json" | tr -d '\n ')); pulando"
    continue
  fi
  attempt=0
  while true; do
    resume=0
    [[ -f "$dir/checkpoint.npz" ]] && resume=1
    say "$sc: tentativa $((attempt + 1)) (RESUME=$resume)"
    ./xiao_gist/run_weaviate_conditions.sh DATASET="$DATASET" CONDITIONS="$sc" NAME="$NAME" \
      DURATION_H="$DURATION_H" RESUME="$resume" ENGINE=binary WEAVIATE_BIN="$WEAVIATE_BIN" \
      2>&1 | tee -a "$LOG" | grep --line-buffered -vE "ResourceWarning|tracemalloc"
    if [[ -f "$dir/done.json" ]]; then
      say "$sc concluído: $(cat "$dir/done.json" | tr -d '\n ')"
      break
    fi
    attempt=$((attempt + 1))
    if (( attempt > MAX_RETRIES )); then
      say "ERRO: $sc não concluiu após $MAX_RETRIES retomadas; veja $LOG"
      break
    fi
    say "$sc parou antes do fim; retomando em 60 s"
    pkill -x weaviate 2>/dev/null
    sleep 60
  done
done

say "gerando análise e relatório"
python -m xiao_gist.analyze --run-name "$NAME" >> "$LOG" 2>&1 || say "aviso: analyze falhou"
python -m xiao_gist.weaviate_report --run-name "$NAME" 2>&1 | tee -a "$LOG" || say "aviso: relatório falhou"
tar czf "$OUT.tar.gz" --exclude='checkpoint*' --exclude='unreachable_sets' "$OUT" "$DSDIR/${DATASET}_info.json" 2>/dev/null
say "fim. Relatório: $OUT/RELATORIO_24h.md   Pacote para enviar: $OUT.tar.gz"
