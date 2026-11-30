#!/usr/bin/env bash
# ============================================================================
#  run_rejuv.sh - EXPERIMENTO EXTRA: rejuvenescimento periódico no Weaviate.
#
#  Mesmo cenário do experimento principal (w_default: Weaviate padrão, 5 % dos
#  chunks deletados e reinseridos por iteração, mesma semente), mas a cada
#  CYCLE_H horas o sistema é rejuvenescido:
#
#    MODE=rebuild   (padrão) o Weaviate é reiniciado E a coleção é apagada e
#                   recarregada com os mesmos 6.990 chunks (ids internos
#                   recomeçam do zero)
#    MODE=restart   só reinicia o processo, com os mesmos dados em disco
#
#  Tudo vai para um único iterations.csv; a coluna `phase` diz o ciclo
#  (ciclo_01, ciclo_02, ...). Compare com a execução contínua de 24 h
#  (w24_pdfs_s<SEED>/w_default), que é o mesmo cenário sem rejuvenescimento.
#
#  USO (dentro do tmux)
#      ./xiao_gist/run_rejuv.sh                               # 24 h, a cada 2 h, rebuild
#      ./xiao_gist/run_rejuv.sh MODE=restart NAME=rejuv2h_restart_s42
#      ./xiao_gist/run_rejuv.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=rejuv_teste   # ensaio
#
#  OPÇÕES
#      DURATION_H=24   CYCLE_H=2   MODE=rebuild   SEED=42   DATASET=pdfs
#      NAME=rejuv<CYCLE_H>h_<DATASET>_s<SEED>     CONDITION=w_default
#      WEAVIATE_BIN=$HOME/servicos/weaviate-bin/weaviate
#      STORAGE_ROOT=$HOME/servicos/weaviate-xiao  MAX_RETRIES=5
#      CGROUP_SCOPE=auto   (ver xiao_gist/lib_server.sh)
#
#  Se o script for interrompido, rode de novo com os mesmos argumentos: os
#  ciclos concluídos são pulados e o ciclo em andamento é retomado.
#
#  Saída: data/xiao_gist/<NAME>/<CONDITION>/  +  RELATORIO_REJUV.md e fig_rejuv.png
# ============================================================================
set -u
DURATION_H=24
CYCLE_H=2
MODE=rebuild
SEED=42
NAME=""
DATASET=pdfs
CONDITION=w_default
WEAVIATE_BIN="$HOME/servicos/weaviate-bin/weaviate"
STORAGE_ROOT="$HOME/servicos/weaviate-xiao"
MAX_RETRIES=5
for arg in "$@"; do
  case "$arg" in
    DURATION_H=*) DURATION_H="${arg#*=}" ;;
    CYCLE_H=*) CYCLE_H="${arg#*=}" ;;
    MODE=*) MODE="${arg#*=}" ;;
    SEED=*) SEED="${arg#*=}" ;;
    NAME=*) NAME="${arg#*=}" ;;
    DATASET=*) DATASET="${arg#*=}" ;;
    CONDITION=*) CONDITION="${arg#*=}" ;;
    WEAVIATE_BIN=*) WEAVIATE_BIN="${arg#*=}" ;;
    STORAGE_ROOT=*) STORAGE_ROOT="${arg#*=}" ;;
    MAX_RETRIES=*) MAX_RETRIES="${arg#*=}" ;;
    -h|--help) sed -n '2,35p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
[[ "$MODE" == "rebuild" || "$MODE" == "restart" ]] || { echo "MODE deve ser rebuild ou restart"; exit 1; }
[[ -z "$NAME" ]] && NAME="rejuv${CYCLE_H}h_${DATASET}_s${SEED}"
cd "$(dirname "$0")/.."
export XG_SEED="$SEED"
OUT="${XG_OUTPUT_ROOT:-data/xiao_gist}/$NAME"
DIR="$OUT/$CONDITION"
mkdir -p "$DIR"
LOG="$OUT/run_rejuv.log"
HTTP_PORT="${WEAVIATE_PORT:-8080}"
N_CYCLES=$(python -c "import math; print(math.ceil($DURATION_H / $CYCLE_H - 1e-9))")

say() { echo "[rejuv $(date '+%F %T')] $*" | tee -a "$LOG"; }
ready() { curl -sf "http://127.0.0.1:${HTTP_PORT}/v1/.well-known/ready" >/dev/null; }

