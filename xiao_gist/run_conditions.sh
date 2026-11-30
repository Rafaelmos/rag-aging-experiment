#!/usr/bin/env bash
# ============================================================================
#  run_conditions.sh - roda o protocolo de Xiao et al. no Qdrant para cada
#  condição do otimizador, reiniciando o Qdrant entre elas com storage limpo.
#
#  USO
#      ./xiao_gist/run_conditions.sh                          # 3 condições, 5000 iterações
#      ./xiao_gist/run_conditions.sh CONDITIONS="default" ITERATIONS=20 NAME=smoke N_BASE=20000
#      ./xiao_gist/run_conditions.sh ENGINE=binary QDRANT_BIN=/opt/qdrant/qdrant
#      ./xiao_gist/run_conditions.sh RESUME=1                # retoma de onde parou
#
#  OPÇÕES
#      CONDITIONS="default no_healing no_vacuum"   ordem de execução
#                           (também: frozen; hnswlib = controle positivo, sem Qdrant)
#      ITERATIONS=5000      iterações por condição
#      NAME=gist_5000       pasta em data/xiao_gist/
#      N_BASE=0             0 = GIST1M inteiro; >0 = só os primeiros N vetores
#      ENGINE=podman        podman | docker | binary
#      QDRANT_IMAGE=docker.io/qdrant/qdrant:v1.19.1
#      QDRANT_BIN=qdrant    caminho do binário (ENGINE=binary)
#      STORAGE_ROOT=$HOME/servicos/qdrant-xiao   storage por condição
#      RESUME=0             1 = não apaga o storage e passa --resume
#      DURATION_H=0         >0: roda por este número de horas (ignora ITERATIONS)
#      NO_WAIT=0            1 = não espera o otimizador (já é o padrão de q_default/q_control)
#      EXTRA_ARGS=""        argumentos extras para run.py (usado por run_rejuv_qdrant.sh)
#      CGROUP_SCOPE=auto    binário no próprio cgroup (ver xiao_gist/lib_server.sh)
#
#  SEMPRE dentro do tmux: 5.000 iterações no GIST1M levam dias por condição.
#      tmux new -s xiao
#      ./xiao_gist/run_conditions.sh 2>&1 | tee -a data/xiao_gist/run.log
# ============================================================================
set -u

CONDITIONS="default no_healing no_vacuum"
ITERATIONS=5000
NAME=gist_5000
N_BASE=0
ENGINE=podman
QDRANT_IMAGE=docker.io/qdrant/qdrant:v1.19.1
QDRANT_BIN=qdrant
STORAGE_ROOT="$HOME/servicos/qdrant-xiao"
RESUME=0
DURATION_H=0
NO_WAIT=0
EXTRA_ARGS=""
for arg in "$@"; do
  case "$arg" in
    CONDITIONS=*) CONDITIONS="${arg#*=}" ;;
    ITERATIONS=*) ITERATIONS="${arg#*=}" ;;
    NAME=*) NAME="${arg#*=}" ;;
    N_BASE=*) N_BASE="${arg#*=}" ;;
    ENGINE=*) ENGINE="${arg#*=}" ;;
    QDRANT_IMAGE=*) QDRANT_IMAGE="${arg#*=}" ;;
    QDRANT_BIN=*) QDRANT_BIN="${arg#*=}" ;;
    STORAGE_ROOT=*) STORAGE_ROOT="${arg#*=}" ;;
    RESUME=*) RESUME="${arg#*=}" ;;
    DURATION_H=*) DURATION_H="${arg#*=}" ;;
    NO_WAIT=*) NO_WAIT="${arg#*=}" ;;
    EXTRA_ARGS=*) EXTRA_ARGS="${arg#*=}" ;;
    -h|--help) sed -n '2,31p' "$0"; exit 0 ;;
    *) echo "argumento desconhecido: $arg"; exit 1 ;;
  esac
done

HTTP_PORT="${QDRANT_PORT:-6333}"
GRPC_PORT="${QDRANT_GRPC_PORT:-6334}"
CONTAINER="${XG_CONTAINER_NAME:-qdrant-xiao}"
cd "$(dirname "$0")/.."
source xiao_gist/lib_server.sh

fail() { echo "ERRO: $*"; exit 1; }

# Lê o server_env da condição em config.py (fonte única da verdade).
server_env() {
  python - "$1" <<'PY'
import sys
from xiao_gist import config
for k, v in config.CONDITIONS[sys.argv[1]]["server_env"].items():
    print(f"{k}={v}")
PY
}

