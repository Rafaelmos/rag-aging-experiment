"""
Estado interno do Qdrant visível sem modificar o servidor.

Duas fontes, ambas lidas por HTTP:

1. /telemetry?details_level=6 — por segmento: tipo (plain/indexed), vetores,
   vetores deletados, pontos adiados, bytes; por shard: otimizações
   (contagem, duração, log com nome e status de cada uma), fila de updates;
   e, no topo, estatísticas do alocador (jemalloc) e contadores de hardware.
2. /metrics (formato Prometheus) — threads, descritores de arquivo, mmaps,
   page faults, CPU do processo e otimizações em andamento.

CORREÇÃO EM RELAÇÃO AO v6: o coletor antigo lia `optimizations.fail_count`,
um campo que não existe na 1.19.1. As falhas agora vêm do `status` de cada
entrada do log de otimizações (done / cancelled / error / optimizing), contadas
por nome (indexing, merge, vacuum...). O log do Qdrant guarda só as entradas
mais recentes, então a contagem "nova desde a leitura anterior" usa os uuids
já vistos, não o tamanho do log.
"""
from __future__ import annotations

import json
import re
import urllib.request

SEGMENT_FIELDS = [
    "seg_total", "seg_plain", "seg_indexed", "seg_appendable",
    "seg_points", "seg_vectors", "seg_indexed_vectors", "seg_deleted_vectors",
    "seg_deferred_points", "seg_deleted_deferred_points",
    "seg_vectors_mb", "seg_ram_mb", "seg_disk_mb",
    "seg_max_points", "seg_min_points_nonempty", "seg_max_deleted_ratio",
    "seg_points_in_plain", "seg_points_in_indexed",
]
SHARD_FIELDS = [
    "shard_status", "shard_points", "shard_vectors", "shard_vectors_mb",
    "shard_total_optimized_points", "shard_update_queue_len", "shard_update_op_num",
    "opt_count_total", "opt_total_duration_s", "opt_avg_duration_ms", "opt_max_duration_ms",
    "opt_log_len", "opt_log_running",
    "opt_new_indexing", "opt_new_merge", "opt_new_vacuum", "opt_new_other",
    "opt_new_done", "opt_new_cancelled", "opt_new_error",
    "opt_new_duration_s",
]
MEMORY_FIELDS = [
    "jemalloc_active_mb", "jemalloc_allocated_mb", "jemalloc_metadata_mb",
    "jemalloc_resident_mb", "jemalloc_retained_mb",
]
HARDWARE_FIELDS = [
    "hw_cpu", "hw_vector_io_read_mb", "hw_vector_io_write_mb",
    "hw_payload_io_read_mb", "hw_payload_io_write_mb",
]
PROM_FIELDS = [
    "proc_threads", "proc_open_fds", "proc_open_mmaps",
    "proc_minor_page_faults", "proc_major_page_faults", "proc_cpu_cores_used",
    "running_optimizations", "update_queue_deferred_points",
]
FIELDS = SEGMENT_FIELDS + SHARD_FIELDS + MEMORY_FIELDS + HARDWARE_FIELDS + PROM_FIELDS


def _get_json(url, timeout):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


def _get_text(url, timeout):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _as_list(x):
    if x is None:
        return []
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        return list(x.values())
    return []


