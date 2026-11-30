#!/usr/bin/env bash
# ============================================================================
#  run_weaviate_conditions.sh - protocolo de Xiao et al. no Weaviate, uma
#  condição por vez, com servidor reiniciado e storage limpo entre elas.
#
#  USO
#      ./xiao_gist/run_weaviate_conditions.sh                       # GIST, 3 condições
#      ./xiao_gist/run_weaviate_conditions.sh DATASET=pdfs NAME=pdfs_w ITERATIONS=1000
#      ./xiao_gist/run_weaviate_conditions.sh N_BASE=100000 ITERATIONS=300 CONDITIONS=w_cleanup
#      ./xiao_gist/run_weaviate_conditions.sh ENGINE=binary WEAVIATE_BIN=/opt/weaviate/weaviate
#      ./xiao_gist/run_weaviate_conditions.sh RESUME=1 CONDITIONS="w_default w_no_cleanup"
#
#  OPÇÕES
#      DATASET=gist         gist | pdfs   (pdfs: rode antes python -m xiao_gist.prepare_pdf_dataset)
#      CONDITIONS="w_cleanup w_default w_no_cleanup"
#      ITERATIONS=5000      NAME=weaviate_<dataset>     N_BASE=0 (0 = tudo)
#      ENGINE=podman        podman | docker | binary
#      WEAVIATE_IMAGE=cr.weaviate.io/semitechnologies/weaviate:1.40.2
#      WEAVIATE_BIN=weaviate
#      STORAGE_ROOT=$HOME/servicos/weaviate-xiao
#      RESUME=0
#      DURATION_H=0         >0: roda por este número de horas (ignora ITERATIONS)
#      EXTRA_ARGS=""        argumentos extras para run_weaviate.py (usado por run_rejuv.sh)
#      CGROUP_SCOPE=auto    binário no próprio cgroup (ver xiao_gist/lib_server.sh)
# ============================================================================
set -u
DATASET=gist
CONDITIONS="w_cleanup w_default w_no_cleanup"
ITERATIONS=5000
NAME=""
N_BASE=0
ENGINE=podman
WEAVIATE_IMAGE=cr.weaviate.io/semitechnologies/weaviate:1.40.2
WEAVIATE_BIN=weaviate
STORAGE_ROOT="$HOME/servicos/weaviate-xiao"
RESUME=0
DURATION_H=0
EXTRA_ARGS=""
for arg in "$@"; do
  case "$arg" in
    DATASET=*) DATASET="${arg#*=}" ;;
    CONDITIONS=*) CONDITIONS="${arg#*=}" ;;
    ITERATIONS=*) ITERATIONS="${arg#*=}" ;;
    NAME=*) NAME="${arg#*=}" ;;
    N_BASE=*) N_BASE="${arg#*=}" ;;
    ENGINE=*) ENGINE="${arg#*=}" ;;
    WEAVIATE_IMAGE=*) WEAVIATE_IMAGE="${arg#*=}" ;;
    WEAVIATE_BIN=*) WEAVIATE_BIN="${arg#*=}" ;;
    STORAGE_ROOT=*) STORAGE_ROOT="${arg#*=}" ;;
    RESUME=*) RESUME="${arg#*=}" ;;
    DURATION_H=*) DURATION_H="${arg#*=}" ;;
    EXTRA_ARGS=*) EXTRA_ARGS="${arg#*=}" ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done
[[ -z "$NAME" ]] && NAME="weaviate_${DATASET}"
export XG_DATASET="$DATASET"
HTTP_PORT="${WEAVIATE_PORT:-8080}"
GRPC_PORT="${WEAVIATE_GRPC_PORT:-50051}"
METRICS_PORT="${WEAVIATE_METRICS_PORT:-2112}"
CONTAINER="${XG_WEAVIATE_CONTAINER:-weaviate-xiao}"
cd "$(dirname "$0")/.."
source xiao_gist/lib_server.sh
fail() { echo "ERRO: $*"; exit 1; }

