"""
Recursos do processo Qdrant e do host.

Reaproveita o leitor de cgroup do v6 (container_stats.py), que separa memória
anônima, page cache e memória de kernel/slab — foi nele que apareceu o único
sinal cumulativo da campanha de 72 h. Acrescenta RSS/threads/fds do processo
via psutil, uso do host e tamanho do storage em disco.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import psutil

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import container_stats  # noqa: E402  (módulo do v6, na raiz do repositório)

FIELDS = list(container_stats.FIELDS) + [
    "qdrant_pid", "qdrant_rss_mb", "qdrant_vms_mb", "qdrant_threads", "qdrant_open_files",
    # lidos de /proc/<pid> (Linux): iguais para Qdrant e Weaviate, com ou sem container
    "qdrant_mmaps", "qdrant_minflt", "qdrant_majflt", "qdrant_cpu_s",
    "host_cpu_pct", "host_mem_used_pct", "host_swap_used_mb", "host_load1",
    "storage_disk_mb", "client_rss_mb",
]


def find_pid(process_name: str = "qdrant"):
    for proc in psutil.process_iter(["name", "pid", "cmdline"]):
        name = (proc.info.get("name") or "").lower()
        if name == process_name or name.startswith(process_name):
            return proc.info["pid"]
    return None


def find_qdrant_pid():
    return find_pid("qdrant")


def proc_extra(pid: int) -> dict:
    """Mapeamentos de memória e page faults do processo, direto de /proc.
    Ler /proc/<pid>/maps é barato (não é o smaps); fora do Linux, nada."""
    out = {}
    try:
        with open(f"/proc/{pid}/maps") as f:
            out["qdrant_mmaps"] = sum(1 for _ in f)
    except OSError:
        pass
    try:
        with open(f"/proc/{pid}/stat") as f:
            # o nome do processo vem entre parênteses e pode ter espaços
            fields = f.read().rsplit(")", 1)[1].split()
        out["qdrant_minflt"] = int(fields[7])   # campo 10 de proc(5)
        out["qdrant_majflt"] = int(fields[9])   # campo 12 de proc(5)
    except (OSError, IndexError, ValueError):
        pass
    return out


def du_mb(path: str):
    if not path or not os.path.isdir(path):
        return None
    du = shutil.which("du")
    if du:
        try:
            res = subprocess.run([du, "-sb", path], capture_output=True, text=True, timeout=120)
            if res.returncode == 0:
                return round(int(res.stdout.split()[0]) / 1e6, 3)
        except Exception:
            pass
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass  # arquivo removido pelo otimizador durante a varredura
    return round(total / 1e6, 3)


def fetch(storage_dir: str = "", process_name: str = "qdrant") -> dict:
    """Recursos do servidor (qdrant ou weaviate). As colunas qdrant_* guardam
    os valores do processo servidor, qualquer que seja o motor."""
    out = {k: None for k in FIELDS}
    pid = find_pid(process_name)
    out["qdrant_pid"] = pid
    out.update(container_stats.fetch(pid) if pid else {})
    if pid:
        try:
            p = psutil.Process(pid)
            mi = p.memory_info()
            out["qdrant_rss_mb"] = round(mi.rss / 1e6, 3)
            out["qdrant_vms_mb"] = round(mi.vms / 1e6, 3)
            out["qdrant_threads"] = p.num_threads()
            try:
                out["qdrant_open_files"] = len(p.open_files())
            except Exception:
                pass
            ct = p.cpu_times()
            out["qdrant_cpu_s"] = round(ct.user + ct.system, 2)
            out.update(proc_extra(pid))
        except Exception:
            pass
    out["host_cpu_pct"] = psutil.cpu_percent(interval=None)
    vm = psutil.virtual_memory()
    out["host_mem_used_pct"] = vm.percent
    out["host_swap_used_mb"] = round(psutil.swap_memory().used / 1e6, 3)
    try:
        out["host_load1"] = os.getloadavg()[0]
    except OSError:
        pass
    out["storage_disk_mb"] = du_mb(storage_dir)
    out["client_rss_mb"] = round(psutil.Process().memory_info().rss / 1e6, 3)
    return out
