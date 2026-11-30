#!/usr/bin/env bash
# ============================================================================
#  run_rejuv_hnswlib.sh - EXPERIMENTO EXTRA: rejuvenescimento periódico no
#  hnswlib, espelho do run_rejuv.sh (Weaviate) e do run_rejuv_qdrant.sh.
#
#  Mesmo cenário do h_default (5 % dos chunks deletados e reinseridos por
#  iteração, mesma semente), mas a cada CYCLE_H horas:
#
#    MODE=rebuild   (padrão) o índice é descartado e construído de novo com os
#                   mesmos pontos (grafo novo, sem as marcas de deleção)
#    MODE=restart   processo novo que carrega o índice salvo, sem reconstruir
#                   (o equivalente a reiniciar o servidor)
#
#  Tudo vai para um único iterations.csv; a coluna `phase` diz o ciclo.
#  Compare com a execução contínua (h24_pdfs_s<SEED>/h_default).
#
#  USO (dentro do tmux)
#      ./xiao_gist/run_rejuv_hnswlib.sh
#      ./xiao_gist/run_rejuv_hnswlib.sh DURATION_H=0.3 CYCLE_H=0.1 NAME=hrejuv_teste   # ensaio
#
#  OPÇÕES
#      DURATION_H=24   CYCLE_H=2   MODE=rebuild   SEED=42   DATASET=pdfs
#      NAME=hrejuv<CYCLE_H>h_<DATASET>_s<SEED>    CONDITION=h_default   MAX_RETRIES=5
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
CONDITION=h_default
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
    MAX_RETRIES=*) MAX_RETRIES="${arg#*=}" ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
[[ "$MODE" == "rebuild" || "$MODE" == "restart" ]] || { echo "MODE deve ser rebuild ou restart"; exit 1; }
[[ -z "$NAME" ]] && NAME="hrejuv${CYCLE_H}h_${DATASET}_s${SEED}"
cd "$(dirname "$0")/.."
export XG_SEED="$SEED" XG_DATASET="$DATASET"
export XG_SEQUENTIAL_QUERIES=1 XG_HNSWLIB_CHECKPOINT_EVERY=0
export XG_HNSWLIB_CHECKPOINT_S="${XG_HNSWLIB_CHECKPOINT_S:-300}"
OUT="${XG_OUTPUT_ROOT:-data/xiao_gist}/$NAME"
DIR="$OUT/$CONDITION"
mkdir -p "$DIR"
LOG="$OUT/run_rejuv.log"
N_CYCLES=$(python -c "import math; print(math.ceil($DURATION_H / $CYCLE_H - 1e-9))")

say() { echo "[hrejuv $(date '+%F %T')] $*" | tee -a "$LOG"; }

DSDIR="${XG_DATASET_DIR:-data/datasets/$DATASET}"
[[ -f "$DSDIR/${DATASET}_base.fvecs" ]] || { say "ERRO: dataset $DATASET ausente"; exit 1; }
python -c "import numpy, hnswlib, pandas, scipy, matplotlib" 2>/dev/null || { say "ERRO: dependências Python ausentes"; exit 1; }
say "início: $CONDITION, ${DURATION_H} h em $N_CYCLES ciclos de ${CYCLE_H} h, rejuvenescimento=$MODE, semente=$SEED, dataset=$DATASET"

run_cycle() {
  local k="$1" label attempt=0
  label=$(printf "ciclo_%02d" "$k")
  if [[ -f "$DIR/done_${label}.json" ]]; then
    say "$label já concluído; pulando"; return 0
  fi
  while true; do
    local extra=(--segment-hours "$CYCLE_H" --phase-label "$label")
    if [[ -f "$DIR/checkpoint.npz" ]]; then
      extra+=(--resume)
      (( k > 1 )) && [[ "$MODE" == "rebuild" ]] && extra+=(--rebuild)
    elif [[ "$k" != "1" ]]; then
      say "ERRO: $label sem checkpoint do ciclo anterior"; return 1
    fi
    rm -f "$DIR/done.json"
    say "$label: tentativa $((attempt + 1)) (${CYCLE_H} h, $([[ $k == 1 ]] && echo início || echo "após $MODE"))"
    python -m xiao_gist.run_hnswlib --condition "$CONDITION" --run-name "$NAME" --iterations 1000000000 \
      "${extra[@]}" 2>&1 | tee -a "$LOG" | grep --line-buffered -v "^\[hnswlib\] it "
    if [[ -f "$DIR/done.json" ]]; then
      mv "$DIR/done.json" "$DIR/done_${label}.json"
      say "$label concluído: $(tr -d '\n ' < "$DIR/done_${label}.json")"
      return 0
    fi
    attempt=$((attempt + 1))
    if (( attempt > MAX_RETRIES )); then
      say "ERRO: $label não concluiu após $MAX_RETRIES retomadas; veja $LOG"; return 1
    fi
    say "$label parou antes do fim; retomando em 30 s"
    sleep 30
  done
}

for k in $(seq 1 "$N_CYCLES"); do
  run_cycle "$k" || exit 1
done

say "gerando relatório"
CONT="${XG_OUTPUT_ROOT:-data/xiao_gist}/h24_${DATASET}_s${SEED}/$CONDITION/iterations.csv"
cont_arg=()
[[ -f "$CONT" ]] && cont_arg=(--continuous "$CONT")
python -m xiao_gist.rejuv_report --run-name "$NAME" --condition "$CONDITION" ${cont_arg[@]+"${cont_arg[@]}"} 2>&1 | tee -a "$LOG" || say "aviso: relatório falhou"
tar czf "$OUT.tar.gz" --exclude='checkpoint*' --exclude='unreachable_sets' "$OUT" "$DSDIR/${DATASET}_info.json" 2>/dev/null
say "fim. Relatório: $OUT/RELATORIO_REJUV.md   Pacote para enviar: $OUT.tar.gz"