# Variáveis do servidor. QUERY_MAXIMUM_RESULTS precisa ser >= N para a busca
# exaustiva (limit = N) que conta os pontos inalcançáveis.
SERVER_ENV=(
  "AUTHENTICATION_ANONYMOUS_ACCESS_ENABLED=true"
  "QUERY_MAXIMUM_RESULTS=10000000"
  "GRPC_MAX_MESSAGE_SIZE=2000000000"
  "PROMETHEUS_MONITORING_ENABLED=true"
  "DISABLE_TELEMETRY=true"
  "ASYNC_INDEXING=false"
  "CLUSTER_HOSTNAME=node1"
  "RAFT_BOOTSTRAP_EXPECT=1"
  "RAFT_JOIN=node1"
)

stop_weaviate() {
  case "$ENGINE" in
    podman|docker) $ENGINE rm -f "$CONTAINER" >/dev/null 2>&1 ;;
    binary) [[ -f "$STORAGE_ROOT/weaviate.pid" ]] && kill "$(cat "$STORAGE_ROOT/weaviate.pid")" 2>/dev/null; sleep 3 ;;
  esac
}

start_weaviate() {
  local cond="$1" storage="$2"
  if curl -sf "http://127.0.0.1:${HTTP_PORT}/v1/.well-known/ready" >/dev/null; then
    fail "já existe um Weaviate respondendo na porta ${HTTP_PORT}; pare-o antes"
  fi
  case "$ENGINE" in
    podman|docker)
      local eflags=()
      for kv in "${SERVER_ENV[@]}"; do eflags+=(-e "$kv"); done
      $ENGINE run -d --name "$CONTAINER" \
        -p "127.0.0.1:${HTTP_PORT}:8080" -p "127.0.0.1:${GRPC_PORT}:50051" -p "127.0.0.1:${METRICS_PORT}:2112" \
        -v "${storage}:/var/lib/weaviate:Z" -e PERSISTENCE_DATA_PATH=/var/lib/weaviate "${eflags[@]}" \
        "$WEAVIATE_IMAGE" >/dev/null || fail "não consegui iniciar o container"
      ;;
    binary)
      ( for kv in "${SERVER_ENV[@]}"; do export "$kv"; done
        export PERSISTENCE_DATA_PATH="$storage" CLUSTER_ADVERTISE_ADDR=127.0.0.1 GRPC_PORT="$GRPC_PORT" \
               PROMETHEUS_MONITORING_PORT="$METRICS_PORT"
        launch_bg "$STORAGE_ROOT/weaviate_${cond}.log" "$STORAGE_ROOT/weaviate.pid" \
          "$WEAVIATE_BIN" --host 127.0.0.1 --port "$HTTP_PORT" --scheme http ) || fail "não consegui iniciar o Weaviate"
      ;;
    *) fail "ENGINE inválido: $ENGINE" ;;
  esac
  for _ in $(seq 1 120); do
    curl -sf "http://127.0.0.1:${HTTP_PORT}/v1/.well-known/ready" >/dev/null && return 0
    sleep 1
  done
  fail "Weaviate não ficou pronto em 120 s"
}

mkdir -p "$STORAGE_ROOT" "${XG_OUTPUT_ROOT:-data/xiao_gist}/$NAME"
python -c "import xiao_gist.run_weaviate" || fail "dependências ausentes (pip install -r requirements.txt)"

for cond in $CONDITIONS; do
  echo "=============================================================="
  echo " weaviate: $cond   dataset: $DATASET   iterações: $ITERATIONS   início: $(date '+%F %T')"
  echo "=============================================================="
  storage="$STORAGE_ROOT/${DATASET}_$cond"
  stop_weaviate
  [[ "$RESUME" != "1" ]] && rm -rf "$storage"
  mkdir -p "$storage"
  start_weaviate "$cond" "$storage"
  extra=()
  [[ "$RESUME" == "1" ]] && extra+=(--resume)
  # com duração definida, o limite de iterações vira só um teto de segurança
  [[ "$DURATION_H" != "0" ]] && extra+=(--duration-hours "$DURATION_H") && ITERATIONS=100000000
  WEAVIATE_STORAGE_DIR="$storage" python -m xiao_gist.run_weaviate \
    --condition "$cond" --run-name "$NAME" --iterations "$ITERATIONS" --n-base "$N_BASE" ${extra[@]+"${extra[@]}"} $EXTRA_ARGS \
    || echo "[aviso] $cond terminou com erro; use RESUME=1 para continuar."
  stop_weaviate
done
echo "fim: $(date '+%F %T')"
