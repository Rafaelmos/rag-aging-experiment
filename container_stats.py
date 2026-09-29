"""
Consumo de recursos do Qdrant lido do cgroup — memória real, CPU e I/O.

POR QUE ISSO EXISTE:
`qdrant_rss_mb` (psutil) SUBESTIMA o consumo do Qdrant nesta configuração. O
/telemetry mostrou `payload_storage_io_backend = mmap`: os arquivos de índice
e payload são mapeados em memória, então vivem no page cache. O RSS conta
essas páginas de forma irregular (só as residentes no momento), enquanto o
cgroup contabiliza corretamente, separando anônima (heap) de page cache.

É a mesma fonte que o `podman stats` lê. Lemos direto do /sys/fs/cgroup em vez
de chamar `podman stats` porque este roda a cada poll: 5s x 24h = 17.280
invocações, cada uma gastando ~1s e criando um processo filho — carga
significativa na mesma máquina que está sendo medida. Ler os arquivos do
cgroup custa microssegundos.

MÉTRICAS E O QUE CADA UMA RESPONDE:

  container_mem_mb        memória total cobrada ao container (anon + cache).
                          É o número que o `podman stats` mostra.
  container_mem_anon_mb   heap do Qdrant — estruturas em memória, grafo HNSW
                          não-mmap. Cresce com vazamento clássico.
  container_mem_file_mb   page cache dos arquivos mapeados. Cresce conforme o
                          índice em disco cresce e é tocado. É a parte que o
                          RSS não capta bem, e a que importa quando o disco
                          triplica em minutos.
  container_cpu_s         CPU acumulada (segundos). O delta entre dois polls
                          dá o uso de CPU DO QDRANT, separado do cliente —
                          que system_cpu_pct não consegue separar.
  container_io_write_mb   bytes escritos em disco, acumulado. Mede
                          DIRETAMENTE a amplificação de escrita do otimizador:
                          o smoke mostrou total_optimized_points 21,6x maior
                          que o churn bruto; esta coluna diz quantos bytes
                          isso custou.
  container_io_read_mb    bytes lidos, acumulado.

CUMULATIVOS: cpu_s, io_read_mb e io_write_mb contam desde o start do container
— use deltas na análise. O run_experiment.sh reinicia o container antes de
cada cenário, então a linha de base já começa limpa.

Suporta cgroup v2 (Fedora moderno) e v1 (layout híbrido antigo). Qualquer
falha — cgroup inacessível, arquivo ausente, formato inesperado — devolve
campos vazios em vez de derrubar uma execução de 24h.
"""
import os

CGROUP_ROOT = "/sys/fs/cgroup"

EMPTY = {
    "container_mem_mb": None,
    "container_mem_anon_mb": None,
    "container_mem_file_mb": None,
    "container_mem_kernel_mb": None,
    "container_slab_reclaimable_mb": None,
    "container_slab_unreclaimable_mb": None,
    "container_sock_mb": None,
    "container_pagetables_mb": None,
    "container_cpu_s": None,
    "container_io_read_mb": None,
    "container_io_write_mb": None,
}

FIELDS = list(EMPTY.keys())


def _read(path):
    try:
        with open(path, "r") as f:
            return f.read()
    except Exception:
        return None


def _read_int(path):
    raw = _read(path)
    if raw is None:
        return None
    raw = raw.strip()
    if raw in ("", "max"):
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _kv(raw):
    """'anon 123\\nfile 456\\n' -> {'anon': 123, 'file': 456}"""
    out = {}
    if not raw:
        return out
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) == 2:
            try:
                out[parts[0]] = int(parts[1])
            except ValueError:
                pass
    return out


def resolve_cgroup(pid: int):
    """Devolve ('v2', dir) ou ('v1', {controlador: dir}), ou (None, None)."""
    raw = _read(f"/proc/{pid}/cgroup")
    if raw is None:
        return None, None

    v1 = {}
    for line in raw.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        hid, controllers, path = parts
        if controllers == "":  # cgroup v2: "0::/caminho"
            d = os.path.join(CGROUP_ROOT, path.lstrip("/"))
            if os.path.isdir(d):
                return "v2", d
        else:
            for ctrl in controllers.split(","):
                if ctrl.startswith("name="):
                    continue
                d = os.path.join(CGROUP_ROOT, ctrl, path.lstrip("/"))
                if os.path.isdir(d):
                    v1[ctrl] = d
    if v1:
        return "v1", v1
    return None, None