# Para o Weaviate e ESPERA ele sair de fato: com o índice grande, o
# encerramento pode levar mais que os 3 s que run_weaviate_conditions.sh espera.
stop_and_wait() {
  local pidfile="$STORAGE_ROOT/weaviate.pid" pid=""
  [[ -f "$pidfile" ]] && pid="$(cat "$pidfile")"
  [[ -n "$pid" ]] && kill "$pid" 2>/dev/null
  for _ in $(seq 1 180); do
    if ! ready && { [[ -z "$pid" ]] || ! kill -0 "$pid" 2>/dev/null; }; then return 0; fi
    sleep 1
  done
  say "ERRO: o Weaviate não encerrou em 180 s"; return 1
}

# --- verificações antes de começar ------------------------------------------
[[ -x "$WEAVIATE_BIN" ]] || { say "ERRO: binário do Weaviate não encontrado em $WEAVIATE_BIN"; exit 1; }
DSDIR="${XG_DATASET_DIR:-data/datasets/$DATASET}"
[[ -f "$DSDIR/${DATASET}_base.fvecs" ]] || { say "ERRO: dataset $DATASET ausente (rode python -m xiao_gist.prepare_pdf_dataset)"; exit 1; }
python -c "import numpy, weaviate, pandas, scipy, matplotlib" 2>/dev/null || { say "ERRO: dependências Python ausentes (ative .venv-xiao e pip install -r requirements.txt)"; exit 1; }
if ready && [[ ! -f "$STORAGE_ROOT/weaviate.pid" ]]; then
  say "ERRO: já há um Weaviate na porta $HTTP_PORT que não é deste experimento; pare-o (pkill -x weaviate) antes"; exit 1
fi
say "início: $CONDITION, ${DURATION_H} h em $N_CYCLES ciclos de ${CYCLE_H} h, rejuvenescimento=$MODE, semente=$SEED, dataset=$DATASET"

# run_cycle <k>
run_cycle() {
  local k="$1" label extra attempt=0
  label=$(printf "ciclo_%02d" "$k")
  extra="--segment-hours $CYCLE_H --phase-label $label"
  (( k > 1 )) && [[ "$MODE" == "rebuild" ]] && extra="$extra --rebuild"
  if [[ -f "$DIR/done_${label}.json" ]]; then
    say "$label já concluído; pulando"; return 0
  fi
  while true; do
    local resume=0
    [[ -f "$DIR/checkpoint.npz" ]] && resume=1
    if [[ "$resume" == "0" && "$k" != "1" ]]; then
      say "ERRO: $label sem checkpoint do ciclo anterior"; return 1
    fi
    stop_and_wait || return 1
    rm -f "$DIR/done.json"
    say "$label: tentativa $((attempt + 1)) (RESUME=$resume, ${CYCLE_H} h, $([[ $k == 1 ]] && echo início || echo "após $MODE"))"
    ./xiao_gist/run_weaviate_conditions.sh DATASET="$DATASET" CONDITIONS="$CONDITION" NAME="$NAME" \
      ITERATIONS=100000000 RESUME="$resume" ENGINE=binary WEAVIATE_BIN="$WEAVIATE_BIN" \
      STORAGE_ROOT="$STORAGE_ROOT" EXTRA_ARGS="$extra" \
      2>&1 | tee -a "$LOG" | grep --line-buffered -vE "ResourceWarning|tracemalloc"
    if [[ -f "$DIR/done.json" ]]; then
      mv "$DIR/done.json" "$DIR/done_${label}.json"
      say "$label concluído: $(tr -d '\n ' < "$DIR/done_${label}.json")"
      return 0
    fi
    attempt=$((attempt + 1))
    if (( attempt > MAX_RETRIES )); then
      say "ERRO: $label não concluiu após $MAX_RETRIES retomadas; veja $LOG"; return 1
    fi
    say "$label parou antes do fim; retomando em 60 s"
    sleep 60
  done
}

for k in $(seq 1 "$N_CYCLES"); do
  run_cycle "$k" || exit 1
done
stop_and_wait

say "gerando relatório"
CONT="${XG_OUTPUT_ROOT:-data/xiao_gist}/w24_${DATASET}_s${SEED}/$CONDITION/iterations.csv"
cont_arg=()
[[ -f "$CONT" ]] && cont_arg=(--continuous "$CONT")
python -m xiao_gist.rejuv_report --run-name "$NAME" --condition "$CONDITION" ${cont_arg[@]+"${cont_arg[@]}"} 2>&1 | tee -a "$LOG" || say "aviso: relatório falhou"
tar czf "$OUT.tar.gz" --exclude='checkpoint*' --exclude='unreachable_sets' "$OUT" "$DSDIR/${DATASET}_info.json" 2>/dev/null
say "fim. Relatório: $OUT/RELATORIO_REJUV.md   Pacote para enviar: $OUT.tar.gz"
