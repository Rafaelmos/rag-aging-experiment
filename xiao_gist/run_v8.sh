#!/usr/bin/env bash
# ============================================================================
#  run_v8.sh - mesmo protocolo de Xiao et al. em três motores e no dataset
#  escolhido, uma configuração por vez:
#
#    weaviate   w_cleanup, w_default, w_no_cleanup
#    qdrant     default, no_healing, frozen
#    hnswlib    referência (mecanismo do Xiao)
#
#  USO (no notebook, dentro do tmux)
#      ./xiao_gist/run_v8.sh DATASET=pdfs                 # seu corpus (prepara o dataset se faltar)
#      ./xiao_gist/run_v8.sh DATASET=gist N_BASE=100000 ITERATIONS=300
#      ./xiao_gist/run_v8.sh DATASET=pdfs ENGINES="weaviate"
#
#  OPÇÕES
#      DATASET=pdfs          pdfs | gist
#      ITERATIONS=1000       (pdfs: ~5,6 mil chunks, iterações rápidas)
#      FROZEN_ITERATIONS=50
#      N_BASE=0              0 = dataset inteiro
#      ENGINES="weaviate qdrant hnswlib"
#      SEED=42
#      ENGINE=podman         como subir os servidores (podman | docker)
#
#  Saída: data/xiao_gist/v8_<dataset>_s<seed>/<condição>/  e  analysis/
# ============================================================================
set -u
DATASET=pdfs
ITERATIONS=1000
FROZEN_ITERATIONS=50
N_BASE=0
ENGINES="weaviate qdrant hnswlib"
SEED=42
ENGINE=podman
for arg in "$@"; do
  case "$arg" in
    DATASET=*) DATASET="${arg#*=}" ;;
    ITERATIONS=*) ITERATIONS="${arg#*=}" ;;
    FROZEN_ITERATIONS=*) FROZEN_ITERATIONS="${arg#*=}" ;;
    N_BASE=*) N_BASE="${arg#*=}" ;;
    ENGINES=*) ENGINES="${arg#*=}" ;;
    SEED=*) SEED="${arg#*=}" ;;
    ENGINE=*) ENGINE="${arg#*=}" ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
cd "$(dirname "$0")/.."
export XG_DATASET="$DATASET" XG_SEED="$SEED"
NAME="v8_${DATASET}_s${SEED}"

if [[ "$DATASET" == "pdfs" && ! -f data/datasets/pdfs/pdfs_base.fvecs ]]; then
  echo "[v8] preparando o dataset dos PDFs (extração + MiniLM)..."
  python -m xiao_gist.prepare_pdf_dataset || { echo "ERRO na preparação do dataset"; exit 1; }
fi
if [[ "$DATASET" == "gist" && ! -f data/datasets/gist/gist_base.fvecs ]]; then
  echo "ERRO: GIST ausente; rode ./xiao_gist/download_gist.sh"; exit 1
fi

for eng in $ENGINES; do
  case "$eng" in
    weaviate)
      ./xiao_gist/run_weaviate_conditions.sh DATASET="$DATASET" NAME="$NAME" ITERATIONS="$ITERATIONS" \
        N_BASE="$N_BASE" ENGINE="$ENGINE" CONDITIONS="w_cleanup w_default w_no_cleanup" ;;
    qdrant)
      ./xiao_gist/run_conditions.sh NAME="$NAME" ITERATIONS="$ITERATIONS" N_BASE="$N_BASE" ENGINE="$ENGINE" \
        CONDITIONS="default no_healing"
      ./xiao_gist/run_conditions.sh NAME="$NAME" ITERATIONS="$FROZEN_ITERATIONS" N_BASE="$N_BASE" ENGINE="$ENGINE" \
        CONDITIONS="frozen" ;;
    hnswlib)
      ./xiao_gist/run_conditions.sh NAME="$NAME" ITERATIONS="$ITERATIONS" N_BASE="$N_BASE" CONDITIONS="hnswlib" ;;
    *) echo "motor desconhecido: $eng" ;;
  esac
done
python -m xiao_gist.analyze --run-name "$NAME"
echo "[v8] resultados em data/xiao_gist/$NAME/"
