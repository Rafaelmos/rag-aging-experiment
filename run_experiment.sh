#!/usr/bin/env bash
# ============================================================================
#  run_experiment.sh - runs the scenarios sequentially, from reset to collection.
#
#  USAGE
#      ./run_experiment.sh                                  # 4 scenarios, 1800s
#      ./run_experiment.sh DURATION=1800
#      ./run_experiment.sh DURATION=86400 NAME=run_24h
#      ./run_experiment.sh DURATION=300 SCENARIOS=c2_steady_churn NAME=smoke
#
#  OUTPUT
#      data/[NAME/]metrics_<scenario>_<duration>_sec.csv
#      data/[NAME/]query_latency_<scenario>_<duration>_sec.csv
#
#  OPTIONS
#      DURATION=N     seconds per scenario              (default 1800)
#      SCENARIOS=".." quoted list                       (default: all four)
#      NAME=x         subfolder under data/             (default: none)
#      FORCE=1        redo an already completed scenario(default: skip)
#      BASELINE=N     idle collection before workload   (default 10s)
#
#  RESUME: scenarios whose CSV already exists are SKIPPED. If a 4-day run dies
#  on the third scenario, re-running the same command resumes from there
#  instead of redoing everything.
#
#  ALWAYS inside tmux:
#      tmux new -s exp
#      ./run_experiment.sh DURATION=86400 NAME=run_24h 2>&1 | tee data/run_24h/run.log
# ============================================================================

set -u

DURATION=1800
SCENARIOS="c0_idle c1_stable c2_steady_churn c3_bursty_churn"
NAME=""
FORCE="${FORCE:-0}"
BASELINE="${BASELINE:-10}"

for arg in "$@"; do
  case "$arg" in
    DURATION=*|duration=*|Duration=*)    DURATION="${arg#*=}"  ;;
    SCENARIOS=*|scenarios=*|Scenarios=*) SCENARIOS="${arg#*=}" ;;
    NAME=*|name=*|Name=*)                NAME="${arg#*=}"      ;;
    FORCE=*|force=*|Force=*)             FORCE="${arg#*=}"     ;;
    BASELINE=*|baseline=*)               BASELINE="${arg#*=}"  ;;
    -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
    *) echo "unknown argument: '$arg'"; echo "use -h for help"; exit 1 ;;
  esac
done

fail() { echo; echo "ERROR: $*"; echo; exit 1; }

# ---------------------------------------------------------------- pre-flight
# Tudo antes de qualquer trabalho pesado: um run longo que morre no minuto 3
# por variável não exportada custa um dia; a checagem custa um segundo.
echo "=============================================================="
echo " PRE-FLIGHT CHECKS"
echo "=============================================================="

[[ -n "${VIRTUAL_ENV:-}" ]] || fail "virtualenv not active. Run: source .venv-aging/bin/activate"
echo "  [ok] venv ......... ${VIRTUAL_ENV}"

[[ -n "${QDRANT_PORT:-}" ]] || fail "QDRANT_PORT not set. Run: source env-aging.sh"
echo "  [ok] qdrant ....... ${QDRANT_HOST:-127.0.0.1}:${QDRANT_PORT}"