def _n(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def new_state() -> dict:
    return {"seen_opt_uuids": set()}


def fetch(host: str, port: int, collection: str, state: dict | None = None, timeout: float = 30.0) -> dict:
    out = {k: None for k in FIELDS}
    try:
        tel = _get_json(f"http://{host}:{port}/telemetry?details_level=6", timeout)["result"]
    except Exception as exc:  # telemetria não pode derrubar 5.000 iterações
        out["telemetry_error"] = str(exc)[:200]
        tel = None
    if tel is not None:
        try:
            _parse_telemetry(tel, collection, state, out)
        except Exception as exc:
            out["telemetry_error"] = f"parse: {exc}"[:200]
    try:
        _parse_prometheus(_get_text(f"http://{host}:{port}/metrics", timeout), collection, out)
    except Exception as exc:
        out["metrics_error"] = str(exc)[:200]
    return out


def _parse_telemetry(tel, collection, state, out):
    mb = lambda b: round(b / 1e6, 3)

    mem = tel.get("memory") or {}
    for key in ("active", "allocated", "metadata", "resident", "retained"):
        if f"{key}_bytes" in mem:
            out[f"jemalloc_{key}_mb"] = mb(_n(mem[f"{key}_bytes"]))

    hw = ((tel.get("hardware") or {}).get("collection_data") or {}).get(collection) or {}
    if hw:
        out["hw_cpu"] = _n(hw.get("cpu"))
        out["hw_vector_io_read_mb"] = mb(_n(hw.get("vector_io_read")))
        out["hw_vector_io_write_mb"] = mb(_n(hw.get("vector_io_write")))
        out["hw_payload_io_read_mb"] = mb(_n(hw.get("payload_io_read")))
        out["hw_payload_io_write_mb"] = mb(_n(hw.get("payload_io_write")))

    cols = tel.get("collections") or {}
    if isinstance(cols, dict) and "collections" in cols:
        cols = cols["collections"]
    target = next((c for c in _as_list(cols) if isinstance(c, dict) and c.get("id") == collection), None)
    if target is None:
        return

    seg = dict.fromkeys(SEGMENT_FIELDS, 0)
    seg["seg_min_points_nonempty"] = None
    seg["seg_max_deleted_ratio"] = 0.0
    shard_status = []
    opt_count = opt_total_us = 0
    opt_avg_us = opt_max_us = 0.0
    log_len = running = 0
    new = {k: 0 for k in ("indexing", "merge", "vacuum", "other", "done", "cancelled", "error")}
    new_dur = 0.0
    seen = state["seen_opt_uuids"] if state is not None else set()
    first_read = state is not None and not state.get("primed")

    for shard in _as_list(target.get("shards")):
        local = shard.get("local") if isinstance(shard, dict) else None
        if not isinstance(local, dict):
            continue
        shard_status.append(str(local.get("status")))
        out["shard_points"] = (out["shard_points"] or 0) + _n(local.get("num_points"))
        out["shard_vectors"] = (out["shard_vectors"] or 0) + _n(local.get("num_vectors"))
        out["shard_vectors_mb"] = round((out["shard_vectors_mb"] or 0) + _n(local.get("vectors_size_bytes")) / 1e6, 3)
        out["shard_total_optimized_points"] = (out["shard_total_optimized_points"] or 0) + _n(local.get("total_optimized_points"))
        q = local.get("update_queue") or {}
        out["shard_update_queue_len"] = (out["shard_update_queue_len"] or 0) + _n(q.get("length"))
        out["shard_update_op_num"] = (out["shard_update_op_num"] or 0) + _n(q.get("op_num"))

        opts = local.get("optimizations") or {}
        stats = opts.get("optimizations") or {}
        opt_count += _n(stats.get("count"))
        opt_total_us += _n(stats.get("total_duration_micros"))
        opt_avg_us = max(opt_avg_us, _n(stats.get("avg_duration_micros")))
        opt_max_us = max(opt_max_us, _n(stats.get("max_duration_micros")))
        for entry in _as_list(opts.get("log")):
            if not isinstance(entry, dict):
                continue
            log_len += 1
            status = str(entry.get("status", "")).lower()
            if status == "optimizing":
                running += 1
                continue  # ainda não terminou; será contada quando terminar
            uid = entry.get("uuid")
            if uid is None or uid in seen:
                continue
            seen.add(uid)
            if first_read:
                continue  # primeira leitura só marca o que já existia
            name = str(entry.get("name", "")).lower()
            new[name if name in ("indexing", "merge", "vacuum") else "other"] += 1
            new[status if status in ("done", "cancelled", "error") else "error"] += 1
            new_dur += _duration_s(entry.get("start_at"), entry.get("end_at"))

        for s in _as_list(local.get("segments")):
            info = s.get("info") if isinstance(s, dict) else None
            if not isinstance(info, dict):
                continue
            pts = _n(info.get("num_points"))
            vecs = _n(info.get("num_vectors"))
            dele = _n(info.get("num_deleted_vectors"))
            seg["seg_total"] += 1
            plain = str(info.get("segment_type", "")).lower() == "plain"
            seg["seg_plain" if plain else "seg_indexed"] += 1
            seg["seg_points_in_plain" if plain else "seg_points_in_indexed"] += pts
            seg["seg_appendable"] += 1 if info.get("is_appendable") else 0
            seg["seg_points"] += pts
            seg["seg_vectors"] += vecs
            seg["seg_indexed_vectors"] += _n(info.get("num_indexed_vectors"))
            seg["seg_deleted_vectors"] += dele
            seg["seg_deferred_points"] += _n(info.get("num_deferred_points"))
            seg["seg_deleted_deferred_points"] += _n(info.get("num_deleted_deferred_points"))
            seg["seg_vectors_mb"] += _n(info.get("vectors_size_bytes")) / 1e6
            seg["seg_ram_mb"] += _n(info.get("ram_usage_bytes")) / 1e6
            seg["seg_disk_mb"] += _n(info.get("disk_usage_bytes")) / 1e6
            seg["seg_max_points"] = max(seg["seg_max_points"], pts)
            if pts:
                cur = seg["seg_min_points_nonempty"]
                seg["seg_min_points_nonempty"] = pts if cur is None else min(cur, pts)
            if vecs + dele > 0:
                seg["seg_max_deleted_ratio"] = max(seg["seg_max_deleted_ratio"], dele / max(vecs, 1))

    for k in ("seg_vectors_mb", "seg_ram_mb", "seg_disk_mb"):
        seg[k] = round(seg[k], 3)
    seg["seg_max_deleted_ratio"] = round(seg["seg_max_deleted_ratio"], 5)
    out.update(seg)
    out["shard_status"] = "|".join(shard_status)
    out["opt_count_total"] = opt_count
    out["opt_total_duration_s"] = round(opt_total_us / 1e6, 3)
    out["opt_avg_duration_ms"] = round(opt_avg_us / 1000, 3)
    out["opt_max_duration_ms"] = round(opt_max_us / 1000, 3)
    out["opt_log_len"] = log_len
    out["opt_log_running"] = running
    if state is not None and not first_read:
        for k, v in new.items():
            out[f"opt_new_{k}"] = v
        out["opt_new_duration_s"] = round(new_dur, 3)
    if state is not None:
        state["primed"] = True


_TS = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z?")


def _ts(s):
    from datetime import datetime, timezone
    if not isinstance(s, str):
        return None
    m = _TS.match(s)
    if not m:
        return None
    frac = (m.group(2) or "0")[:6].ljust(6, "0")
    return datetime.fromisoformat(f"{m.group(1)}.{frac}").replace(tzinfo=timezone.utc)


def _duration_s(a, b):
    ta, tb = _ts(a), _ts(b)
    if ta is None or tb is None:
        return 0.0
    return max(0.0, (tb - ta).total_seconds())


_PROM_MAP = {
    "process_threads": "proc_threads",
    "process_open_fds": "proc_open_fds",
    "process_open_mmaps": "proc_open_mmaps",
    "process_minor_page_faults_total": "proc_minor_page_faults",
    "process_major_page_faults_total": "proc_major_page_faults",
    "cpu_cores_used": "proc_cpu_cores_used",
    "collection_running_optimizations": "running_optimizations",
    "collection_update_queue_deferred_points": "update_queue_deferred_points",
}


def _parse_prometheus(text, collection, out):
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if "{" in line:
            name, _, rest = line.partition("{")
            labels, _, value = rest.partition("}")
            if "id=" in labels and f'id="{collection}"' not in labels:
                continue
        else:
            name, _, value = line.partition(" ")
        value = value.strip()
        col = _PROM_MAP.get(name)
        if col is None:
            continue
        try:
            out[col] = float(value.split()[0])
        except ValueError:
            pass