def _collect_v2(d):
    out = dict(EMPTY)
    total = _read_int(os.path.join(d, "memory.current"))
    if total is not None:
        out["container_mem_mb"] = round(total / 1e6, 3)

    st = _kv(_read(os.path.join(d, "memory.stat")))
    if "anon" in st:
        out["container_mem_anon_mb"] = round(st["anon"] / 1e6, 3)
    if "file" in st:
        out["container_mem_file_mb"] = round(st["file"] / 1e6, 3)
    # Memória de kernel cobrada ao container. Na campanha de 24h foi o sinal
    # de envelhecimento mais limpo (tau=+1,00 em C2 e C3, plana nos controles),
    # mas só a tínhamos como resíduo total - anon - file. A decomposição abaixo
    # separa o que o kernel pode devolver sob pressão (slab_reclaimable:
    # dentries/inodes) do que não pode (slab_unreclaimable) — a diferença entre
    # "cache acumulado" e "vazamento".
    for key, col in [("kernel", "container_mem_kernel_mb"),
                     ("slab_reclaimable", "container_slab_reclaimable_mb"),
                     ("slab_unreclaimable", "container_slab_unreclaimable_mb"),
                     ("sock", "container_sock_mb"),
                     ("pagetables", "container_pagetables_mb")]:
        if key in st:
            out[col] = round(st[key] / 1e6, 3)

    cpu = _kv(_read(os.path.join(d, "cpu.stat")))
    if "usage_usec" in cpu:
        out["container_cpu_s"] = round(cpu["usage_usec"] / 1e6, 3)

    # io.stat: "8:0 rbytes=123 wbytes=456 rios=.. wios=.." por dispositivo
    raw = _read(os.path.join(d, "io.stat"))
    if raw:
        r = w = 0
        seen = False
        for line in raw.splitlines():
            for tok in line.split()[1:]:
                if "=" not in tok:
                    continue
                k, _, v = tok.partition("=")
                try:
                    v = int(v)
                except ValueError:
                    continue
                if k == "rbytes":
                    r += v
                    seen = True
                elif k == "wbytes":
                    w += v
                    seen = True
        if seen:
            out["container_io_read_mb"] = round(r / 1e6, 3)
            out["container_io_write_mb"] = round(w / 1e6, 3)
    return out


def _collect_v1(dirs):
    out = dict(EMPTY)
    mem = dirs.get("memory")
    if mem:
        total = _read_int(os.path.join(mem, "memory.usage_in_bytes"))
        if total is not None:
            out["container_mem_mb"] = round(total / 1e6, 3)
        st = _kv(_read(os.path.join(mem, "memory.stat")))
        if "rss" in st:
            out["container_mem_anon_mb"] = round(st["rss"] / 1e6, 3)
        if "cache" in st:
            out["container_mem_file_mb"] = round(st["cache"] / 1e6, 3)

    cpu = dirs.get("cpuacct") or dirs.get("cpu")
    if cpu:
        ns = _read_int(os.path.join(cpu, "cpuacct.usage"))
        if ns is not None:
            out["container_cpu_s"] = round(ns / 1e9, 3)

    blk = dirs.get("blkio")
    if blk:
        raw = _read(os.path.join(blk, "blkio.throttle.io_service_bytes"))
        if raw:
            r = w = 0
            seen = False
            for line in raw.splitlines():
                parts = line.split()
                if len(parts) == 3:
                    if parts[1] == "Read":
                        r += int(parts[2]); seen = True
                    elif parts[1] == "Write":
                        w += int(parts[2]); seen = True
            if seen:
                out["container_io_read_mb"] = round(r / 1e6, 3)
                out["container_io_write_mb"] = round(w / 1e6, 3)
    return out


def fetch(pid: int = None) -> dict:
    """Estatísticas do cgroup do processo Qdrant, ou EMPTY se indisponível."""
    try:
        if pid is None:
            import psutil
            pid = None
            for proc in psutil.process_iter(["name", "pid"]):
                if "qdrant" in (proc.info["name"] or "").lower():
                    pid = proc.info["pid"]
                    break
            if pid is None:
                return dict(EMPTY)
        kind, where = resolve_cgroup(pid)
        if kind == "v2":
            return _collect_v2(where)
        if kind == "v1":
            return _collect_v1(where)
        return dict(EMPTY)
    except Exception:
        return dict(EMPTY)


if __name__ == "__main__":
    import json
    import time

    import psutil
    pid = None
    for proc in psutil.process_iter(["name", "pid"]):
        if "qdrant" in (proc.info["name"] or "").lower():
            pid = proc.info["pid"]
            break
    if pid is None:
        print("processo qdrant nao encontrado no host.")
        print("Com Podman rootless ele deve aparecer; confira: podman ps")
        raise SystemExit(1)

    kind, where = resolve_cgroup(pid)
    print(f"qdrant pid : {pid}")
    print(f"cgroup     : {kind} -> {where if kind == 'v2' else list((where or {}).keys())}")
    a = fetch(pid)
    print(json.dumps(a, indent=2))
    print("\n--- 5s depois (mostra os deltas dos cumulativos) ---")
    time.sleep(5)
    b = fetch(pid)
    for k in FIELDS:
        if a[k] is not None and b[k] is not None and b[k] != a[k]:
            print(f"  {k}: {a[k]} -> {b[k]}   (delta {b[k] - a[k]:+.3f})")