stop_qdrant() {
  case "$ENGINE" in
    podman|docker) $ENGINE rm -f "$CONTAINER" >/dev/null 2>&1 ;;
    binary) [[ -f "$STORAGE_ROOT/qdrant.pid" ]] && kill "$(cat "$STORAGE_ROOT/qdrant.pid")" 2>/dev/null; sleep 2 ;;
  esac
}

start_qdrant() {
  local cond="$1" storage="$2"
  # Outro Qdrant na mesma porta faria esta condição gravar no servidor errado.
  if curl -sf "http://127.0.0.1:${HTTP_PORT}/" >/dev/null; then
    fail "já existe um Qdrant respondendo na porta ${HTTP_PORT}; pare-o antes (ou use QDRANT_PORT)"
  fi
  local envs=()
  while IFS= read -r kv; do [[ -n "$kv" ]] && envs+=("$kv"); done < <(server_env "$cond")
  case "$ENGINE" in
    podman|docker)
      local eflags=()
      for kv in ${envs[@]+"${envs[@]}"}; do eflags+=(-e "$kv"); done
      $ENGINE run -d --name "$CONTAINER" \
        -p "127.0.0.1:${HTTP_PORT}:6333" -p "127.0.0.1:${GRPC_PORT}:6334" \
        -v "${storage}:/qdrant/storage:Z" ${eflags[@]+"${eflags[@]}"} "$QDRANT_IMAGE" >/dev/null \
        || fail "não consegui iniciar o container"
      ;;
    binary)
      ( export QDRANT__STORAGE__STORAGE_PATH="$storage" QDRANT__SERVICE__HTTP_PORT="$HTTP_PORT" \
               QDRANT__SERVICE__GRPC_PORT="$GRPC_PORT" QDRANT__TELEMETRY_DISABLED=true
        for kv in ${envs[@]+"${envs[@]}"}; do export "$kv"; done
        launch_bg "$STORAGE_ROOT/qdrant_${cond}.log" "$STORAGE_ROOT/qdrant.pid" "$QDRANT_BIN" ) \
        || fail "não consegui iniciar o Qdrant"
      ;;
    *) fail "ENGINE inválido: $ENGINE" ;;
  esac
  for _ in $(seq 1 60); do
    curl -sf "http://127.0.0.1:${HTTP_PORT}/" >/dev/null && return 0
    sleep 1
  done
  fail "Qdrant não respondeu em 60 s"
}

mkdir -p "$STORAGE_ROOT" "${XG_OUTPUT_ROOT:-data/xiao_gist}/$NAME"
python -c "import xiao_gist.run" || fail "dependências Python ausentes (pip install -r requirements.txt)"

for cond in $CONDITIONS; do
  echo "=============================================================="
  echo " condição: $cond   iterações: $ITERATIONS   início: $(date '+%F %T')"
  echo "=============================================================="
  if [[ "$cond" == "hnswlib" ]]; then
    # controle positivo: roda em processo, sem Qdrant
    extra=()
    [[ "$RESUME" == "1" ]] && extra+=(--resume)
    python -m xiao_gist.run_hnswlib --run-name "$NAME" --iterations "$ITERATIONS" --n-base "$N_BASE" ${extra[@]+"${extra[@]}"} \
      || echo "[aviso] hnswlib terminou com erro; use RESUME=1 para continuar."
    continue
  fi
  storage="$STORAGE_ROOT/$cond"
  stop_qdrant
  if [[ "$RESUME" != "1" ]]; then rm -rf "$storage"; fi
  mkdir -p "$storage"
  start_qdrant "$cond" "$storage"
  extra=()
  [[ "$RESUME" == "1" ]] && extra+=(--resume)
  [[ "$NO_WAIT" == "1" ]] && extra+=(--no-wait-optimizer)
  # com duração definida, o limite de iterações vira só um teto de segurança
  [[ "$DURATION_H" != "0" ]] && extra+=(--duration-hours "$DURATION_H") && ITERATIONS=100000000
  QDRANT_STORAGE_DIR="$storage" python -m xiao_gist.run \
    --condition "$cond" --run-name "$NAME" --iterations "$ITERATIONS" --n-base "$N_BASE" ${extra[@]+"${extra[@]}"} $EXTRA_ARGS \
    || echo "[aviso] condição $cond terminou com erro; veja o log. Use RESUME=1 para continuar."
  stop_qdrant
done
echo "fim: $(date '+%F %T')"
