#!/usr/bin/env bash
# ============================================================================
#  run_rejuv_qdrant.sh - EXPERIMENTO EXTRA: rejuvenescimento periódico no
#  Qdrant, espelho do run_rejuv.sh do Weaviate.
#
#  Mesmo cenário do q_default (Qdrant padrão, 5 % dos chunks deletados e
#  reinseridos por iteração, mesma semente, sem esperar o otimizador), mas a
#  cada CYCLE_H horas o sistema é rejuvenescido:
#
#    MODE=rebuild   (padrão) o Qdrant é reiniciado E a coleção é apagada e
#                   recarregada com os mesmos 6.990 chunks (espera o índice
#                   ficar pronto antes de voltar ao churn)
#    MODE=restart   só reinicia o processo, com os mesmos dados em disco
#
#  Tudo vai para um único iterations.csv; a coluna `phase` diz o ciclo
#  (ciclo_01, ciclo_02, ...). Compare com a execução contínua de 24 h
#  (q24_pdfs_s<SEED>/q_default).
#
#  ATENÇÃO: no v6, a memória do Qdrant levou ~3 h para estabilizar depois de
#  cada início. Com ciclos de 2 h, cada ciclo pode terminar ainda nesse
#  aquecimento; olhe a execução contínua antes de interpretar o dente de serra.
#
#  USO (dentro do tmux)
#      ./xiao_gist/run_rejuv_qdrant.sh
#      ./xiao_gist/run_rejuv_qdrant.sh MODE=restart NAME=qrejuv2h_restart_s42
#      ./xiao_gist/run_rejuv_qdrant.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=qrejuv_teste   # ensaio
#
#  OPÇÕES
#      DURATION_H=24   CYCLE_H=2   MODE=rebuild   SEED=42   DATASET=pdfs
#      NAME=qrejuv<CYCLE_H>h_<DATASET>_s<SEED>    CONDITION=q_default
#      QDRANT_BIN=$HOME/servicos/qdrant-bin/qdrant
#      STORAGE_ROOT=$HOME/servicos/qdrant-xiao    MAX_RETRIES=5
#      CGROUP_SCOPE=auto   (ver xiao_gist/lib_server.sh)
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
CONDITION=q_default
QDRANT_BIN="$HOME/servicos/qdrant-bin/qdrant"
STORAGE_ROOT="$HOME/servicos/qdrant-xiao"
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
    QDRANT_BIN=*) QDRANT_BIN="${arg#*=}" ;;
    STORAGE_ROOT=*) STORAGE_ROOT="${arg#*=}" ;;
    MAX_RETRIES=*) MAX_RETRIES="${arg#*=}" ;;
    -h|--help) sed -n '2,37p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
[[ "$MODE" == "rebuild" || "$MODE" == "restart" ]] || { echo "MODE deve ser rebuild ou restart"; exit 1; }
[[ -z "$NAME" ]] && NAME="qrejuv${CYCLE_H}h_${DATASET}_s${SEED}"
cd "$(dirname "$0")/.."
export XG_SEED="$SEED" XG_DATASET="$DATASET"
export XG_SEQUENTIAL_QUERIES=1 XG_SELF_FULL_EVERY=0   # mesma forma de medir do Weaviate
OUT="${XG_OUTPUT_ROOT:-data/xiao_gist}/$NAME"
DIR="$OUT/$CONDITION"
mkdir -p "$DIR"
LOG="$OUT/run_rejuv.log"
HTTP_PORT="${QDRANT_PORT:-6333}"
N_CYCLES=$(python -c "import math; print(math.ceil($DURATION_H / $CYCLE_H - 1e-9))")

say() { echo "[qrejuv $(date '+%F %T')] $*" | tee -a "$LOG"; }
ready() { curl -sf "http://127.0.0.1:${HTTP_PORT}/" >/dev/null; }

# Para o Qdrant e ESPERA ele sair de fato (ele grava os segmentos ao encerrar).
stop_and_wait() {
  local pidfile="$STORAGE_ROOT/qdrant.pid" pid=""
  [[ -f "$pidfile" ]] && pid="$(cat "$pidfile")"
  [[ -n "$pid" ]] && kill "$pid" 2>/dev/null
  for _ in $(seq 1 180); do
    if ! ready && { [[ -z "$pid" ]] || ! kill -0 "$pid" 2>/dev/null; }; then return 0; fi
    sleep 1
  done
  say "ERRO: o Qdrant não encerrou em 180 s"; return 1
}

# --- verificações antes de começar ------------------------------------------
[[ -x "$QDRANT_BIN" ]] || { say "ERRO: binário do Qdrant não encontrado em $QDRANT_BIN"; exit 1; }
DSDIR="${XG_DATASET_DIR:-data/datasets/$DATASET}"
[[ -f "$DSDIR/${DATASET}_base.fvecs" ]] || { say "ERRO: dataset $DATASET ausente (rode python -m xiao_gist.prepare_pdf_dataset)"; exit 1; }
python -c "import numpy, qdrant_client, pandas, scipy, matplotlib" 2>/dev/null || { say "ERRO: dependências Python ausentes"; exit 1; }
if ready && [[ ! -f "$STORAGE_ROOT/qdrant.pid" ]]; then
  say "ERRO: já há um Qdrant na porta $HTTP_PORT que não é deste experimento; pare-o antes"; exit 1
fi
say "início: $CONDITION, ${DURATION_H} h em $N_CYCLES ciclos de ${CYCLE_H} h, rejuvenescimento=$MODE, semente=$SEED, dataset=$DATASET"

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
    ./xiao_gist/run_conditions.sh CONDITIONS="$CONDITION" NAME="$NAME" ITERATIONS=100000000 \
      RESUME="$resume" ENGINE=binary QDRANT_BIN="$QDRANT_BIN" STORAGE_ROOT="$STORAGE_ROOT" EXTRA_ARGS="$extra" \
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
CONT="${XG_OUTPUT_ROOT:-data/xiao_gist}/q24_${DATASET}_s${SEED}/$CONDITION/iterations.csv"
cont_arg=()
[[ -f "$CONT" ]] && cont_arg=(--continuous "$CONT")
python -m xiao_gist.rejuv_report --run-name "$NAME" --condition "$CONDITION" ${cont_arg[@]+"${cont_arg[@]}"} 2>&1 | tee -a "$LOG" || say "aviso: relatório falhou"
tar czf "$OUT.tar.gz" --exclude='checkpoint*' --exclude='unreachable_sets' --exclude='self_search_failures' \
  "$OUT" "$DSDIR/${DATASET}_info.json" 2>/dev/null
say "fim. Relatório: $OUT/RELATORIO_REJUV.md   Pacote para enviar: $OUT.tar.gz"