# Nomes validados pelo próprio módulo, não por uma lista duplicada aqui:
# assim um typo aparece agora, e não depois de horas de coleta.
CANON_LIST=""
for SC in $SCENARIOS; do
  C=$(python -c "
import sys, scenarios
try: sys.stdout.write(scenarios.resolve_scenario('${SC}'))
except Exception as e: sys.stderr.write(str(e)); sys.exit(1)
") || fail "invalid scenario: '${SC}'"
  CANON_LIST="${CANON_LIST} ${C}"
done
echo "  [ok] scenarios ....${CANON_LIST}"

# O telemetry falha em silêncio por design (para não derrubar um run longo).
# Aqui o silêncio ainda é barato, então é o lugar certo de verificar.
python - <<'PY' || fail "no response from Qdrant - check port and container"
import sys, qdrant_telemetry
if all(v is None for v in qdrant_telemetry.fetch().values()):
    sys.stderr.write("telemetry empty\n"); sys.exit(1)
PY
echo "  [ok] telemetry .... responding"

# O conjunto de consultas é carregado só DEPOIS do ingest, dentro do collector
# e do workload. Sem esta checagem, um arquivo faltando só aparece após ~8 min
# de ingest — e derruba os dois processos de uma vez.
NQ=$(python -c "
import sys, queryset, config
try:
    sys.stdout.write(str(len(queryset.load_query_texts())))
except Exception as e:
    sys.stderr.write(str(e)); sys.exit(1)
") || fail "query set unavailable (see message above)"
python -c "
import sys, config
need = max(config.RECALL_QUERY_COUNT, config.QUERY_BATCH_SIZE)
sys.exit(0 if ${NQ} >= need else 1)
" || fail "query set has ${NQ} queries, fewer than RECALL_QUERY_COUNT/QUERY_BATCH_SIZE require"
echo "  [ok] query set .... ${NQ} domain queries"

STORAGE="${QDRANT_STORAGE_DIR:-}"
if [[ -n "$STORAGE" && -d "$STORAGE" ]] && du -sh "$STORAGE" >/dev/null 2>&1; then
  echo "  [ok] storage ...... $(du -sh "$STORAGE" | cut -f1) at ${STORAGE}"
else
  echo "  [WARN] storage unreadable or missing - storage_disk_mb will be empty."
fi

FREE_GB=$(df -BG --output=avail . 2>/dev/null | tail -1 | tr -dc '0-9')
[[ -n "$FREE_GB" && "$FREE_GB" -lt 5 ]] \
  && echo "  [WARN] only ${FREE_GB}GB free" \
  || echo "  [ok] disk ......... ${FREE_GB:-?}GB free"

OUTDIR="data"
[[ -n "$NAME" ]] && OUTDIR="data/${NAME}"
mkdir -p "$OUTDIR" data/run_metadata
echo "  [ok] output ....... ${OUTDIR}/"

if [[ -n "${QDRANT_CONTAINER:-}" ]]; then
  if podman inspect "$QDRANT_CONTAINER" >/dev/null 2>&1; then
    echo "  [ok] container .... ${QDRANT_CONTAINER} (restarted before each scenario)"
  else
    fail "container '${QDRANT_CONTAINER}' not found by podman. Fix QDRANT_CONTAINER in env-aging.sh"
  fi
else
  echo "  [WARN] QDRANT_CONTAINER not set - process will NOT be restarted between"
  echo "         scenarios, so qdrant_rss_mb and total_optimized_points carry over"
  echo "         and are not comparable across groups."
fi

# Runs longos em notebook: suspender no meio abre buraco na série temporal, e
# total_optimized_points (cumulativo) dá um salto na volta que contamina a
# análise de tendência.
N_SC=$(echo $CANON_LIST | wc -w)
HOURS=$(python -c "print(f'{${DURATION}/3600:.1f}')")
TOTAL_H=$(python -c "print(f'{${DURATION}*${N_SC}/3600:.1f}')")
LONG=$(python -c "print(1 if ${DURATION} >= 14400 else 0)")

echo
echo "  ${N_SC} scenarios x ${HOURS}h = ~${TOTAL_H}h + ingest time"

if [[ "$LONG" == "1" ]]; then
  if systemctl is-enabled sleep.target >/dev/null 2>&1; then
    echo
    echo "  [WARN] suspend is ENABLED for a ${TOTAL_H}h run."
    echo "         A suspend leaves a gap in the time series and makes"
    echo "         total_optimized_points jump, contaminating trend analysis."
    echo "           sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target"
    echo "           loginctl enable-linger \$USER"
    read -r -p "         Continue anyway? [y/N] " ok
    [[ "$ok" == "y" || "$ok" == "Y" ]] || exit 1
  fi
  if [[ -z "${TMUX:-}" ]]; then
    echo "  [WARN] not inside tmux - closing the terminal kills the run."
    read -r -p "         Continue anyway? [y/N] " ok
    [[ "$ok" == "y" || "$ok" == "Y" ]] || exit 1
  fi
fi

# ------------------------------------------------------------------ main loop
RUN_START=$(date '+%Y-%m-%d %H:%M:%S')
echo
echo "=============================================================="
echo " EXPERIMENT  |  ${HOURS}h per scenario  |  start ${RUN_START}"
echo "=============================================================="

DONE_LIST=""; SKIP_LIST=""; FAIL_LIST=""
COLLECTOR_PID=""; WORKLOAD_PID=""

cleanup() {
  echo; echo "[interrupted] terminating child processes..."
  [[ -n "$COLLECTOR_PID" ]] && kill "$COLLECTOR_PID" 2>/dev/null
  [[ -n "$WORKLOAD_PID" ]] && kill "$WORKLOAD_PID" 2>/dev/null
  wait 2>/dev/null
  echo "[interrupted] partial data preserved in ${OUTDIR}/"
  exit 130
}
trap cleanup INT TERM

for SC in $CANON_LIST; do
  MET="${OUTDIR}/metrics_${SC}_${DURATION}_sec.csv"
  LAT="${OUTDIR}/query_latency_${SC}_${DURATION}_sec.csv"

  echo
  echo "##############################################################"
  echo "# ${SC}   $(date '+%Y-%m-%d %H:%M:%S')"
  echo "##############################################################"

  # Retomada: não refaz o que já foi coletado.
  if [[ -e "$MET" && "$FORCE" != "1" ]]; then
    echo "  SKIPPED - '${MET}' already exists. (FORCE=1 to redo)"
    SKIP_LIST="${SKIP_LIST} ${SC}"
    continue
  fi

  # 0. reinício do processo Qdrant.
  #    Sem isto, métricas de nível de PROCESSO atravessam os cenários: o RSS
  #    do C3 carrega o que C0, C1 e C2 deixaram, e total_optimized_points é
  #    cumulativo desde o start do processo (não é zerado por --recreate).
  #    Nos runs de 6h anteriores o RSS cresceu com tau=+0,85 no CONTROLE, o
  #    que só é explicável por carry-over. Reiniciar dá a cada cenário a
  #    mesma linha de base de processo, que é o que torna os grupos
  #    comparáveis.
  if [[ -n "${QDRANT_CONTAINER:-}" ]]; then
    echo "[0/4] restarting container '${QDRANT_CONTAINER}'   $(date '+%H:%M:%S')"
    if ! podman restart "$QDRANT_CONTAINER" >/dev/null 2>&1; then
      echo "  FAILED to restart container - skipping ${SC} and continuing."
      FAIL_LIST="${FAIL_LIST} ${SC}(restart)"
      continue
    fi
    # espera o serviço responder de novo antes de qualquer chamada
    UP=0
    for _ in $(seq 1 60); do
      if python -c "
import sys, urllib.request
try:
    urllib.request.urlopen('http://${QDRANT_HOST:-127.0.0.1}:${QDRANT_PORT}/readyz', timeout=2)
except Exception:
    sys.exit(1)
" 2>/dev/null; then UP=1; break; fi
      sleep 2
    done
    if [[ "$UP" != "1" ]]; then
      echo "  FAILED: Qdrant did not come back up - skipping ${SC}."
      FAIL_LIST="${FAIL_LIST} ${SC}(restart-timeout)"
      continue
    fi
    echo "      back up after $(date '+%H:%M:%S')"
  else
    echo "[0/4] QDRANT_CONTAINER not set - process NOT restarted."
    echo "      Process-level metrics (qdrant_rss_mb, total_optimized_points)"
    echo "      will carry over from the previous scenario."
  fi

  # 1. reset - reaproveitar a coleção do cenário anterior carrega o estado
  #    residual dele para dentro deste, e o estado residual é a variável
  #    em estudo.
  echo "[1/4] ingest --recreate   $(date '+%H:%M:%S')"
  if ! python ingest.py --recreate; then
    echo "  FAILED at ingest - skipping ${SC} and continuing."
    FAIL_LIST="${FAIL_LIST} ${SC}(ingest)"
    continue
  fi

  # 2. começar com o índice em yellow faz indexed_vector_excess iniciar
  #    negativo e contamina os primeiros minutos - justamente o indicador
  #    mais sensível.
  echo "[2/4] validate            $(date '+%H:%M:%S')"
  if ! python validate.py --timeout 900; then
    echo "  FAILED at validation - skipping ${SC} and continuing."
    FAIL_LIST="${FAIL_LIST} ${SC}(validate)"
    continue
  fi

  # 3. collector
  echo "[3/4] collector -> ${MET}"
  python collector.py --scenario "$SC" --duration "$DURATION" --out "$MET" &
  COLLECTOR_PID=$!
  sleep "$BASELINE"

  # 4. workload (C0 roda sem workload: só a sondagem do collector)
  # Os códigos de saída dos dois são verificados: um deles morrendo em
  # segundo plano produziria um cenário "concluído" com CSV vazio ou
  # ausente, e o erro só apareceria na análise, dias depois.
  WORKLOAD_PID=""
  WL_RC=0
  if [[ "$SC" == "c0_idle" ]]; then
    echo "[4/4] C0 - no workload, collector probing only"
  else
    echo "[4/4] workload  -> ${LAT}"
    python workload.py --scenario "$SC" --duration "$DURATION" --latency-out "$LAT" &
    WORKLOAD_PID=$!
    wait "$WORKLOAD_PID"; WL_RC=$?
  fi
  wait "$COLLECTOR_PID"; CO_RC=$?
  COLLECTOR_PID=""; WORKLOAD_PID=""

  PROBLEM=""
  [[ "$CO_RC" -ne 0 ]] && PROBLEM="${PROBLEM} collector(rc=${CO_RC})"
  [[ "$WL_RC" -ne 0 ]] && PROBLEM="${PROBLEM} workload(rc=${WL_RC})"
  [[ ! -s "$MET" ]]    && PROBLEM="${PROBLEM} no-metrics-csv"
  if [[ "$SC" != "c0_idle" && ! -s "$LAT" ]]; then
    PROBLEM="${PROBLEM} no-latency-csv"
  fi

  if [[ -n "$PROBLEM" ]]; then
    echo
    echo "  FAILED ${SC}:${PROBLEM}"
    echo "  Scroll up for the traceback. Fix it before running the full experiment."
    FAIL_LIST="${FAIL_LIST} ${SC}(${PROBLEM// /,})"
    # CSV parcial renomeado: não pode ser confundido com dado válido, nem
    # bloquear a retomada pela checagem de "já existe".
    [[ -e "$MET" ]] && mv "$MET" "${MET}.failed"
    [[ -e "$LAT" ]] && mv "$LAT" "${LAT}.failed"
    continue
  fi

  echo "--- ${SC} done $(date '+%H:%M:%S') - $(( $(wc -l < "$MET") - 1 )) rows"
  if [[ -f "$LAT" ]]; then
    echo "    operations:"
    tail -n +2 "$LAT" | cut -d, -f4 | sort | uniq -c | sed 's/^/     /'
  fi
  DONE_LIST="${DONE_LIST} ${SC}"
done

trap - INT TERM

# -------------------------------------------------------------------- summary
echo
echo "=============================================================="
echo " END - start ${RUN_START}   end $(date '+%Y-%m-%d %H:%M:%S')"
echo "=============================================================="
echo "  completed:${DONE_LIST:- none}"
[[ -n "$SKIP_LIST" ]] && echo "  skipped:  ${SKIP_LIST}  (already existed)"
[[ -n "$FAIL_LIST" ]] && echo "  FAILED:   ${FAIL_LIST}"
echo
ls -la "${OUTDIR}"/*_${DURATION}_sec.csv 2>/dev/null
echo
echo "Burst truncation (must be 0 - relevant for C3):"
grep -h "truncated" data/run_metadata/*.json 2>/dev/null | tail -8 | sed 's/^/  /'
echo
[[ -n "$FAIL_LIST" ]] && exit 1
exit 0
