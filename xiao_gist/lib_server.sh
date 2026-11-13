# ============================================================================
#  lib_server.sh - funções comuns para iniciar o servidor (Weaviate ou Qdrant)
#  como binário, em segundo plano. Uso: source xiao_gist/lib_server.sh
#
#  launch_bg <arquivo_de_log> <arquivo_pid> <comando> [argumentos...]
#
#  Se possível, o servidor roda no seu PRÓPRIO cgroup (systemd-run --user
#  --scope). Assim as métricas container_* (memória anônima, page cache,
#  memória de kernel/slab, CPU, I/O) passam a medir só o servidor, como no
#  Qdrant em container do v6. Sem isso, no modo binário, elas medem o cgroup da
#  sessão do usuário inteira e não servem para comparar.
#
#  CGROUP_SCOPE=auto  (padrão) usa o systemd-run se ele funcionar; senão, roda
#                     sem cgroup próprio e avisa no log
#  CGROUP_SCOPE=1     exige o cgroup próprio (falha se não der)
#  CGROUP_SCOPE=0     nunca usa
#  SCOPE_PROPS="-p MemoryMax=1500M"   propriedades extras do cgroup (ex.: teste
#                     de falha por falta de memória)
#
#  O systemd-run --scope executa o comando no próprio processo (exec), então o
#  pid gravado é o do servidor e o `kill $(cat pidfile)` continua funcionando.
#  As variáveis de ambiente exportadas antes da chamada chegam ao servidor.
# ============================================================================

scope_available() {
  command -v systemd-run >/dev/null 2>&1 && systemd-run --user --scope --quiet true >/dev/null 2>&1
}

launch_bg() {
  local log="$1" pidfile="$2"; shift 2
  local mode="${CGROUP_SCOPE:-auto}"
  if [[ "$mode" != "0" ]] && scope_available; then
    # shellcheck disable=SC2086
    nohup systemd-run --user --scope --quiet --collect -p MemoryAccounting=yes ${SCOPE_PROPS:-} "$@" \
      > "$log" 2>&1 &
    echo $! > "$pidfile"
    echo "[server] iniciado no próprio cgroup (systemd-run --user --scope), pid $(cat "$pidfile")"
  else
    if [[ "$mode" == "1" ]]; then
      echo "ERRO: CGROUP_SCOPE=1, mas 'systemd-run --user --scope' não funciona nesta sessão"
      return 1
    fi
    nohup "$@" > "$log" 2>&1 &
    echo $! > "$pidfile"
    echo "[server] AVISO: sem cgroup próprio; as métricas container_* medem a sessão inteira, não o servidor"
  fi
}
