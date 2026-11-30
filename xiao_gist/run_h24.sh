#!/usr/bin/env bash
# ============================================================================
#  run_h24.sh - experimento EQUIVALENTE ao principal do Weaviate (run_24h.sh),
#  agora no hnswlib (a implementação usada por Xiao et al.), com o corpus de
#  artigos e os parâmetros do Xiao.
#
#    h_default   hnswlib COM churn (5 % dos chunks por iteração; update no
#                lugar, como no código do Xiao: mark_deleted + replace_deleted)
#    h_control   hnswlib SEM churn (mesmas medições)
#
#  Igual ao w24 e ao q24: dataset, semente, sorteio das deleções, ids
#  alternando entre i e i+N, M = 32, ef de construção = 600, ef de busca = 800,
#  distância L2² (o "l2" do hnswlib), consultas medidas uma a uma,
#  autoverificação de 2.000 pontos a cada 10 iterações, escada de ef a cada
#  100 iterações. Diferença de natureza: o hnswlib é uma biblioteca, sem
#  servidor; o índice vive no processo Python, cuja memória é a medida.
#
#  USO (dentro do tmux)
#      ./xiao_gist/run_h24.sh
#      ./xiao_gist/run_h24.sh DURATION_H=0.1 NAME=h_teste             # ensaio curto
#
#  OPÇÕES
#      SCENARIOS="h_default h_control"   DURATION_H=24   SEED=42   PROFILE=xiao|padrao (XG_PROFILE)
#      NAME=h24_<DATASET>_s<SEED>        DATASET=pdfs    MAX_RETRIES=5
#      WEAVIATE_RUN=data/xiao_gist/w24_<DATASET>_s<SEED>
#      QDRANT_RUN=data/xiao_gist/q24_<DATASET>_s<SEED>   (se existirem, entram na comparação)
#
#  Saída: data/xiao_gist/<NAME>/<cenário>/
# ============================================================================
set -u
SCENARIOS="h_default h_control"
DURATION_H=24
SEED=42
NAME=""
PROFILE="${XG_PROFILE:-xiao}"   # xiao = 1ª campanha; padrao = parâmetros de fábrica
DATASET=pdfs
MAX_RETRIES=5
WEAVIATE_RUN=""
QDRANT_RUN=""
for arg in "$@"; do
  case "$arg" in
    SCENARIOS=*) SCENARIOS="${arg#*=}" ;;
    DURATION_H=*) DURATION_H="${arg#*=}" ;;
    SEED=*) SEED="${arg#*=}" ;;
    NAME=*) NAME="${arg#*=}" ;;
    PROFILE=*) PROFILE="${arg#*=}" ;;
    DATASET=*) DATASET="${arg#*=}" ;;
    MAX_RETRIES=*) MAX_RETRIES="${arg#*=}" ;;
    WEAVIATE_RUN=*) WEAVIATE_RUN="${arg#*=}" ;;
    QDRANT_RUN=*) QDRANT_RUN="${arg#*=}" ;;
    -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
case "$PROFILE" in xiao) SUF="" ; ROOT="data/xiao_gist" ;; padrao) SUF="def" ; ROOT="results" ;; *) echo "PROFILE inválido: $PROFILE (use xiao ou padrao)"; exit 1 ;; esac
[[ -z "$NAME" ]] && NAME="h24${SUF}_${DATASET}_s${SEED}"
[[ -z "$WEAVIATE_RUN" ]] && WEAVIATE_RUN="$ROOT/w24${SUF}_${DATASET}_s${SEED}"
[[ -z "$QDRANT_RUN" ]] && QDRANT_RUN="$ROOT/q24${SUF}_${DATASET}_s${SEED}"
cd "$(dirname "$0")/.."
export XG_PROFILE="$PROFILE" XG_OUTPUT_ROOT="$ROOT"
export XG_SEED="$SEED" XG_DATASET="$DATASET"
export XG_SEQUENTIAL_QUERIES=1          # mesma forma de medir dos bancos
export XG_HNSWLIB_CHECKPOINT_EVERY=0    # checkpoint por tempo, não a cada 50 iterações
export XG_HNSWLIB_CHECKPOINT_S="${XG_HNSWLIB_CHECKPOINT_S:-300}"
OUT="$ROOT/$NAME"
mkdir -p "$OUT"
LOG="$OUT/run_h24.log"

say() { echo "[h24 $(date '+%F %T')] $*" | tee -a "$LOG"; }

DSDIR="${XG_DATASET_DIR:-data/datasets/$DATASET}"
[[ -f "$DSDIR/${DATASET}_base.fvecs" ]] || { say "ERRO: dataset $DATASET ausente (rode python -m xiao_gist.prepare_pdf_dataset)"; exit 1; }
python -c "import numpy, hnswlib, pandas, scipy, matplotlib" 2>/dev/null || { say "ERRO: dependências Python ausentes (ative .venv-xiao e pip install -r requirements.txt)"; exit 1; }
if curl -sf "http://127.0.0.1:8080/v1/.well-known/ready" >/dev/null || curl -sf "http://127.0.0.1:6333/" >/dev/null; then
  say "AVISO: há um Weaviate ou Qdrant rodando; rodar junto distorce a comparação"
fi
say "início: perfil=$PROFILE, cenários=[$SCENARIOS] duração=${DURATION_H}h cada, semente=$SEED, dataset=$DATASET, hnswlib $(python -c 'import hnswlib; print(getattr(hnswlib, "__version__", "?"))')"

for sc in $SCENARIOS; do
  dir="$OUT/$sc"
  if [[ -f "$dir/done.json" ]]; then
    say "$sc já concluído ($(tr -d '\n ' < "$dir/done.json")); pulando"
    continue
  fi
  attempt=0
  while true; do
    extra=()
    [[ -f "$dir/checkpoint.npz" ]] && extra+=(--resume)
    say "$sc: tentativa $((attempt + 1)) ${extra[*]+"${extra[*]}"}"
    python -m xiao_gist.run_hnswlib --condition "$sc" --run-name "$NAME" --iterations 1000000000 \
      --duration-hours "$DURATION_H" ${extra[@]+"${extra[@]}"} 2>&1 | tee -a "$LOG" | grep --line-buffered -v "^\[hnswlib\] it "
    if [[ -f "$dir/done.json" ]]; then
      say "$sc concluído: $(tr -d '\n ' < "$dir/done.json")"
      break
    fi
    attempt=$((attempt + 1))
    if (( attempt > MAX_RETRIES )); then
      say "ERRO: $sc não concluiu após $MAX_RETRIES retomadas; veja $LOG"
      break
    fi
    say "$sc parou antes do fim; retomando em 30 s"
    sleep 30
  done
done

say "gerando comparação"
python -m xiao_gist.compare_engines --weaviate "$WEAVIATE_RUN" --qdrant "$QDRANT_RUN" --hnswlib "$OUT" 2>&1 | tee -a "$LOG" \
  || say "aviso: comparação falhou"
tar czf "$OUT.tar.gz" --exclude='checkpoint*' --exclude='unreachable_sets' "$OUT" "$DSDIR/${DATASET}_info.json" 2>/dev/null
say "fim. Pacote para enviar: $OUT.tar.gz"
