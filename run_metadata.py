"""
Captura de metadados da execução, gravados como JSON ao lado dos CSVs.

Motivação: com execuções de 24h em máquinas diferentes (Windows nativo vs.
Fedora/Podman), em datas diferentes e com parâmetros que mudaram entre
versões do pipeline, os CSVs sozinhos não dizem sob quais condições foram
produzidos. Sem esse registro é impossível defender reprodutibilidade — e
também é impossível saber, depois, se duas execuções são comparáveis.

Grava: cenário, duração, parâmetros relevantes do config, versão do Qdrant,
versões de bibliotecas, SO, CPU/RAM, e os caminhos dos CSVs de saída.
"""
import json
import os
import platform
import sys
import time
from datetime import datetime, timezone

import config


def _qdrant_version(client):
    try:
        info = client.info()
        return getattr(info, "version", None) or str(info)
    except Exception:
        try:
            import httpx
            r = httpx.get(f"http://{config.QDRANT_HOST}:{config.QDRANT_PORT}/", timeout=5)
            return r.json().get("version")
        except Exception:
            return None


def _package_versions():
    versions = {}
    for mod in ["qdrant_client", "sentence_transformers", "numpy", "psutil", "pypdf", "torch"]:
        try:
            m = __import__(mod)
            versions[mod] = getattr(m, "__version__", "unknown")
        except Exception:
            versions[mod] = None
    return versions


def _hardware():
    hw = {"platform": platform.platform(), "machine": platform.machine(),
          "processor": platform.processor(), "python": sys.version.split()[0]}
    try:
        import psutil
        hw["cpu_logical"] = psutil.cpu_count(logical=True)
        hw["cpu_physical"] = psutil.cpu_count(logical=False)
        hw["ram_total_gb"] = round(psutil.virtual_memory().total / 1e9, 2)
    except Exception:
        pass
    return hw


def collect(scenario: str, role: str, duration_seconds: float, client=None,
            extra: dict = None) -> dict:
    """role: 'workload' ou 'collector' — os dois processos gravam o seu."""
    meta = {
        "scenario": scenario,
        "role": role,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "started_at_epoch": time.time(),
        "duration_seconds_requested": duration_seconds,
        "qdrant": {
            "host": config.QDRANT_HOST,
            "port": config.QDRANT_PORT,
            "collection": config.COLLECTION_NAME,
            "version": _qdrant_version(client) if client is not None else None,
            "storage_dir": config.QDRANT_STORAGE_DIR,
        },
        "experiment_config": {
            "embedding_model": config.EMBEDDING_MODEL_NAME,
            "embedding_dim": config.EMBEDDING_DIM,
            "chunk_size_words": config.CHUNK_SIZE_WORDS,
            "chunk_overlap_words": config.CHUNK_OVERLAP_WORDS,
            "hnsw_indexing_threshold": config.FORCE_HNSW_INDEXING_THRESHOLD,
            "hnsw_full_scan_threshold": config.FORCE_HNSW_FULL_SCAN_THRESHOLD,
            "optimizer_deleted_threshold": config.OPTIMIZER_DELETED_THRESHOLD,
            "optimizer_vacuum_min_vector_number": config.OPTIMIZER_VACUUM_MIN_VECTOR_NUMBER,
            "sentinel_fraction": config.SENTINEL_FRACTION,
            "reservoir_fraction": config.RESERVOIR_FRACTION,
            "partition_random_seed": config.PARTITION_RANDOM_SEED,
            "churn_random_seed": config.CHURN_RANDOM_SEED,
            "churn_docs_per_cycle": config.CHURN_DOCS_PER_CYCLE,
            "churn_burst_pattern": config.CHURN_BURST_PATTERN,
            "cycle_interval_seconds": config.CYCLE_INTERVAL_SECONDS,
            "query_batch_size": config.QUERY_BATCH_SIZE,
            "recall_k": config.RECALL_K,
            "recall_query_count": config.RECALL_QUERY_COUNT,
            "collector_poll_interval_seconds": config.COLLECTOR_POLL_INTERVAL_SECONDS,
        },
        "environment": _hardware(),
        "packages": _package_versions(),
    }
    if extra:
        meta.update(extra)
    return meta


def write(meta: dict, out_dir: str = None) -> str:
    out_dir = out_dir or config.RUN_METADATA_DIR
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.fromtimestamp(meta["started_at_epoch"]).strftime("%Y%m%d-%H%M%S")
    path = os.path.join(out_dir, f"{meta['scenario']}_{meta['role']}_{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    return path


def finalize(path: str, **fields):
    """Acrescenta campos de encerramento (fim real, ciclos executados, etc.)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        meta.update(fields)
        meta["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, ensure_ascii=False)
    except Exception as e:  # metadados nunca devem derrubar uma execução de 24h
        print(f"[run_metadata] aviso: não consegui finalizar '{path}': {e}")
