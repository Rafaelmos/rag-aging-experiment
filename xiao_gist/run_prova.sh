#!/usr/bin/env bash
# ============================================================================
#  run_prova.sh - bancada de teste da hipótese:
#    "o que impede o fenômeno de Xiao et al. no Qdrant é a manutenção do índice"
#
#  Roda, no MESMO dataset, MESMA máquina e MESMA regra de carga:
#    hnswlib     controle positivo (mecanismo do Xiao: substituição no lugar)
#    frozen      Qdrant sem nenhuma manutenção (otimizações desligadas)
#    no_healing  Qdrant reconstruindo segmentos do zero
#    default     Qdrant como vem (reconstrução com healing + vacuum)
#    no_vacuum   Qdrant sem vacuum
#  com várias sementes (réplicas), para ter variância ENTRE execuções.
#
#  USO
#      ./xiao_gist/run_prova.sh                      # 100 mil pontos do GIST, 300 iterações, 3 sementes
#      ./xiao_gist/run_prova.sh N_BASE=20000 ITERATIONS=30 SEEDS="42"   # ensaio rápido
#      ./xiao_gist/run_prova.sh ENGINE=binary QDRANT_BIN=/opt/qdrant/qdrant
#
#  OPÇÕES
#      N_BASE=100000         pontos do GIST usados (primeiros N)
#      ITERATIONS=300        iterações dos braços hnswlib/no_healing/default/no_vacuum
#      FROZEN_ITERATIONS=50  iterações do braço frozen (ver README: o grafo se esvazia)
#      SEEDS="42 43 44"      uma execução completa por semente
#      ARMS="hnswlib frozen no_healing default no_vacuum"
#      ENGINE, QDRANT_BIN, QDRANT_IMAGE, STORAGE_ROOT: repassados ao run_conditions.sh
#
#  Saída: data/xiao_gist/prova_n<N>_s<seed>/<braço>/ e, no fim,
#         data/xiao_gist/prova_n<N>_summary.csv (python -m xiao_gist.prova_report)
# ============================================================================
set -u
N_BASE=100000
ITERATIONS=300
FROZEN_ITERATIONS=50
SEEDS="42 43 44"
ARMS="hnswlib frozen no_healing default no_vacuum"
PASS=()
for arg in "$@"; do
  case "$arg" in
    N_BASE=*) N_BASE="${arg#*=}" ;;
    ITERATIONS=*) ITERATIONS="${arg#*=}" ;;
    FROZEN_ITERATIONS=*) FROZEN_ITERATIONS="${arg#*=}" ;;
    SEEDS=*) SEEDS="${arg#*=}" ;;
    ARMS=*) ARMS="${arg#*=}" ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    *) PASS+=("$arg") ;;
  esac
done
cd "$(dirname "$0")/.."

for seed in $SEEDS; do
  name="prova_n${N_BASE}_s${seed}"
  for arm in $ARMS; do
    it="$ITERATIONS"
    [[ "$arm" == "frozen" ]] && it="$FROZEN_ITERATIONS"
    XG_SEED="$seed" ./xiao_gist/run_conditions.sh NAME="$name" N_BASE="$N_BASE" ITERATIONS="$it" \
      CONDITIONS="$arm" ${PASS[@]+"${PASS[@]}"}
  done
  python -m xiao_gist.analyze --run-name "$name" || true
done
python -m xiao_gist.prova_report --n-base "$N_BASE" --seeds $SEEDS
