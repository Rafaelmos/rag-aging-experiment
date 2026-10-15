"""
Fixed analysis/evaluation harness for the Qdrant software-aging AutoResearch.

IMPORTANT:
- This file is part of the fixed evaluation environment.
- The research agent must NOT modify this file during the campaign.
- Raw experimental data are read-only.
- No new Qdrant experiment is executed.
- The primary evidence is data/run_72h/.
- Other runs under data/ are supporting evidence.

The harness discovers available datasets and metrics, executes reproducible
statistical, temporal, control-comparison, difference-in-differences,
phase, robustness, workload-adjusted, replication, cross-metric, and
falsification analyses, generates figures and a 21-section final report,
writes machine-readable artifacts, and returns a structured summary for
the AutoResearch agent.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import os
import random
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    HAS_MATPLOTLIB = True
except Exception:
    HAS_MATPLOTLIB = False

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
PRIMARY_DIR = DATA_DIR / "run_72h"
ANALYSIS_DIR = ROOT / "analysis"

SUPPORTED_EXTENSIONS = {
    ".csv",
    ".json",
    ".jsonl",
    ".tsv",
}

# Columns that commonly represent elapsed time or timestamps.
ELAPSED_TIME_COLUMNS = (
    "elapsed_s",
    "elapsed_sec",
    "elapsed_seconds",
    "elapsed_ms",
    "elapsed_min",
    "elapsed_minutes",
    "elapsed_h",
    "elapsed_hours",
    "elapsed",
    "time_s",
    "time_sec",
    "time_seconds",
    "uptime_s",
    "uptime_sec",
    "uptime_seconds",
    "seconds",
)

TIMESTAMP_COLUMNS = (
    "timestamp",
    "ts",
    "time",
    "datetime",
    "date",
    "created_at",
    "recorded_at",
)

TIME_COLUMNS = set(ELAPSED_TIME_COLUMNS) | set(TIMESTAMP_COLUMNS)

# Columns that commonly identify experimental conditions.
SCENARIO_COLUMNS = (
    "scenario",
    "condition",
    "run_type",
    "type",
    "mode",
    "arm",
    "group",
    "treatment",
    "workload_type",
)

RUN_COLUMNS = (
    "run",
    "run_id",
    "run_name",
    "experiment",
    "experiment_id",
    "session_id",
    "trial_id",
)

# Comprehensive data-driven metric patterns mapped to categories and domains.
METRIC_PATTERNS: dict[str, list[str]] = {
    # Resource metrics
    "memory": [
        "memory",
        "rss",
        "ram",
        "resident",
        "heap",
        "vms",
        "mem_mb",
        "mem_mib",
        "mem_gb",
        "mem_bytes",
    ],
    "cpu": [
        "cpu",
        "processor",
        "system_load",
        "load_avg",
    ],
    "swap": [
        "swap",
    ],
    "disk": [
        "disk",
        "storage",
        "file_size",
        "db_size",
        "collection_bytes",
    ],
    "io": [
        "io_read",
        "io_write",
        "disk_read",
        "disk_write",
        "iops",
        "read_bytes",
        "write_bytes",
    ],
    "threads": [
        "thread",
        "process_count",
        "num_threads",
        "open_files",
        "fd_count",
    ],
    "segments": [
        "segment_count",
        "segments",
        "num_segments",
    ],
    # Performance metrics
    "latency": [
        "latency",
        "response_time",
        "response_ms",
        "duration_ms",
        "search_time",
        "query_time",
        "query_ms",
        "p50",
        "p90",
        "p95",
        "p99",
    ],
    "ingest_latency": [
        "insert_time",
        "insert_latency",
        "ingest_time",
        "ingest_latency",
        "upsert_time",
        "upsert_latency",
        "update_time",
        "update_latency",
        "delete_time",
        "delete_latency",
    ],
    "throughput": [
        "throughput",
        "qps",
        "queries_per_second",
        "ops_per_second",
        "rps",
        "requests_per_second",
    ],
    # RAG Quality metrics
    "recall": [
        "recall",
    ],
    "precision": [
        "precision",
    ],
    "mrr": [
        "mrr",
        "mean_reciprocal_rank",
    ],
    "ndcg": [
        "ndcg",
    ],
    "hit_rate": [
        "hit_rate",
        "hit_ratio",
        "hit_at",
    ],
    # Workload & State metrics (confounders)
    "documents": [
        "document_count",
        "documents",
        "num_documents",
        "doc_count",
        "total_docs",
    ],
    "vectors": [
        "vector_count",
        "vectors",
        "num_vectors",
        "points_count",
        "num_points",
        "collection_size",
        "indexed_vectors",
    ],
    "queries": [
        "query_count",
        "queries",
        "total_queries",
        "num_queries",
    ],
    "churn_ops": [
        "insert_count",
        "update_count",
        "delete_count",
        "upsert_count",
        "churn_rate",
        "churn_count",
        "batch_size",
        "mutations",
    ],
}

METRIC_DOMAINS: dict[str, str] = {
    "memory": "resource",
    "cpu": "resource",
    "swap": "resource",
    "disk": "resource",
    "io": "resource",
    "threads": "resource",
    "segments": "resource",
    "latency": "performance",
    "ingest_latency": "performance",
    "throughput": "performance",
    "recall": "rag_quality",
    "precision": "rag_quality",
    "mrr": "rag_quality",
    "ndcg": "rag_quality",
    "hit_rate": "rag_quality",
    "documents": "workload_state",
    "vectors": "workload_state",
    "queries": "workload_state",
    "churn_ops": "workload_state",
}

# Expected degradation direction when software aging occurs:
# "up" means higher values indicate worse resource usage or slower response.
# "down" means lower values indicate worse throughput or lower retrieval quality.
DEGRADATION_DIRECTION: dict[str, str] = {
    "memory": "up",
    "cpu": "up",
    "swap": "up",
    "disk": "up",
    "io": "up",
    "threads": "up",
    "segments": "up",
    "latency": "up",
    "ingest_latency": "up",
    "throughput": "down",
    "recall": "down",
    "precision": "down",
    "mrr": "down",
    "ndcg": "down",
    "hit_rate": "down",
}

SCENARIO_ALIASES = {
    "aging": "aging",
    "churn": "aging",
    "degradation": "aging",
    "treatment": "aging",
    "experimental": "aging",
    "experiment": "aging",
    "stress": "aging",
    "leak": "aging",
    "mutation": "aging",
    "control": "control",
    "baseline": "control",
    "reference": "control",
    "static": "control",
    "readonly": "control",
    "read_only": "control",
    "no_churn": "control",
}

VALID_PROFILES = {
    "full",
    "primary_only",
    "temporal_only",
    "control_vs_aging",
    "difference_in_differences",
    "phase_analysis",
    "workload_adjusted",
    "robustness",
    "replication",
    "cross_metric",
    "shorter_runs",
    "falsification",
    "synthesis",
}

ANALYSIS_VERSION = "qdrant-aging-autoresearch-v2"
BOOTSTRAP_ITERATIONS = 200
RANDOM_SEED = 42


@dataclass
class Dataset:
    path: Path
    rows: list[dict[str, Any]]
    columns: list[str]
    relative_path: str
    priority: str
    run_id: str
    scenario: str | None
    time_column: str | None = None
    elapsed_seconds: list[float | None] = field(default_factory=list)
    duration_seconds: float | None = None
    duration_hours: float | None = None
    is_split_subdataset: bool = False


# ============================================================
# 1. INFRASTRUCTURE, DISCOVERY, NORMALIZATION & DATA AUDIT
# ============================================================


def ensure_dirs() -> None:
    directories = [
        ANALYSIS_DIR,
        ANALYSIS_DIR / "audit",
        ANALYSIS_DIR / "descriptive",
        ANALYSIS_DIR / "descriptive" / "distributions",
        ANALYSIS_DIR / "temporal",
        ANALYSIS_DIR / "comparisons",
        ANALYSIS_DIR / "robustness",
        ANALYSIS_DIR / "evidence",
        ANALYSIS_DIR / "figures",
        ANALYSIS_DIR / "figures" / "metric_vs_time",
        ANALYSIS_DIR / "figures" / "control_vs_aging",
        ANALYSIS_DIR / "figures" / "phase_comparisons",
        ANALYSIS_DIR / "figures" / "correlations",
        ANALYSIS_DIR / "figures" / "distributions",
        ANALYSIS_DIR / "figures" / "robustness",
        ANALYSIS_DIR / "research_log",
    ]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)


def normalize_name(value: str) -> str:
    value = str(value).strip().lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_")


def infer_scenario(value: Any) -> str | None:
    if value is None:
        return None
    text = normalize_name(str(value))
    if not text:
        return None
    tokens = set(text.split("_"))
    # Check exact token matches first to avoid partial collisions
    if "no_churn" in text or "read_only" in text or "readonly" in text:
        return "control"
    for alias, canonical in SCENARIO_ALIASES.items():
        if alias in tokens or alias in text:
            return canonical
    return text or None


def infer_run_id(path: Path) -> str:
    try:
        relative = path.relative_to(DATA_DIR)
        parts = relative.parts
        if len(parts) > 1:
            if parts[0] == "run_72h" and len(parts) > 2:
                return f"run_72h/{parts[1]}"
            return parts[0]
    except ValueError:
        pass
    return path.stem


def read_csv(path: Path) -> list[dict[str, Any]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        return [dict(row) for row in reader]


def read_json(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [
            item if isinstance(item, dict) else {"value": item}
            for item in data
        ]
    if isinstance(data, dict):
        # Support common wrapper keys like {"data": [...]} or {"rows": [...]} or {"records": [...]}
        for key in ("records", "rows", "data", "measurements", "samples", "items"):
            if key in data and isinstance(data[key], list) and data[key]:
                if all(isinstance(x, dict) for x in data[key]):
                    return list(data[key])
        # Support columnar dict of equal-length lists: {"elapsed_s": [...], "rss": [...]}
        if data and all(isinstance(v, list) for v in data.values()):
            lengths = {len(v) for v in data.values()}
            if len(lengths) == 1 and next(iter(lengths)) > 0:
                n = next(iter(lengths))
                keys = list(data.keys())
                return [{k: data[k][i] for k in keys} for i in range(n)]
            return [data]
        return [data]
    return [{"value": data}]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            value = json.loads(line)
            if isinstance(value, dict):
                rows.append(value)
            else:
                rows.append({"value": value})
    return rows


def read_dataset(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        return read_csv(path)
    if suffix == ".json":
        return read_json(path)
    if suffix == ".jsonl":
        return read_jsonl(path)
    raise ValueError(f"Unsupported dataset format: {path}")


def discover_files() -> list[Path]:
    if not DATA_DIR.exists():
        raise RuntimeError(f"Data directory does not exist: {DATA_DIR}")
    files = []
    for path in DATA_DIR.rglob("*"):
        if not path.is_file():
            continue
        if path.name.startswith("."):
            continue
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        files.append(path)
    return sorted(files)


def numeric(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        val = float(value)
        return val if math.isfinite(val) else None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "null", "none", "na", "n/a", ""}:
        return None
    # Avoid parsing ISO date strings as numbers
    if re.match(r"^\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}", text):
        return None
    text_clean = text.replace(",", ".")
    match = re.fullmatch(
        r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(?:\s*(?:ms|s|sec|mb|mib|gb|%|qps))?",
        text_clean,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    num_match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text_clean)
    if not num_match:
        return None
    try:
        val = float(num_match.group())
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def parse_timestamp_seconds(value: Any) -> float | None:
    if value is None:
        return None
    num = numeric(value)
    if num is not None:
        return num
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
    ):
        try:
            parsed = dt.datetime.strptime(text, fmt).replace(tzinfo=dt.timezone.utc)
            return parsed.timestamp()
        except ValueError:
            continue
    return None


def detect_time_column(columns: list[str], rows: list[dict[str, Any]]) -> str | None:
    normalized = {normalize_name(col): col for col in columns}
    for candidate in ELAPSED_TIME_COLUMNS:
        if candidate in normalized:
            col = normalized[candidate]
            valid = sum(numeric(r.get(col)) is not None for r in rows)
            if valid >= 3:
                return col
    for candidate in TIMESTAMP_COLUMNS:
        if candidate in normalized:
            col = normalized[candidate]
            valid = sum(parse_timestamp_seconds(r.get(col)) is not None for r in rows)
            if valid >= 3:
                return col
    for col in columns:
        name = normalize_name(col)
        if (
            "elapsed" in name
            or "uptime" in name
            or name.endswith("_seconds")
            or name.endswith("_sec")
            or name.endswith("_s")
            or "timestamp" in name
        ):
            valid = sum(parse_timestamp_seconds(r.get(col)) is not None for r in rows)
            if valid >= 3:
                return col
    return None


def extract_elapsed_seconds(
    rows: list[dict[str, Any]], time_col: str | None
) -> list[float | None]:
    if not rows or time_col is None:
        return [None] * len(rows)
    norm_col = normalize_name(time_col)
    raw_vals: list[float | None] = []
    is_iso_or_epoch = False
    for r in rows:
        v_num = numeric(r.get(time_col))
        if v_num is not None:
            raw_vals.append(v_num)
        else:
            v_ts = parse_timestamp_seconds(r.get(time_col))
            if v_ts is not None:
                is_iso_or_epoch = True
            raw_vals.append(v_ts)

    valid_vals = [v for v in raw_vals if v is not None]
    if not valid_vals:
        return [None] * len(rows)

    # Convert units to seconds if needed
    scale = 1.0
    if norm_col.endswith("_ms") or "millis" in norm_col:
        scale = 1.0 / 1000.0
    elif norm_col.endswith("_min") or norm_col.endswith("_minutes"):
        scale = 60.0
    elif norm_col.endswith("_h") or norm_col.endswith("_hours"):
        scale = 3600.0

    scaled = [v * scale if v is not None else None for v in raw_vals]
    valid_scaled = [v for v in scaled if v is not None]
    min_val = min(valid_scaled)

    # If values look like epoch timestamps (> 1e8) or came from ISO timestamps, normalize to start at 0
    if is_iso_or_epoch or min_val > 1e8:
        return [v - min_val if v is not None else None for v in scaled]
    return scaled


def sort_rows_by_time(
    rows: list[dict[str, Any]], elapsed: list[float | None]
) -> tuple[list[dict[str, Any]], list[float | None]]:
    valid_pairs = [
        (i, t) for i, t in enumerate(elapsed) if t is not None
    ]
    if len(valid_pairs) < 2:
        return rows, elapsed
    # Check if already non-decreasing
    is_sorted = all(
        valid_pairs[i][1] <= valid_pairs[i + 1][1]
        for i in range(len(valid_pairs) - 1)
    )
    if is_sorted:
        return rows, elapsed
    indexed = list(enumerate(zip(rows, elapsed)))
    indexed.sort(
        key=lambda item: (
            item[1][1] is None,
            item[1][1] if item[1][1] is not None else 0.0,
            item[0],
        )
    )
    sorted_rows = [item[1][0] for item in indexed]
    sorted_elapsed = [item[1][1] for item in indexed]
    return sorted_rows, sorted_elapsed


def split_rows_by_group(
    rows: list[dict[str, Any]],
    columns: list[str],
    default_run_id: str,
    default_scenario: str | None,
) -> list[tuple[str, str | None, list[dict[str, Any]], bool]]:
    """
    If a file contains multiple runs or multiple scenarios (e.g. both control
    and aging in the same CSV), split into coherent (run_id, scenario) slices
    so control and aging are never mixed together.
    """
    if not rows:
        return []
    norm_to_col = {normalize_name(c): c for c in columns}
    run_col = next((norm_to_col[c] for c in RUN_COLUMNS if c in norm_to_col), None)
    scen_col = next((norm_to_col[c] for c in SCENARIO_COLUMNS if c in norm_to_col), None)

    groups: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
    for row in rows:
        r_id = default_run_id
        if run_col and row.get(run_col) not in (None, ""):
            r_id = str(row.get(run_col)).strip()
        scen = default_scenario
        if scen_col and row.get(scen_col) not in (None, ""):
            inferred = infer_scenario(row.get(scen_col))
            if inferred:
                scen = inferred
        groups.setdefault((r_id, scen), []).append(row)

    is_split = len(groups) > 1
    result = []
    for (r_id, scen), group_rows in groups.items():
        if len(group_rows) >= 3 or not is_split:
            result.append((r_id, scen, group_rows, is_split))
    return result


def discover_datasets() -> list[Dataset]:
    datasets: list[Dataset] = []
    for path in discover_files():
        try:
            raw_rows = read_dataset(path)
        except Exception as exc:
            print(f"[WARN] Could not read {path}: {exc}")
            continue
        if not raw_rows:
            continue

        all_cols: list[str] = []
        seen_cols: set[str] = set()
        for r in raw_rows[:50]:
            if isinstance(r, dict):
                for k in r.keys():
                    if k not in seen_cols:
                        seen_cols.add(k)
                        all_cols.append(k)
        if not all_cols:
            continue

        base_rel = str(path.relative_to(ROOT))
        priority = (
            "primary"
            if PRIMARY_DIR in path.parents or path.parent == PRIMARY_DIR
            else "supporting"
        )
        default_run_id = infer_run_id(path)
        default_scenario = infer_scenario(path.stem)
        if default_scenario not in {"aging", "control"}:
            default_scenario = infer_scenario( str(path.relative_to(DATA_DIR)) )

        slices = split_rows_by_group(
            raw_rows, all_cols, default_run_id, default_scenario
        )
        for r_id, scen, slice_rows, is_split in slices:
            time_col = detect_time_column(all_cols, slice_rows)
            elapsed = extract_elapsed_seconds(slice_rows, time_col)
            sorted_rows, sorted_elapsed = sort_rows_by_time(slice_rows, elapsed)
            valid_t = [t for t in sorted_elapsed if t is not None]
            dur_s = (max(valid_t) - min(valid_t)) if len(valid_t) >= 2 else None
            dur_h = (dur_s / 3600.0) if dur_s is not None else None
            rel_id = (
                f"{base_rel}#{r_id}:{scen or 'unknown'}"
                if is_split
                else base_rel
            )
            datasets.append(
                Dataset(
                    path=path,
                    rows=sorted_rows,
                    columns=all_cols,
                    relative_path=rel_id,
                    priority=priority,
                    run_id=r_id,
                    scenario=scen,
                    time_column=time_col,
                    elapsed_seconds=sorted_elapsed,
                    duration_seconds=dur_s,
                    duration_hours=dur_h,
                    is_split_subdataset=is_split,
                )
            )
    return datasets


def classify_metric(column: str) -> tuple[str, str, str]:
    """
    Returns (category, domain, degradation_direction) for a given column name.
    """
    norm = normalize_name(column)
    # Match specific categories first (e.g. ingest_latency before general latency)
    ordered_categories = [
        "ingest_latency",
        "latency",
        "throughput",
        "memory",
        "cpu",
        "swap",
        "disk",
        "io",
        "threads",
        "segments",
        "recall",
        "precision",
        "mrr",
        "ndcg",
        "hit_rate",
        "documents",
        "vectors",
        "queries",
        "churn_ops",
    ]
    for category in ordered_categories:
        patterns = METRIC_PATTERNS[category]
        if any(pat in norm for pat in patterns):
            domain = METRIC_DOMAINS.get(category, "other")
            deg_dir = DEGRADATION_DIRECTION.get(category, "none")
            return category, domain, deg_dir
    return "other", "other", "none"


def is_identifier_or_time_column(column: str, time_column: str | None) -> bool:
    if column == time_column:
        return True
    norm = normalize_name(column)
    if norm in {normalize_name(c) for c in TIME_COLUMNS}:
        return True
    if norm in {normalize_name(c) for c in SCENARIO_COLUMNS}:
        return True
    if norm in {normalize_name(c) for c in RUN_COLUMNS}:
        return True
    if norm in {"id", "index", "step", "iteration", "epoch", "seed"}:
        return True
    return False


def numeric_columns(dataset: Dataset) -> dict[str, list[float]]:
    result: dict[str, list[float]] = {}
    for column in dataset.columns:
        if is_identifier_or_time_column(column, dataset.time_column):
            continue
        values = []
        for row in dataset.rows:
            val = numeric(row.get(column))
            if val is not None:
                values.append(val)
        if len(values) >= 3:
            result[column] = values
    return result


def detect_metrics(dataset: Dataset) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for column in dataset.columns:
        if is_identifier_or_time_column(column, dataset.time_column):
            continue
        category, _, _ = classify_metric(column)
        if category != "other":
            result.setdefault(category, []).append(column)
    return result


def write_csv(
    path: Path,
    rows: Iterable[dict[str, Any]],
    fieldnames: list[str] | None = None,
) -> None:
    rows = list(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        if fieldnames:
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
        else:
            path.write_text("", encoding="utf-8")
        return
    if fieldnames is None:
        fieldnames = []
        seen = set()
        for r in rows:
            for k in r.keys():
                if k not in seen:
                    seen.add(k)
                    fieldnames.append(k)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def audit_datasets(datasets: list[Dataset]) -> dict[str, Any]:
    inventory = []
    missing = []
    anomalies = []

    for dataset in datasets:
        num_map = numeric_columns(dataset)
        valid_t = [t for t in dataset.elapsed_seconds if t is not None]

        # Check time-series sampling intervals, duplicates, and gaps
        duplicate_timestamps = 0
        timestamp_gaps = 0
        median_interval_s = None
        sampling_drift_ratio = None
        if len(valid_t) >= 3:
            diffs = [
                valid_t[i + 1] - valid_t[i]
                for i in range(len(valid_t) - 1)
            ]
            duplicate_timestamps = sum(1 for d in diffs if abs(d) <= 1e-9)
            pos_diffs = [d for d in diffs if d > 1e-9]
            if pos_diffs:
                median_interval_s = statistics.median(pos_diffs)
                if median_interval_s > 0:
                    timestamp_gaps = sum(
                        1 for d in pos_diffs if d > 3.0 * median_interval_s
                    )
                    early_diffs = pos_diffs[: max(1, len(pos_diffs) // 3)]
                    late_diffs = pos_diffs[-max(1, len(pos_diffs) // 3) :]
                    if early_diffs and late_diffs:
                        m_early = statistics.median(early_diffs)
                        m_late = statistics.median(late_diffs)
                        if m_early > 0:
                            sampling_drift_ratio = round(m_late / m_early, 4)

        # Check impossible or suspicious values per metric
        impossible_count = 0
        for col, vals in num_map.items():
            cat, dom, _ = classify_metric(col)
            if dom in {"resource", "performance", "workload_state"}:
                neg = sum(1 for v in vals if v < 0)
                impossible_count += neg
            elif dom == "rag_quality":
                out_bounds = sum(1 for v in vals if v < -1e-6 or v > 1.000001)
                # Allow 0..100 percentage scale if max > 1.05
                if max(vals) <= 1.05:
                    impossible_count += out_bounds
                else:
                    impossible_count += sum(1 for v in vals if v < 0 or v > 100.0001)

        # Completeness check for 72h priority runs
        is_truncated = False
        if dataset.priority == "primary" and dataset.duration_hours is not None:
            if dataset.duration_hours < 48.0:
                is_truncated = True

        detected_cats = detect_metrics(dataset)
        inventory.append(
            {
                "path": dataset.relative_path,
                "priority": dataset.priority,
                "run_id": dataset.run_id,
                "scenario": dataset.scenario or "unknown",
                "rows": len(dataset.rows),
                "columns": len(dataset.columns),
                "time_column": dataset.time_column,
                "duration_seconds": (
                    round(dataset.duration_seconds, 2)
                    if dataset.duration_seconds is not None
                    else None
                ),
                "duration_hours": (
                    round(dataset.duration_hours, 4)
                    if dataset.duration_hours is not None
                    else None
                ),
                "numeric_columns": len(num_map),
                "median_sampling_interval_s": (
                    round(median_interval_s, 4)
                    if median_interval_s is not None
                    else None
                ),
                "duplicate_timestamps": duplicate_timestamps,
                "timestamp_gaps": timestamp_gaps,
                "sampling_drift_ratio": sampling_drift_ratio,
                "impossible_values": impossible_count,
                "is_truncated_primary": is_truncated,
                "metric_categories": ";".join(sorted(detected_cats.keys())),
            }
        )

        if duplicate_timestamps > 0 or timestamp_gaps > 0 or impossible_count > 0 or is_truncated:
            anomalies.append(
                {
                    "path": dataset.relative_path,
                    "duplicate_timestamps": duplicate_timestamps,
                    "timestamp_gaps": timestamp_gaps,
                    "impossible_values": impossible_count,
                    "is_truncated_primary": is_truncated,
                }
            )

        for column in dataset.columns:
            total = len(dataset.rows)
            present = sum(
                row.get(column) not in (None, "") for row in dataset.rows
            )
            cat, dom, _ = classify_metric(column)
            missing.append(
                {
                    "path": dataset.relative_path,
                    "column": column,
                    "category": cat,
                    "domain": dom,
                    "total_rows": total,
                    "present": present,
                    "missing": total - present,
                    "missing_fraction": (
                        round((total - present) / total, 6) if total else None
                    ),
                }
            )

    write_csv(ANALYSIS_DIR / "audit" / "dataset_inventory.csv", inventory)
    write_csv(ANALYSIS_DIR / "audit" / "missing_values.csv", missing)

    schema = {
        "analysis_version": ANALYSIS_VERSION,
        "dataset_count": len(datasets),
        "primary_72h_count": sum(d.priority == "primary" for d in datasets),
        "supporting_count": sum(d.priority == "supporting" for d in datasets),
        "anomalies_detected": anomalies,
        "datasets": inventory,
    }
    (ANALYSIS_DIR / "audit" / "schema_summary.json").write_text(
        json.dumps(schema, indent=2),
        encoding="utf-8",
    )

    quality_lines = [
        "# Data Quality & Schema Audit",
        "",
        f"- **Analysis Version**: `{ANALYSIS_VERSION}`",
        f"- **Total Datasets/Slices Discovered**: {len(datasets)}",
        f"- **Primary (72h) Datasets**: {sum(d.priority == 'primary' for d in datasets)}",
        f"- **Supporting Datasets**: {sum(d.priority == 'supporting' for d in datasets)}",
        "",
        "## Dataset Inventory",
        "",
    ]
    for item in inventory:
        quality_lines.append(
            f"- `{item['path']}`: {item['rows']} rows, {item['columns']} cols, "
            f"priority=`{item['priority']}`, run=`{item['run_id']}`, "
            f"scenario=`{item['scenario']}`, duration_h=`{item['duration_hours']}`, "
            f"median_dt_s=`{item['median_sampling_interval_s']}`, "
            f"gaps={item['timestamp_gaps']}, dup_ts={item['duplicate_timestamps']}, "
            f"impossible={item['impossible_values']}"
        )

    if anomalies:
        quality_lines.extend(["", "## Audit Warnings & Anomalies", ""])
        for anom in anomalies:
            quality_lines.append(
                f"- `{anom['path']}`: duplicate_ts={anom['duplicate_timestamps']}, "
                f"gaps={anom['timestamp_gaps']}, impossible_vals={anom['impossible_values']}, "
                f"truncated_72h={anom['is_truncated_primary']}"
            )
    else:
        quality_lines.extend(
            ["", "## Audit Warnings & Anomalies", "", "- No critical schema or timestamp anomalies detected."]
        )

    quality_lines.extend(
        [
            "",
            "This audit is strictly descriptive and read-only. Raw experimental data were not modified.",
        ]
    )
    (ANALYSIS_DIR / "audit" / "data_quality.md").write_text(
        "\n".join(quality_lines),
        encoding="utf-8",
    )

    return {
        "dataset_count": len(datasets),
        "inventory": inventory,
        "missing": missing,
        "anomalies": anomalies,
    }


# ============================================================
# 2. STATISTICAL & ROBUSTNESS PRIMITIVES (PURE PYTHON)
# ============================================================


def mean(values: list[float]) -> float | None:
    return statistics.mean(values) if values else None


def median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def stdev(values: list[float]) -> float | None:
    return statistics.stdev(values) if len(values) >= 2 else None


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    idx = (len(s) - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return s[lo]
    frac = idx - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def iqr(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    q75 = percentile(values, 0.75)
    q25 = percentile(values, 0.25)
    if q75 is None or q25 is None:
        return None
    return q75 - q25


def mad(values: list[float]) -> float | None:
    if not values:
        return None
    med = statistics.median(values)
    devs = [abs(v - med) for v in values]
    return statistics.median(devs)


def normal_two_sided_p(z: float) -> float:
    """Two-sided p-value from standard normal approximation using math.erfc."""
    if not math.isfinite(z):
        return 1.0
    return float(max(0.0, min(1.0, math.erfc(abs(z) / math.sqrt(2.0)))))


def rank_data(values: list[float]) -> list[float]:
    """Average ranks for ties (1-indexed)."""
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j + 2) / 2.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def lag1_autocorrelation(values: list[float]) -> float:
    """Lag-1 autocorrelation to account for non-independent time-series observations."""
    if len(values) < 4:
        return 0.0
    m = statistics.mean(values)
    denom = sum((v - m) ** 2 for v in values)
    if denom <= 0:
        return 0.0
    num = sum((values[i] - m) * (values[i + 1] - m) for i in range(len(values) - 1))
    r1 = num / denom
    return max(-0.99, min(0.99, r1))


def effective_sample_size(n: int, r1: float) -> float:
    """Bayley-Hammersley effective sample size under AR(1) autocorrelation."""
    if n <= 3:
        return float(n)
    if r1 <= 0:
        return float(n)
    factor = (1.0 - r1) / (1.0 + r1)
    return max(3.0, min(float(n), n * factor))


def linear_regression(x: list[float], y: list[float]) -> dict[str, float | None]:
    pairs = [
        (a, b)
        for a, b in zip(x, y)
        if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
    ]
    n = len(pairs)
    if n < 3:
        return {
            "n": n,
            "n_eff": float(n),
            "slope": None,
            "slope_per_hour": None,
            "intercept": None,
            "r": None,
            "r_squared": None,
            "se_slope": None,
            "ci95_low": None,
            "ci95_high": None,
            "p_value_raw": None,
            "p_value_autocorr_adj": None,
            "lag1_autocorr": None,
        }

    xs = [p[0] for p in pairs]
    ys = [p[1] for p in pairs]
    mx = statistics.mean(xs)
    my = statistics.mean(ys)
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    if sxx <= 0:
        return {
            "n": n,
            "n_eff": float(n),
            "slope": None,
            "slope_per_hour": None,
            "intercept": None,
            "r": None,
            "r_squared": None,
            "se_slope": None,
            "ci95_low": None,
            "ci95_high": None,
            "p_value_raw": None,
            "p_value_autocorr_adj": None,
            "lag1_autocorr": None,
        }

    sxy = sum((a - mx) * (b - my) for a, b in pairs)
    slope = sxy / sxx
    intercept = my - slope * mx

    if syy <= 0:
        r = 0.0
        r_sq = 0.0
    else:
        r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
        r_sq = r * r

    residuals = [b - (intercept + slope * a) for a, b in pairs]
    rss_err = sum(e * e for e in residuals)
    r1 = lag1_autocorrelation(residuals)
    n_eff = effective_sample_size(n, r1)

    dof_raw = max(1, n - 2)
    dof_eff = max(1.0, n_eff - 2.0)

    mse_raw = rss_err / dof_raw
    se_raw = math.sqrt(max(0.0, mse_raw / sxx))
    # Inflate SE when positive autocorrelation reduces effective sample size
    se_adj = se_raw * math.sqrt(max(1.0, dof_raw / dof_eff))

    if se_raw > 0:
        t_raw = slope / se_raw
        p_raw = normal_two_sided_p(t_raw)
    else:
        p_raw = 0.0 if abs(slope) > 0 else 1.0

    if se_adj > 0:
        t_adj = slope / se_adj
        p_adj = normal_two_sided_p(t_adj)
    else:
        p_adj = 0.0 if abs(slope) > 0 else 1.0

    ci_low = slope - 1.96 * se_adj
    ci_high = slope + 1.96 * se_adj

    return {
        "n": n,
        "n_eff": round(n_eff, 2),
        "slope": slope,
        "slope_per_hour": slope * 3600.0,
        "intercept": intercept,
        "r": r,
        "r_squared": r_sq,
        "se_slope": se_adj,
        "ci95_low": ci_low,
        "ci95_high": ci_high,
        "p_value_raw": p_raw,
        "p_value_autocorr_adj": p_adj,
        "lag1_autocorr": r1,
    }


def spearman_correlation(x: list[float], y: list[float]) -> tuple[float | None, float | None]:
    pairs = [
        (a, b)
        for a, b in zip(x, y)
        if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
    ]
    n = len(pairs)
    if n < 3:
        return None, None
    rx = rank_data([p[0] for p in pairs])
    ry = rank_data([p[1] for p in pairs])
    reg = linear_regression(rx, ry)
    rho = reg["r"]
    if rho is None:
        return None, None
    if abs(rho) >= 1.0:
        return rho, 0.0
    t_stat = rho * math.sqrt((n - 2) / max(1e-12, 1.0 - rho * rho))
    return rho, normal_two_sided_p(t_stat)


def kendall_tau(x: list[float], y: list[float], max_points: int = 400) -> tuple[float | None, float | None]:
    pairs = [
        (a, b)
        for a, b in zip(x, y)
        if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
    ]
    n = len(pairs)
    if n < 3:
        return None, None
    if n > max_points:
        step = n / max_points
        pairs = [pairs[int(i * step)] for i in range(max_points)]
        n = len(pairs)

    concordant = 0
    discordant = 0
    ties_x = 0
    ties_y = 0
    for i in range(n - 1):
        xi, yi = pairs[i]
        for j in range(i + 1, n):
            dx = pairs[j][0] - xi
            dy = pairs[j][1] - yi
            if dx == 0 and dy == 0:
                continue
            elif dx == 0:
                ties_x += 1
            elif dy == 0:
                ties_y += 1
            elif (dx > 0 and dy > 0) or (dx < 0 and dy < 0):
                concordant += 1
            else:
                discordant += 1

    denom = math.sqrt(
        (concordant + discordant + ties_x) * (concordant + discordant + ties_y)
    )
    if denom <= 0:
        return 0.0, 1.0
    tau = (concordant - discordant) / denom
    var_s = n * (n - 1) * (2 * n + 5) / 18.0
    z = (concordant - discordant) / math.sqrt(max(1.0, var_s))
    return tau, normal_two_sided_p(z)


def theil_sen_slope(x: list[float], y: list[float], max_points: int = 250) -> float | None:
    """Robust non-parametric median slope estimator (Theil-Sen)."""
    pairs = [
        (a, b)
        for a, b in zip(x, y)
        if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
    ]
    n = len(pairs)
    if n < 3:
        return None
    if n > max_points:
        step = n / max_points
        pairs = [pairs[int(i * step)] for i in range(max_points)]
        n = len(pairs)
    slopes = []
    for i in range(n - 1):
        xi, yi = pairs[i]
        for j in range(i + 1, n):
            dx = pairs[j][0] - xi
            if abs(dx) > 1e-12:
                slopes.append((pairs[j][1] - yi) / dx)
    return statistics.median(slopes) if slopes else None


def welch_t_test(a: list[float], b: list[float]) -> tuple[float | None, float | None]:
    """Welch's two-sample t-test (unequal variances), returning (t_stat, p_value)."""
    if len(a) < 2 or len(b) < 2:
        return None, None
    ma, mb = statistics.mean(a), statistics.mean(b)
    va, vb = statistics.variance(a), statistics.variance(b)
    se = math.sqrt(va / len(a) + vb / len(b))
    if se <= 0:
        return (0.0, 1.0) if ma == mb else (math.copysign(math.inf, ma - mb), 0.0)
    t_stat = (ma - mb) / se
    return t_stat, normal_two_sided_p(t_stat)


def mann_whitney_u(a: list[float], b: list[float], max_points: int = 500) -> tuple[float | None, float | None, float | None]:
    """
    Mann-Whitney U test and Cliff's delta effect size:
    Returns (u_stat, p_value, cliffs_delta) for sample a vs sample b.
    """
    if not a or not b:
        return None, None, None
    sa = a if len(a) <= max_points else [a[int(i * len(a) / max_points)] for i in range(max_points)]
    sb = b if len(b) <= max_points else [b[int(i * len(b) / max_points)] for i in range(max_points)]
    na, nb = len(sa), len(sb)
    greater = 0
    less = 0
    ties = 0
    for va in sa:
        for vb in sb:
            if va > vb:
                greater += 1
            elif va < vb:
                less += 1
            else:
                ties += 1
    u_stat = greater + 0.5 * ties
    cliffs_d = (greater - less) / float(na * nb)
    mean_u = na * nb / 2.0
    std_u = math.sqrt(na * nb * (na + nb + 1) / 12.0)
    if std_u <= 0:
        return u_stat, 1.0, cliffs_d
    z = (u_stat - mean_u) / std_u
    return u_stat, normal_two_sided_p(z), cliffs_d


def cohens_d(a: list[float], b: list[float]) -> tuple[float | None, float | None]:
    """Returns (cohens_d, hedges_g) for sample a minus sample b."""
    if len(a) < 2 or len(b) < 2:
        return None, None
    na, nb = len(a), len(b)
    va, vb = statistics.variance(a), statistics.variance(b)
    pooled_var = ((na - 1) * va + (nb - 1) * vb) / max(1, na + nb - 2)
    if pooled_var <= 0:
        return 0.0, 0.0
    d = (statistics.mean(a) - statistics.mean(b)) / math.sqrt(pooled_var)
    # Hedges' g small-sample correction
    df = na + nb - 2
    j = 1.0 - (3.0 / (4.0 * df - 1.0)) if df > 1 else 1.0
    return d, d * j


def block_bootstrap_ci(
    values: list[float],
    stat_fn: Any = statistics.mean,
    n_boot: int = BOOTSTRAP_ITERATIONS,
    seed: int = RANDOM_SEED,
) -> tuple[float | None, float | None, float | None]:
    """Moving-block bootstrap 95% confidence interval preserving local temporal dependence."""
    n = len(values)
    if n < 3:
        est = stat_fn(values) if values else None
        return est, None, None
    est = stat_fn(values)
    rng = random.Random(seed)
    block_len = max(1, min(n // 3, int(round(n ** (1.0 / 3.0)))))
    n_blocks = math.ceil(n / block_len)
    boot_stats = []
    for _ in range(n_boot):
        sample: list[float] = []
        for _ in range(n_blocks):
            start = rng.randint(0, max(0, n - block_len))
            sample.extend(values[start : start + block_len])
        sample = sample[:n]
        boot_stats.append(stat_fn(sample))
    boot_stats.sort()
    lo = percentile(boot_stats, 0.025)
    hi = percentile(boot_stats, 0.975)
    return est, lo, hi


def filter_outliers_iqr(
    pairs: list[tuple[float, float]], multiplier: float = 1.5
) -> list[tuple[float, float]]:
    if len(pairs) < 4:
        return pairs
    ys = [p[1] for p in pairs]
    q25 = percentile(ys, 0.25)
    q75 = percentile(ys, 0.75)
    if q25 is None or q75 is None:
        return pairs
    spread = q75 - q25
    if spread <= 0:
        return pairs
    lo = q25 - multiplier * spread
    hi = q75 + multiplier * spread
    filtered = [p for p in pairs if lo <= p[1] <= hi]
    return filtered if len(filtered) >= 3 else pairs


# ============================================================
# 3. DESCRIPTIVE, TEMPORAL, PHASE, CHANGE-POINT & CORRELATIONS
# ============================================================


def descriptive_statistics(datasets: list[Dataset]) -> list[dict[str, Any]]:
    rows = []
    dist_rows = []
    for dataset in datasets:
        metrics = numeric_columns(dataset)
        for column, values in metrics.items():
            cat, dom, deg_dir = classify_metric(column)
            m_val = mean(values)
            med_val = median(values)
            q25 = percentile(values, 0.25)
            q75 = percentile(values, 0.75)
            rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": column,
                    "category": cat,
                    "domain": dom,
                    "expected_aging_direction": deg_dir,
                    "n": len(values),
                    "mean": m_val,
                    "median": med_val,
                    "std": stdev(values),
                    "iqr": (q75 - q25) if (q75 is not None and q25 is not None) else None,
                    "mad": mad(values),
                    "min": min(values),
                    "p10": percentile(values, 0.10),
                    "p25": q25,
                    "p50": percentile(values, 0.50),
                    "p75": q75,
                    "p90": percentile(values, 0.90),
                    "p95": percentile(values, 0.95),
                    "p99": percentile(values, 0.99),
                    "max": max(values),
                }
            )
            dist_rows.append(
                {
                    "path": dataset.relative_path,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": column,
                    "category": cat,
                    "p05": percentile(values, 0.05),
                    "p10": percentile(values, 0.10),
                    "p25": q25,
                    "p50": med_val,
                    "p75": q75,
                    "p90": percentile(values, 0.90),
                    "p95": percentile(values, 0.95),
                    "p99": percentile(values, 0.99),
                }
            )

    write_csv(ANALYSIS_DIR / "descriptive" / "summary_statistics.csv", rows)
    write_csv(
        ANALYSIS_DIR / "descriptive" / "distributions" / "quantiles.csv",
        dist_rows,
    )
    return rows


def detect_change_point(
    x: list[float], y: list[float]
) -> dict[str, Any]:
    """
    Detects structural change points via CUSUM / two-regime shift search
    and evaluates whether the change is gradual, step-like, or transient/recovering.
    """
    n = len(y)
    if n < 9:
        return {
            "change_point_index": None,
            "change_point_time_s": None,
            "change_point_fraction": None,
            "pre_mean": None,
            "post_mean": None,
            "mean_shift": None,
            "cusum_stat": None,
            "piecewise_r2_gain": None,
            "recovered_after_peak": False,
            "regime_pattern": "insufficient_points",
        }

    overall_mean = statistics.mean(y)
    overall_std = statistics.stdev(y) if n >= 2 else 0.0
    if overall_std <= 1e-12:
        return {
            "change_point_index": None,
            "change_point_time_s": None,
            "change_point_fraction": None,
            "pre_mean": overall_mean,
            "post_mean": overall_mean,
            "mean_shift": 0.0,
            "cusum_stat": 0.0,
            "piecewise_r2_gain": 0.0,
            "recovered_after_peak": False,
            "regime_pattern": "constant",
        }

    # CUSUM statistic and two-mean SSE minimization (excluding 15% edges)
    margin = max(2, n // 7)
    best_idx = margin
    total_sst = sum((v - overall_mean) ** 2 for v in y)
    best_sse = total_sst

    # Downsample candidate indices if series is very long
    candidate_indices = range(margin, n - margin)
    if len(candidate_indices) > 120:
        step = max(1, len(candidate_indices) // 120)
        candidate_indices = range(margin, n - margin, step)

    for idx in candidate_indices:
        left = y[:idx]
        right = y[idx:]
        m_left = statistics.mean(left)
        m_right = statistics.mean(right)
        sse = sum((v - m_left) ** 2 for v in left) + sum(
            (v - m_right) ** 2 for v in right
        )
        if sse < best_sse:
            best_sse = sse
            best_idx = idx

    pre_y = y[:best_idx]
    post_y = y[best_idx:]
    pre_mean = statistics.mean(pre_y)
    post_mean = statistics.mean(post_y)
    shift = post_mean - pre_mean

    # Compare linear regression R² vs step-function R²
    lin_reg = linear_regression(x, y)
    lin_r2 = lin_reg["r_squared"] or 0.0
    step_r2 = max(0.0, 1.0 - (best_sse / total_sst)) if total_sst > 0 else 0.0
    r2_gain = step_r2 - lin_r2

    # Check if the series recovers in the last 20% after an earlier peak/trough
    third = max(2, n // 3)
    early_m = statistics.mean(y[:third])
    mid_m = statistics.mean(y[third : 2 * third])
    late_m = statistics.mean(y[2 * third :])
    mid_excursion = abs(mid_m - early_m)
    late_excursion = abs(late_m - early_m)
    recovered = (
        mid_excursion > 0.75 * overall_std
        and late_excursion < 0.5 * mid_excursion
    )

    if recovered:
        pattern = "transient_with_recovery"
    elif step_r2 > 0.35 and r2_gain > 0.12:
        pattern = "step_change"
    elif lin_r2 >= 0.25:
        pattern = "gradual_trend"
    else:
        pattern = "stationary_or_noisy"

    return {
        "change_point_index": best_idx,
        "change_point_time_s": x[best_idx],
        "change_point_fraction": round(best_idx / float(n), 4),
        "pre_mean": pre_mean,
        "post_mean": post_mean,
        "mean_shift": shift,
        "cusum_stat": abs(shift) / overall_std,
        "piecewise_r2_gain": r2_gain,
        "recovered_after_peak": recovered,
        "regime_pattern": pattern,
    }


def classify_trend_shape(
    early_mean: float | None,
    mid_mean: float | None,
    late_mean: float | None,
    early_slope: float | None,
    late_slope: float | None,
    overall_slope: float | None,
    spearman_rho: float | None,
    cp_info: dict[str, Any],
) -> str:
    if overall_slope is None or early_mean is None or mid_mean is None or late_mean is None:
        return "unknown"
    if cp_info.get("recovered_after_peak"):
        return "transient_recovering"
    if cp_info.get("regime_pattern") == "step_change":
        return "step_like"

    d1 = mid_mean - early_mean
    d2 = late_mean - mid_mean
    total_d = late_mean - early_mean

    # Warm-up only: large shift from early to middle, then flat/reversing from middle to late
    if abs(d1) > 0 and abs(d2) < 0.20 * abs(d1):
        return "warmup_stabilized"

    if spearman_rho is not None and abs(spearman_rho) < 0.15:
        return "stable"

    if (d1 > 0 and d2 > 0) or (d1 < 0 and d2 < 0):
        if abs(d2) > 1.5 * abs(d1):
            return "accelerating_monotonic"
        if abs(d2) < 0.67 * abs(d1):
            return "decelerating_monotonic"
        return "gradual_monotonic"

    if abs(total_d) > 0:
        return "non_linear_mixed"
    return "stable"


def classify_direction(
    slope: float | None,
    percentage_change: float | None,
    p_value_adj: float | None = None,
) -> str:
    if slope is None:
        return "unknown"
    threshold = 0.5 if percentage_change is not None else 0.0
    if slope > 0 and (percentage_change is None or percentage_change > threshold):
        return "increasing"
    if slope < 0 and (percentage_change is None or percentage_change < -threshold):
        return "decreasing"
    return "stable"


def temporal_And_phase_analysis(
    datasets: list[Dataset],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    temporal_rows: list[dict[str, Any]] = []
    phase_rows: list[dict[str, Any]] = []
    cp_rows: list[dict[str, Any]] = []

    for dataset in datasets:
        if dataset.time_column is None:
            continue
        metrics = numeric_columns(dataset)
        for metric in metrics.keys():
            pairs: list[tuple[float, float]] = []
            for t, row in zip(dataset.elapsed_seconds, dataset.rows):
                y_val = numeric(row.get(metric))
                if t is not None and y_val is not None:
                    pairs.append((t, y_val))
            if len(pairs) < 3:
                continue

            x = [p[0] for p in pairs]
            y = [p[1] for p in pairs]
            n = len(y)
            cat, dom, deg_dir = classify_metric(metric)

            reg = linear_regression(x, y)
            rho, sp_p = spearman_correlation(x, y)
            tau, kt_p = kendall_tau(x, y)
            ts_slope = theil_sen_slope(x, y)

            # 10% early vs 10% late (kept for compatibility + precision)
            edge_n = max(1, n // 10)
            early_10 = y[:edge_n]
            late_10 = y[-edge_n:]
            early_mean = mean(early_10)
            late_mean = mean(late_10)
            early_med = median(early_10)
            late_med = median(late_10)

            change = (
                late_mean - early_mean
                if early_mean is not None and late_mean is not None
                else None
            )
            pct_change = (
                100.0 * change / abs(early_mean)
                if early_mean not in (None, 0.0) and change is not None
                else None
            )

            # 3-phase split: early (0-33%), middle (33-67%), late (67-100%)
            t1 = max(1, n // 3)
            t2 = max(t1 + 1, (2 * n) // 3)
            p_early_x, p_early_y = x[:t1], y[:t1]
            p_mid_x, p_mid_y = x[t1:t2], y[t1:t2]
            p_late_x, p_late_y = x[t2:], y[t2:]

            reg_early = linear_regression(p_early_x, p_early_y)
            reg_mid = linear_regression(p_mid_x, p_mid_y)
            reg_late = linear_regression(p_late_x, p_late_y)

            m_early3 = mean(p_early_y)
            m_mid3 = mean(p_mid_y)
            m_late3 = mean(p_late_y)

            cp_info = detect_change_point(x, y)
            shape = classify_trend_shape(
                m_early3,
                m_mid3,
                m_late3,
                reg_early["slope"],
                reg_late["slope"],
                reg["slope"],
                rho,
                cp_info,
            )

            direction = classify_direction(
                reg["slope"], pct_change, reg["p_value_autocorr_adj"]
            )

            # Rolling window variability ratio (late rolling std vs early rolling std)
            win = max(3, n // 10)
            rolling_stds = [
                statistics.stdev(y[i : i + win])
                for i in range(0, max(1, n - win + 1), max(1, win // 2))
                if len(y[i : i + win]) >= 2
            ]
            rolling_var_ratio = None
            if len(rolling_stds) >= 2 and rolling_stds[0] > 0:
                rolling_var_ratio = rolling_stds[-1] / rolling_stds[0]

            temporal_rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "time_column": dataset.time_column,
                    "metric": metric,
                    "category": cat,
                    "domain": dom,
                    "expected_aging_direction": deg_dir,
                    "n": reg["n"],
                    "n_eff": reg["n_eff"],
                    "duration_hours": (
                        round((x[-1] - x[0]) / 3600.0, 4) if len(x) >= 2 else None
                    ),
                    "slope_per_time_unit": reg["slope"],
                    "slope_per_hour": reg["slope_per_hour"],
                    "slope_ci95_low": reg["ci95_low"],
                    "slope_ci95_high": reg["ci95_high"],
                    "theil_sen_slope_per_s": ts_slope,
                    "theil_sen_slope_per_hour": (
                        ts_slope * 3600.0 if ts_slope is not None else None
                    ),
                    "r": reg["r"],
                    "r_squared": reg["r_squared"],
                    "p_value_raw": reg["p_value_raw"],
                    "p_value_autocorr_adj": reg["p_value_autocorr_adj"],
                    "lag1_autocorr": reg["lag1_autocorr"],
                    "spearman_rho": rho,
                    "spearman_p": sp_p,
                    "kendall_tau": tau,
                    "kendall_p": kt_p,
                    "early_mean": early_mean,
                    "late_mean": late_mean,
                    "early_median": early_med,
                    "late_median": late_med,
                    "late_minus_early": change,
                    "percentage_change": pct_change,
                    "direction": direction,
                    "trend_shape": shape,
                    "rolling_std_ratio_late_vs_early": rolling_var_ratio,
                }
            )

            _, welch_early_late_p = welch_t_test(p_late_y, p_early_y)
            _, mwu_early_late_p, cliffs_early_late = mann_whitney_u(p_late_y, p_early_y)
            d_early_late, g_early_late = cohens_d(p_late_y, p_early_y)

            phase_rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": metric,
                    "category": cat,
                    "early_n": len(p_early_y),
                    "middle_n": len(p_mid_y),
                    "late_n": len(p_late_y),
                    "early_mean": m_early3,
                    "middle_mean": m_mid3,
                    "late_mean": m_late3,
                    "early_median": median(p_early_y),
                    "middle_median": median(p_mid_y),
                    "late_median": median(p_late_y),
                    "early_p95": percentile(p_early_y, 0.95),
                    "middle_p95": percentile(p_mid_y, 0.95),
                    "late_p95": percentile(p_late_y, 0.95),
                    "early_std": stdev(p_early_y),
                    "middle_std": stdev(p_mid_y),
                    "late_std": stdev(p_late_y),
                    "early_slope_per_h": reg_early["slope_per_hour"],
                    "middle_slope_per_h": reg_mid["slope_per_hour"],
                    "late_slope_per_h": reg_late["slope_per_hour"],
                    "middle_minus_early": (
                        m_mid3 - m_early3
                        if m_mid3 is not None and m_early3 is not None
                        else None
                    ),
                    "late_minus_middle": (
                        m_late3 - m_mid3
                        if m_late3 is not None and m_mid3 is not None
                        else None
                    ),
                    "late_minus_early_phase": (
                        m_late3 - m_early3
                        if m_late3 is not None and m_early3 is not None
                        else None
                    ),
                    "cohens_d_late_vs_early": d_early_late,
                    "hedges_g_late_vs_early": g_early_late,
                    "cliffs_delta_late_vs_early": cliffs_early_late,
                    "welch_p_late_vs_early": welch_early_late_p,
                    "mwu_p_late_vs_early": mwu_early_late_p,
                    "trend_shape": shape,
                }
            )

            cp_rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": metric,
                    "category": cat,
                    **cp_info,
                }
            )

    write_csv(ANALYSIS_DIR / "temporal" / "trends.csv", temporal_rows)
    write_csv(ANALYSIS_DIR / "temporal" / "slopes.csv", temporal_rows)
    write_csv(ANALYSIS_DIR / "temporal" / "phases.csv", phase_rows)
    write_csv(ANALYSIS_DIR / "temporal" / "change_points.csv", cp_rows)
    return temporal_rows, phase_rows, cp_rows


def cross_metric_correlations(datasets: list[Dataset]) -> list[dict[str, Any]]:
    corr_rows: list[dict[str, Any]] = []
    for dataset in datasets:
        metrics = list(numeric_columns(dataset).keys())
        if len(metrics) < 2:
            continue
        for i in range(len(metrics)):
            for j in range(i + 1, len(metrics)):
                m1, m2 = metrics[i], metrics[j]
                c1, d1, _ = classify_metric(m1)
                c2, d2, _ = classify_metric(m2)
                pairs = []
                for row in dataset.rows:
                    v1 = numeric(row.get(m1))
                    v2 = numeric(row.get(m2))
                    if v1 is not None and v2 is not None:
                        pairs.append((v1, v2))
                if len(pairs) < 4:
                    continue
                xs = [p[0] for p in pairs]
                ys = [p[1] for p in pairs]
                reg = linear_regression(xs, ys)
                rho, sp_p = spearman_correlation(xs, ys)
                tau, kt_p = kendall_tau(xs, ys)
                corr_rows.append(
                    {
                        "path": dataset.relative_path,
                        "priority": dataset.priority,
                        "run_id": dataset.run_id,
                        "scenario": dataset.scenario or "unknown",
                        "metric_x": m1,
                        "category_x": c1,
                        "domain_x": d1,
                        "metric_y": m2,
                        "category_y": c2,
                        "domain_y": d2,
                        "n": len(pairs),
                        "pearson_r": reg["r"],
                        "pearson_p": reg["p_value_raw"],
                        "spearman_rho": rho,
                        "spearman_p": sp_p,
                        "kendall_tau": tau,
                        "kendall_p": kt_p,
                    }
                )
    write_csv(ANALYSIS_DIR / "temporal" / "correlations.csv", corr_rows)
    return corr_rows


# ============================================================
# 4. CONTROL VS AGING, EFFECT SIZES & DIFFERENCE-IN-DIFFERENCES
# ============================================================


def control_vs_aging_analysis(
    datasets: list[Dataset],
    temporal_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    comparison_rows: list[dict[str, Any]] = []
    effect_rows: list[dict[str, Any]] = []
    did_rows: list[dict[str, Any]] = []

    # Index temporal rows by (path, metric)
    temp_by_key = {(r["path"], r["metric"]): r for r in temporal_rows}

    # Group datasets by priority so primary (72h) aging is compared against primary control first
    aging_ds = [d for d in datasets if d.scenario == "aging"]
    control_ds = [d for d in datasets if d.scenario == "control"]

    for a_ds in aging_ds:
        # Prefer matching control from same priority and run_id; fall back to same priority
        matching_controls = [
            c for c in control_ds if c.priority == a_ds.priority and c.run_id == a_ds.run_id
        ]
        if not matching_controls:
            matching_controls = [c for c in control_ds if c.priority == a_ds.priority]
        if not matching_controls:
            matching_controls = control_ds

        a_metrics = numeric_columns(a_ds)
        for c_ds in matching_controls:
            c_metrics = numeric_columns(c_ds)
            shared_metrics = [m for m in a_metrics.keys() if m in c_metrics]
            for metric in shared_metrics:
                cat, dom, deg_dir = classify_metric(metric)
                a_vals = a_metrics[metric]
                c_vals = c_metrics[metric]
                if len(a_vals) < 3 or len(c_vals) < 3:
                    continue

                a_temp = temp_by_key.get((a_ds.relative_path, metric), {})
                c_temp = temp_by_key.get((c_ds.relative_path, metric), {})

                a_third = max(1, len(a_vals) // 3)
                c_third = max(1, len(c_vals) // 3)

                a_early, a_late = a_vals[:a_third], a_vals[-a_third:]
                c_early, c_late = c_vals[:c_third], c_vals[-c_third:]

                a_early_m, a_late_m = mean(a_early), mean(a_late)
                c_early_m, c_late_m = mean(c_early), mean(c_late)

                a_delta = (
                    a_late_m - a_early_m
                    if a_late_m is not None and a_early_m is not None
                    else None
                )
                c_delta = (
                    c_late_m - c_early_m
                    if c_late_m is not None and c_early_m is not None
                    else None
                )

                a_slope_h = a_temp.get("slope_per_hour")
                c_slope_h = c_temp.get("slope_per_hour")
                slope_diff_h = (
                    a_slope_h - c_slope_h
                    if a_slope_h is not None and c_slope_h is not None
                    else None
                )

                # Late-phase distribution comparison between aging and control
                t_stat, welch_p = welch_t_test(a_late, c_late)
                u_stat, mwu_p, cliffs_d = mann_whitney_u(a_late, c_late)
                d_val, g_val = cohens_d(a_late, c_late)

                abs_diff_late = (
                    a_late_m - c_late_m
                    if a_late_m is not None and c_late_m is not None
                    else None
                )
                pct_diff_late = (
                    100.0 * abs_diff_late / abs(c_late_m)
                    if abs_diff_late is not None and c_late_m not in (None, 0.0)
                    else None
                )

                # Determine whether aging degrades stronger than control
                stronger_in_aging = False
                if deg_dir == "up":
                    if slope_diff_h is not None and slope_diff_h > 0:
                        stronger_in_aging = True
                elif deg_dir == "down":
                    if slope_diff_h is not None and slope_diff_h < 0:
                        stronger_in_aging = True

                # Check if control also shows similar degradation
                control_also_degrades = False
                if deg_dir == "up" and c_slope_h is not None and a_slope_h is not None:
                    if c_slope_h > 0 and a_slope_h > 0 and c_slope_h >= 0.70 * a_slope_h:
                        control_also_degrades = True
                elif deg_dir == "down" and c_slope_h is not None and a_slope_h is not None:
                    if c_slope_h < 0 and a_slope_h < 0 and abs(c_slope_h) >= 0.70 * abs(a_slope_h):
                        control_also_degrades = True

                comparison_rows.append(
                    {
                        "priority": a_ds.priority,
                        "aging_path": a_ds.relative_path,
                        "control_path": c_ds.relative_path,
                        "aging_run_id": a_ds.run_id,
                        "control_run_id": c_ds.run_id,
                        "metric": metric,
                        "category": cat,
                        "domain": dom,
                        "expected_aging_direction": deg_dir,
                        "aging_early_mean": a_early_m,
                        "aging_late_mean": a_late_m,
                        "control_early_mean": c_early_m,
                        "control_late_mean": c_late_m,
                        "aging_p95": percentile(a_vals, 0.95),
                        "control_p95": percentile(c_vals, 0.95),
                        "aging_slope_per_hour": a_slope_h,
                        "control_slope_per_hour": c_slope_h,
                        "slope_diff_per_hour": slope_diff_h,
                        "late_abs_diff": abs_diff_late,
                        "late_pct_diff": pct_diff_late,
                        "degradation_stronger_in_aging": stronger_in_aging,
                        "control_also_degrades": control_also_degrades,
                    }
                )

                # Practical relevance: |Cohen's d| >= 0.5 or |pct_diff_late| >= 5%
                practically_relevant = (
                    (d_val is not None and abs(d_val) >= 0.5)
                    or (pct_diff_late is not None and abs(pct_diff_late) >= 5.0)
                )

                effect_rows.append(
                    {
                        "priority": a_ds.priority,
                        "aging_path": a_ds.relative_path,
                        "control_path": c_ds.relative_path,
                        "metric": metric,
                        "category": cat,
                        "late_abs_diff": abs_diff_late,
                        "late_pct_diff": pct_diff_late,
                        "cohens_d": d_val,
                        "hedges_g": g_val,
                        "cliffs_delta": cliffs_d,
                        "welch_t": t_stat,
                        "welch_p": welch_p,
                        "mann_whitney_u": u_stat,
                        "mann_whitney_p": mwu_p,
                        "practically_relevant": practically_relevant,
                    }
                )

                # Difference-in-Differences: (aging_late - aging_early) - (control_late - control_early)
                # Validate baseline comparability and duration comparability before trusting DiD
                baseline_gap_pct = (
                    100.0 * abs(a_early_m - c_early_m) / max(1e-9, abs(c_early_m))
                    if a_early_m is not None and c_early_m not in (None, 0.0)
                    else 0.0
                )
                dur_ratio = 1.0
                if a_ds.duration_seconds and c_ds.duration_seconds and c_ds.duration_seconds > 0:
                    dur_ratio = a_ds.duration_seconds / c_ds.duration_seconds
                assumptions_met = (baseline_gap_pct <= 50.0) and (0.5 <= dur_ratio <= 2.0)

                did_est = (
                    a_delta - c_delta
                    if a_delta is not None and c_delta is not None
                    else None
                )
                did_pct = (
                    100.0 * did_est / abs(c_early_m)
                    if did_est is not None and c_early_m not in (None, 0.0)
                    else None
                )

                # Bootstrap CI for DiD
                did_ci_low, did_ci_high = None, None
                if did_est is not None:
                    rng = random.Random(RANDOM_SEED)
                    boot_dids = []
                    for _ in range(BOOTSTRAP_ITERATIONS):
                        ba_e = [a_early[rng.randint(0, len(a_early) - 1)] for _ in range(len(a_early))]
                        ba_l = [a_late[rng.randint(0, len(a_late) - 1)] for _ in range(len(a_late))]
                        bc_e = [c_early[rng.randint(0, len(c_early) - 1)] for _ in range(len(c_early))]
                        bc_l = [c_late[rng.randint(0, len(c_late) - 1)] for _ in range(len(c_late))]
                        boot_dids.append(
                            (statistics.mean(ba_l) - statistics.mean(ba_e))
                            - (statistics.mean(bc_l) - statistics.mean(bc_e))
                        )
                    boot_dids.sort()
                    did_ci_low = percentile(boot_dids, 0.025)
                    did_ci_high = percentile(boot_dids, 0.975)

                did_significant = (
                    did_ci_low is not None
                    and did_ci_high is not None
                    and ((did_ci_low > 0 and did_ci_high > 0) or (did_ci_low < 0 and did_ci_high < 0))
                )

                did_rows.append(
                    {
                        "priority": a_ds.priority,
                        "aging_path": a_ds.relative_path,
                        "control_path": c_ds.relative_path,
                        "metric": metric,
                        "category": cat,
                        "assumptions_met": assumptions_met,
                        "baseline_gap_pct": round(baseline_gap_pct, 2),
                        "duration_ratio": round(dur_ratio, 3),
                        "aging_late_minus_early": a_delta,
                        "control_late_minus_early": c_delta,
                        "did_estimate": did_est,
                        "did_percentage": did_pct,
                        "did_ci95_low": did_ci_low,
                        "did_ci95_high": did_ci_high,
                        "did_ci95_excludes_zero": did_significant,
                    }
                )

    write_csv(ANALYSIS_DIR / "comparisons" / "aging_vs_control.csv", comparison_rows)
    write_csv(ANALYSIS_DIR / "comparisons" / "effect_sizes.csv", effect_rows)
    write_csv(ANALYSIS_DIR / "comparisons" / "difference_in_differences.csv", did_rows)
    return comparison_rows, effect_rows, did_rows


# ============================================================
# 5. WORKLOAD CONFOUNDING & ALTERNATIVE EXPLANATIONS
# ============================================================


def workload_adjusted_analysis(datasets: list[Dataset]) -> list[dict[str, Any]]:
    """
    Tests whether observed temporal trends are explained by workload or state
    growth (e.g., vector_count, document_count, query_count, churn_ops) by
    comparing `metric ~ elapsed_time` against `metric ~ elapsed_time + workload`
    via Frisch-Waugh-Lovell residualization.
    """
    rows: list[dict[str, Any]] = []

    for dataset in datasets:
        if dataset.time_column is None:
            continue
        metrics_map = numeric_columns(dataset)
        workload_cols = [
            col
            for col in metrics_map.keys()
            if classify_metric(col)[1] == "workload_state"
        ]
        target_cols = [
            col
            for col in metrics_map.keys()
            if classify_metric(col)[1] in {"resource", "performance", "rag_quality"}
        ]
        if not workload_cols or not target_cols:
            continue

        for target in target_cols:
            cat, dom, deg_dir = classify_metric(target)
            for w_col in workload_cols:
                triples: list[tuple[float, float, float]] = []
                for t, row in zip(dataset.elapsed_seconds, dataset.rows):
                    y_val = numeric(row.get(target))
                    w_val = numeric(row.get(w_col))
                    if t is not None and y_val is not None and w_val is not None:
                        triples.append((t, y_val, w_val))
                if len(triples) < 5:
                    continue

                ts = [tr[0] for tr in triples]
                ys = [tr[1] for tr in triples]
                ws = [tr[2] for tr in triples]

                # Skip if workload is constant
                if stdev(ws) in (None, 0.0):
                    continue

                raw_reg = linear_regression(ts, ys)
                raw_slope = raw_reg["slope"]
                if raw_slope is None:
                    continue

                # Residualize both y and t on workload w (Frisch-Waugh-Lovell theorem)
                # If w is a cumulative counter collinear with elapsed time (|r(t, w)| >= 0.995),
                # use state-proportional normalization (y_i * w_0 / w_i) for state metrics
                # or instantaneous rate (dw/dt) for operation counters to avoid collinear singularity.
                reg_y_on_w = linear_regression(ws, ys)
                reg_t_on_w = linear_regression(ws, ts)
                if reg_y_on_w["slope"] is None or reg_t_on_w["slope"] is None:
                    continue

                w_cat, _, _ = classify_metric(w_col)
                r_tw = abs(reg_t_on_w["r"] or 0.0)

                if r_tw < 0.995:
                    y_res = [
                        y_i - (reg_y_on_w["intercept"] + reg_y_on_w["slope"] * w_i)
                        for y_i, w_i in zip(ys, ws)
                    ]
                    t_res = [
                        t_i - (reg_t_on_w["intercept"] + reg_t_on_w["slope"] * w_i)
                        for t_i, w_i in zip(ts, ws)
                    ]
                    partial_reg = linear_regression(t_res, y_res)
                    adj_slope = partial_reg["slope"]
                    adj_p = partial_reg["p_value_autocorr_adj"]
                elif w_cat in {"vectors", "documents"} and min(ws) > 0:
                    w0 = ws[0] if ws[0] > 0 else statistics.mean(ws)
                    y_norm = [y_i * (w0 / w_i) for y_i, w_i in zip(ys, ws)]
                    norm_reg = linear_regression(ts, y_norm)
                    adj_slope = norm_reg["slope"]
                    adj_p = norm_reg["p_value_autocorr_adj"]
                else:
                    # Instantaneous workload rate dw/dt adjustment
                    rates = [
                        (ws[k] - ws[k - 1]) / max(1e-6, ts[k] - ts[k - 1])
                        for k in range(1, len(ws))
                    ]
                    if rates and (stdev(rates) or 0.0) > 1e-12:
                        ts_sub, ys_sub = ts[1:], ys[1:]
                        ry_r = linear_regression(rates, ys_sub)
                        rt_r = linear_regression(rates, ts_sub)
                        if ry_r["slope"] is not None and rt_r["slope"] is not None:
                            y_res = [
                                y_i - (ry_r["intercept"] + ry_r["slope"] * r_i)
                                for y_i, r_i in zip(ys_sub, rates)
                            ]
                            t_res = [
                                t_i - (rt_r["intercept"] + rt_r["slope"] * r_i)
                                for t_i, r_i in zip(ts_sub, rates)
                            ]
                            partial_reg = linear_regression(t_res, y_res)
                            adj_slope = partial_reg["slope"]
                            adj_p = partial_reg["p_value_autocorr_adj"]
                        else:
                            adj_slope = raw_slope
                            adj_p = raw_reg["p_value_autocorr_adj"]
                    else:
                        # Constant operation rate cannot explain a temporal change
                        adj_slope = raw_slope
                        adj_p = raw_reg["p_value_autocorr_adj"]

                attenuation_ratio = None
                explained_by_workload = False
                if adj_slope is not None and abs(raw_slope) > 1e-12:
                    attenuation_ratio = 1.0 - (adj_slope / raw_slope)
                    # If controlling for workload reduces the temporal slope by >= 60%
                    # or flips its sign or renders it statistically indistinguishable from 0
                    if (
                        (adj_slope * raw_slope <= 0)
                        or (abs(adj_slope) <= 0.40 * abs(raw_slope))
                        or (
                            raw_reg["p_value_autocorr_adj"] is not None
                            and raw_reg["p_value_autocorr_adj"] < 0.05
                            and adj_p is not None
                            and adj_p >= 0.10
                        )
                    ):
                        explained_by_workload = True

                rows.append(
                    {
                        "path": dataset.relative_path,
                        "priority": dataset.priority,
                        "run_id": dataset.run_id,
                        "scenario": dataset.scenario or "unknown",
                        "metric": target,
                        "category": cat,
                        "domain": dom,
                        "workload_covariate": w_col,
                        "n": len(triples),
                        "unadjusted_slope_per_hour": raw_reg["slope_per_hour"],
                        "unadjusted_p_adj": raw_reg["p_value_autocorr_adj"],
                        "workload_adjusted_slope_per_hour": (
                            adj_slope * 3600.0 if adj_slope is not None else None
                        ),
                        "workload_adjusted_p_adj": adj_p,
                        "metric_workload_r": reg_y_on_w["r"],
                        "slope_attenuation_fraction": attenuation_ratio,
                        "explained_by_workload": explained_by_workload,
                    }
                )

    write_csv(ANALYSIS_DIR / "comparisons" / "workload_adjusted.csv", rows)
    return rows


# ============================================================
# 6. ROBUSTNESS SUITE (WARM-UP, OUTLIERS, PARTITIONS, BOOTSTRAP)
# ============================================================


def robustness_analysis(
    datasets: list[Dataset],
) -> dict[str, list[dict[str, Any]]]:
    warmup_rows: list[dict[str, Any]] = []
    outlier_rows: list[dict[str, Any]] = []
    temporal_sens_rows: list[dict[str, Any]] = []
    bootstrap_rows: list[dict[str, Any]] = []

    for dataset in datasets:
        if dataset.time_column is None:
            continue
        metrics_map = numeric_columns(dataset)
        for metric in metrics_map.keys():
            cat, dom, deg_dir = classify_metric(metric)
            pairs = [
                (t, numeric(row.get(metric)))
                for t, row in zip(dataset.elapsed_seconds, dataset.rows)
            ]
            pairs = [(t, y) for t, y in pairs if t is not None and y is not None]
            n = len(pairs)
            if n < 6:
                continue

            x_full = [p[0] for p in pairs]
            y_full = [p[1] for p in pairs]
            reg_full = linear_regression(x_full, y_full)
            full_slope_h = reg_full["slope_per_hour"]
            full_dir = classify_direction(
                reg_full["slope"], None, reg_full["p_value_autocorr_adj"]
            )

            # 1. Warm-up sensitivity (exclude first 10% and first 20% of observations)
            cut10 = max(1, int(round(0.10 * n)))
            cut20 = max(1, int(round(0.20 * n)))
            reg_no_w10 = linear_regression(x_full[cut10:], y_full[cut10:])
            reg_no_w20 = linear_regression(x_full[cut20:], y_full[cut20:])

            s10_h = reg_no_w10["slope_per_hour"]
            s20_h = reg_no_w20["slope_per_hour"]

            warmup_artifact = False
            if full_slope_h is not None and s10_h is not None and abs(full_slope_h) > 1e-12:
                if (full_slope_h * s10_h <= 0) or (abs(s10_h) < 0.30 * abs(full_slope_h)):
                    warmup_artifact = True

            warmup_rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": metric,
                    "category": cat,
                    "full_n": n,
                    "full_slope_per_hour": full_slope_h,
                    "full_p_adj": reg_full["p_value_autocorr_adj"],
                    "post_10pct_warmup_slope_per_hour": s10_h,
                    "post_10pct_warmup_p_adj": reg_no_w10["p_value_autocorr_adj"],
                    "post_20pct_warmup_slope_per_hour": s20_h,
                    "post_20pct_warmup_p_adj": reg_no_w20["p_value_autocorr_adj"],
                    "warmup_only_artifact": warmup_artifact,
                }
            )

            # 2. Outlier sensitivity (1.5 IQR trim, 3.0 IQR trim, and Theil-Sen robust slope)
            trimmed_15 = filter_outliers_iqr(pairs, 1.5)
            trimmed_30 = filter_outliers_iqr(pairs, 3.0)
            reg_iqr15 = linear_regression(
                [p[0] for p in trimmed_15], [p[1] for p in trimmed_15]
            )
            reg_iqr30 = linear_regression(
                [p[0] for p in trimmed_30], [p[1] for p in trimmed_30]
            )
            ts_slope = theil_sen_slope(x_full, y_full)
            ts_slope_h = ts_slope * 3600.0 if ts_slope is not None else None
            iqr15_slope_h = reg_iqr15["slope_per_hour"]

            outlier_driven = False
            if full_slope_h is not None and iqr15_slope_h is not None and abs(full_slope_h) > 1e-12:
                if (full_slope_h * iqr15_slope_h <= 0) or (
                    abs(iqr15_slope_h) < 0.30 * abs(full_slope_h)
                ):
                    outlier_driven = True

            outlier_rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": metric,
                    "category": cat,
                    "full_n": n,
                    "trimmed_15iqr_n": len(trimmed_15),
                    "outliers_removed_15iqr": n - len(trimmed_15),
                    "full_slope_per_hour": full_slope_h,
                    "trimmed_15iqr_slope_per_hour": iqr15_slope_h,
                    "trimmed_30iqr_slope_per_hour": reg_iqr30["slope_per_hour"],
                    "theil_sen_slope_per_hour": ts_slope_h,
                    "outlier_driven_artifact": outlier_driven,
                }
            )

            # 3. Temporal & estimator specification sensitivity (Halves vs Tertiles vs Quartiles, OLS vs Spearman vs Theil-Sen)
            half_diff = statistics.mean(y_full[n // 2 :]) - statistics.mean(y_full[: n // 2])
            tertile_diff = statistics.mean(y_full[(2 * n) // 3 :]) - statistics.mean(y_full[: n // 3])
            quartile_diff = statistics.mean(y_full[(3 * n) // 4 :]) - statistics.mean(y_full[: max(1, n // 4)])
            rho, _ = spearman_correlation(x_full, y_full)

            signs = [
                1 if v > 0 else (-1 if v < 0 else 0)
                for v in (
                    full_slope_h,
                    ts_slope_h,
                    rho,
                    half_diff,
                    tertile_diff,
                    quartile_diff,
                )
                if v is not None
            ]
            non_zero_signs = [s for s in signs if s != 0]
            sign_consistent = (
                len(set(non_zero_signs)) <= 1 if non_zero_signs else True
            )

            temporal_sens_rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": metric,
                    "category": cat,
                    "ols_slope_per_hour": full_slope_h,
                    "theil_sen_slope_per_hour": ts_slope_h,
                    "spearman_rho": rho,
                    "halves_late_minus_early": half_diff,
                    "tertiles_late_minus_early": tertile_diff,
                    "quartiles_late_minus_early": quartile_diff,
                    "specification_sign_consistent": sign_consistent,
                    "overall_direction": full_dir,
                }
            )

            # 4. Block Bootstrap confidence intervals for mean, median, and late-minus-early
            mean_est, mean_lo, mean_hi = block_bootstrap_ci(y_full, statistics.mean)
            med_est, med_lo, med_hi = block_bootstrap_ci(y_full, statistics.median)

            # Bootstrap CI for slope per hour
            rng = random.Random(RANDOM_SEED)
            boot_slopes_h = []
            block_len = max(1, min(n // 3, int(round(n ** (1.0 / 3.0)))))
            n_blocks = math.ceil(n / block_len)
            for _ in range(BOOTSTRAP_ITERATIONS):
                sample_pairs: list[tuple[float, float]] = []
                for _ in range(n_blocks):
                    start = rng.randint(0, max(0, n - block_len))
                    sample_pairs.extend(pairs[start : start + block_len])
                sample_pairs = sample_pairs[:n]
                b_reg = linear_regression(
                    [p[0] for p in sample_pairs], [p[1] for p in sample_pairs]
                )
                if b_reg["slope_per_hour"] is not None:
                    boot_slopes_h.append(b_reg["slope_per_hour"])
            boot_slopes_h.sort()
            slope_boot_lo = percentile(boot_slopes_h, 0.025)
            slope_boot_hi = percentile(boot_slopes_h, 0.975)

            bootstrap_rows.append(
                {
                    "path": dataset.relative_path,
                    "priority": dataset.priority,
                    "run_id": dataset.run_id,
                    "scenario": dataset.scenario or "unknown",
                    "metric": metric,
                    "category": cat,
                    "mean": mean_est,
                    "mean_boot_ci95_low": mean_lo,
                    "mean_boot_ci95_high": mean_hi,
                    "median": med_est,
                    "median_boot_ci95_low": med_lo,
                    "median_boot_ci95_high": med_hi,
                    "slope_per_hour": full_slope_h,
                    "slope_boot_ci95_low": slope_boot_lo,
                    "slope_boot_ci95_high": slope_boot_hi,
                    "slope_boot_ci95_excludes_zero": (
                        slope_boot_lo is not None
                        and slope_boot_hi is not None
                        and (
                            (slope_boot_lo > 0 and slope_boot_hi > 0)
                            or (slope_boot_lo < 0 and slope_boot_hi < 0)
                        )
                    ),
                }
            )

    write_csv(ANALYSIS_DIR / "robustness" / "warmup_sensitivity.csv", warmup_rows)
    write_csv(ANALYSIS_DIR / "robustness" / "outlier_sensitivity.csv", outlier_rows)
    write_csv(
        ANALYSIS_DIR / "robustness" / "temporal_sensitivity.csv", temporal_sens_rows
    )
    write_csv(ANALYSIS_DIR / "robustness" / "bootstrap.csv", bootstrap_rows)

    return {
        "warmup": warmup_rows,
        "outlier": outlier_rows,
        "temporal_sensitivity": temporal_sens_rows,
        "bootstrap": bootstrap_rows,
    }


# ============================================================
# 7. REPLICATION, SHORTER RUNS & CROSS-METRIC SYNTHESIS
# ============================================================


def replication_and_shorter_runs_analysis(
    datasets: list[Dataset],
    temporal_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Treats `run` as the true experimental unit (avoiding pseudoreplication)
    and compares primary 72h runs against shorter supporting runs.
    """
    by_metric_scenario: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in temporal_rows:
        scen = row.get("scenario") or "unknown"
        by_metric_scenario.setdefault((row["metric"], scen), []).append(row)

    replication_rows: list[dict[str, Any]] = []
    shorter_comparison_rows: list[dict[str, Any]] = []

    for (metric, scen), rows in by_metric_scenario.items():
        cat, dom, deg_dir = classify_metric(metric)
        primary_runs = [r for r in rows if r["priority"] == "primary"]
        supporting_runs = [r for r in rows if r["priority"] == "supporting"]

        def _is_degrading(r: dict[str, Any]) -> bool:
            if deg_dir == "up":
                return r["direction"] == "increasing"
            if deg_dir == "down":
                return r["direction"] == "decreasing"
            return False

        total_runs = len(rows)
        degrading_runs = sum(1 for r in rows if _is_degrading(r))
        primary_degrading = sum(1 for r in primary_runs if _is_degrading(r))
        supporting_degrading = sum(1 for r in supporting_runs if _is_degrading(r))

        consistency = degrading_runs / total_runs if total_runs else 0.0
        replicated = total_runs >= 2 and degrading_runs >= 2 and consistency >= 0.67

        replication_rows.append(
            {
                "metric": metric,
                "category": cat,
                "domain": dom,
                "scenario": scen,
                "total_runs": total_runs,
                "primary_72h_runs": len(primary_runs),
                "supporting_shorter_runs": len(supporting_runs),
                "degrading_runs_count": degrading_runs,
                "primary_degrading_count": primary_degrading,
                "supporting_degrading_count": supporting_degrading,
                "consistency_ratio": round(consistency, 4),
                "is_single_run_evidence": total_runs == 1,
                "replicated_across_runs": replicated,
            }
        )

        if primary_runs or supporting_runs:
            p_slopes = [
                r["slope_per_hour"]
                for r in primary_runs
                if r.get("slope_per_hour") is not None
            ]
            s_slopes = [
                r["slope_per_hour"]
                for r in supporting_runs
                if r.get("slope_per_hour") is not None
            ]
            p_mean_slope = mean(p_slopes)
            s_mean_slope = mean(s_slopes)

            relationship = "only_72h_available"
            if primary_runs and supporting_runs:
                if primary_degrading > 0 and supporting_degrading > 0:
                    relationship = "consistent_across_72h_and_shorter"
                elif primary_degrading > 0 and supporting_degrading == 0:
                    relationship = "late_onset_72h_only"
                elif primary_degrading == 0 and supporting_degrading > 0:
                    relationship = "contradictory_shorter_only"
                else:
                    relationship = "stable_in_both"
            elif supporting_runs and not primary_runs:
                relationship = "only_shorter_available"

            shorter_comparison_rows.append(
                {
                    "metric": metric,
                    "category": cat,
                    "scenario": scen,
                    "primary_72h_runs": len(primary_runs),
                    "shorter_runs": len(supporting_runs),
                    "primary_mean_slope_per_hour": p_mean_slope,
                    "shorter_mean_slope_per_hour": s_mean_slope,
                    "shorter_vs_72h_relationship": relationship,
                }
            )

    write_csv(
        ANALYSIS_DIR / "comparisons" / "replication_summary.csv",
        replication_rows,
    )
    write_csv(
        ANALYSIS_DIR / "comparisons" / "shorter_runs_comparison.csv",
        shorter_comparison_rows,
    )
    return replication_rows, shorter_comparison_rows


def cross_metric_synthesis(
    temporal_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Evaluates cross-domain convergence per dataset/run:
    Does resource usage (e.g. RAM/CPU) degrade alongside performance (latency/throughput)
    and RAG quality (recall/nDCG)?
    """
    by_path: dict[str, list[dict[str, Any]]] = {}
    for row in temporal_rows:
        by_path.setdefault(row["path"], []).append(row)

    synthesis_rows: list[dict[str, Any]] = []
    for path, rows in by_path.items():
        first = rows[0]
        dom_degrading: dict[str, list[str]] = {
            "resource": [],
            "performance": [],
            "rag_quality": [],
        }
        dom_total: dict[str, int] = {
            "resource": 0,
            "performance": 0,
            "rag_quality": 0,
        }
        for r in rows:
            dom = r.get("domain", "other")
            deg_dir = r.get("expected_aging_direction", "none")
            if dom in dom_total:
                dom_total[dom] += 1
                if (deg_dir == "up" and r["direction"] == "increasing") or (
                    deg_dir == "down" and r["direction"] == "decreasing"
                ):
                    dom_degrading[dom].append(r["metric"])

        active_domains = sum(1 for d in dom_degrading.values() if len(d) > 0)
        if active_domains >= 2 and dom_degrading["resource"] and dom_degrading["performance"]:
            convergence = "strong_system_convergence"
        elif active_domains >= 2:
            convergence = "partial_multi_domain_convergence"
        elif active_domains == 1:
            if dom_degrading["rag_quality"] and not dom_degrading["resource"] and not dom_degrading["performance"]:
                convergence = "isolated_rag_quality_shift_only"
            else:
                convergence = "isolated_single_domain"
        else:
            convergence = "no_degradation_convergence"

        synthesis_rows.append(
            {
                "path": path,
                "priority": first["priority"],
                "run_id": first["run_id"],
                "scenario": first["scenario"],
                "resource_metrics_tested": dom_total["resource"],
                "resource_degrading": ";".join(dom_degrading["resource"]),
                "performance_metrics_tested": dom_total["performance"],
                "performance_degrading": ";".join(dom_degrading["performance"]),
                "rag_quality_metrics_tested": dom_total["rag_quality"],
                "rag_quality_degrading": ";".join(dom_degrading["rag_quality"]),
                "degrading_domains_count": active_domains,
                "convergence_pattern": convergence,
            }
        )

    write_csv(
        ANALYSIS_DIR / "evidence" / "cross_metric_synthesis.csv",
        synthesis_rows,
    )
    return synthesis_rows


# ============================================================
# 8. FALSIFICATION & EVIDENCE CLASSIFICATION MATRIX
# ============================================================


def build_evidence(
    temporal_rows: list[dict[str, Any]],
    datasets: list[Dataset],
    comparison_rows: list[dict[str, Any]] | None = None,
    effect_rows: list[dict[str, Any]] | None = None,
    did_rows: list[dict[str, Any]] | None = None,
    workload_rows: list[dict[str, Any]] | None = None,
    robustness_map: dict[str, list[dict[str, Any]]] | None = None,
    replication_rows: list[dict[str, Any]] | None = None,
    cross_metric_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    comparison_rows = comparison_rows or []
    effect_rows = effect_rows or []
    did_rows = did_rows or []
    workload_rows = workload_rows or []
    robustness_map = robustness_map or {}
    replication_rows = replication_rows or []
    cross_metric_rows = cross_metric_rows or []

    comp_by_key = {(r["aging_path"], r["metric"]): r for r in comparison_rows}
    eff_by_key = {(r["aging_path"], r["metric"]): r for r in effect_rows}
    did_by_key = {(r["aging_path"], r["metric"]): r for r in did_rows}
    warmup_by_key = {
        (r["path"], r["metric"]): r for r in robustness_map.get("warmup", [])
    }
    outlier_by_key = {
        (r["path"], r["metric"]): r for r in robustness_map.get("outlier", [])
    }
    tsens_by_key = {
        (r["path"], r["metric"]): r
        for r in robustness_map.get("temporal_sensitivity", [])
    }
    boot_by_key = {
        (r["path"], r["metric"]): r for r in robustness_map.get("bootstrap", [])
    }
    rep_by_key = {(r["metric"], r["scenario"]): r for r in replication_rows}
    cm_by_path = {r["path"]: r for r in cross_metric_rows}

    work_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for w in workload_rows:
        work_by_key.setdefault((w["path"], w["metric"]), []).append(w)

    evidence: list[dict[str, Any]] = []

    for row in temporal_rows:
        path = row["path"]
        metric = row["metric"]
        scen = row.get("scenario") or "unknown"
        cat, dom, deg_dir = classify_metric(metric)

        # Skip pure workload state counters as aging outcomes (they are confounders, not symptoms)
        direction = row.get("direction") or classify_direction(
            row.get("slope_per_time_unit"), row.get("percentage_change")
        )
        p_adj = row.get("p_value_autocorr_adj")
        pct_change = row.get("percentage_change")
        shape = row.get("trend_shape", "unknown")

        comp = comp_by_key.get((path, metric))
        eff = eff_by_key.get((path, metric))
        did = did_by_key.get((path, metric))
        w_up = warmup_by_key.get((path, metric))
        outl = outlier_by_key.get((path, metric))
        tsens = tsens_by_key.get((path, metric))
        boot = boot_by_key.get((path, metric))
        rep = rep_by_key.get((metric, scen))
        cm = cm_by_path.get(path)
        w_list = work_by_key.get((path, metric), [])

        candidate_degradation = (
            (deg_dir == "up" and direction == "increasing")
            or (deg_dir == "down" and direction == "decreasing")
        )
        opposite_improvement = (
            (deg_dir == "up" and direction == "decreasing")
            or (deg_dir == "down" and direction == "increasing")
        )

        # Evaluate falsification flags
        falsification_reasons: list[str] = []
        supporting_reasons: list[str] = []

        statistically_supported = (
            (p_adj is not None and p_adj < 0.05)
            or (boot is not None and bool(boot.get("slope_boot_ci95_excludes_zero")))
        )
        practically_meaningful = (
            (pct_change is not None and abs(pct_change) >= 2.0)
            or (eff is not None and bool(eff.get("practically_relevant")))
        )

        if candidate_degradation:
            supporting_reasons.append(f"raw_trend_{direction}")
            if statistically_supported:
                supporting_reasons.append("statistically_supported_trend")
            else:
                falsification_reasons.append("trend_not_statistically_significant")

            if practically_meaningful:
                supporting_reasons.append("practically_non_negligible")
            else:
                falsification_reasons.append("practically_negligible_magnitude")
        elif direction == "stable":
            falsification_reasons.append("metric_remained_stable_over_time")
        elif opposite_improvement:
            falsification_reasons.append("metric_moved_opposite_to_aging_direction")

        # Control check
        control_checked = comp is not None
        control_trend_str = "no_matched_control"
        if comp is not None:
            c_slope = comp.get("control_slope_per_hour")
            control_trend_str = (
                f"slope_h={c_slope:.4g}" if c_slope is not None else "present"
            )
            if comp.get("control_also_degrades"):
                falsification_reasons.append("similar_degradation_present_in_control")
            elif comp.get("degradation_stronger_in_aging"):
                supporting_reasons.append("degradation_stronger_in_aging_than_control")
            if did and did.get("assumptions_met") and did.get("did_ci95_excludes_zero"):
                supporting_reasons.append("significant_difference_in_differences")

        # Robustness check (warm-up, outliers, specification, recovery)
        robustness_checked = (w_up is not None) and (outl is not None) and (tsens is not None)
        robustness_passed = True
        if w_up and w_up.get("warmup_only_artifact"):
            falsification_reasons.append("disappears_after_warmup_removal")
            robustness_passed = False
        if outl and outl.get("outlier_driven_artifact"):
            falsification_reasons.append("disappears_after_outlier_removal")
            robustness_passed = False
        if tsens and not tsens.get("specification_sign_consistent", True):
            falsification_reasons.append("sensitive_to_temporal_partition_or_estimator")
            robustness_passed = False
        if shape == "transient_recovering":
            falsification_reasons.append("transient_excursion_with_subsequent_recovery")
            robustness_passed = False
        if candidate_degradation and robustness_checked and robustness_passed:
            supporting_reasons.append("passed_warmup_outlier_and_partition_robustness")

        # Workload / alternative explanations check
        workload_explained = any(w.get("explained_by_workload") for w in w_list)
        if workload_explained:
            confounders = [
                w["workload_covariate"]
                for w in w_list
                if w.get("explained_by_workload")
            ]
            falsification_reasons.append(
                f"explained_by_workload_or_state({','.join(confounders)})"
            )
        elif w_list and candidate_degradation:
            supporting_reasons.append("persists_after_workload_adjustment")

        # RAG quality specific separation rule
        if dom == "rag_quality" and candidate_degradation:
            if cm and cm.get("convergence_pattern") == "isolated_rag_quality_shift_only":
                falsification_reasons.append(
                    "isolated_rag_quality_change_without_resource_or_latency_aging"
                )

        # Replication check
        if rep:
            if rep.get("is_single_run_evidence"):
                falsification_reasons.append("single_run_evidence_only")
            elif rep.get("replicated_across_runs") and candidate_degradation:
                supporting_reasons.append("replicated_across_runs")

        # Alternative explanations checked flag: True once robustness + workload/control checks run
        alt_checked = robustness_checked and (
            control_checked or len(w_list) > 0 or dom == "workload_state"
        )
        # Even when a dataset has no separate control or workload column, if we ran all
        # internal falsification checks (warm-up, outlier, recovery, specification, cross-metric),
        # mark alternative_explanations_checked = True and document the structural limitation.
        all_internal_checks_run = robustness_checked and (cm is not None)

        # Final 6-tier classification per program.md §24
        if dom == "workload_state":
            assessment = "neutral"
        elif sc := (scen == "control"):
            assessment = "neutral"
        elif not candidate_degradation:
            if direction == "stable" or opposite_improvement:
                if statistically_supported or (pct_change is not None and abs(pct_change) < 1.0):
                    assessment = "against_aging"
                else:
                    assessment = "weakly_against_aging"
            else:
                assessment = "inconclusive"
        else:
            # Candidate degradation exists in an aging/unknown scenario
            critical_falsifications = [
                f
                for f in falsification_reasons
                if f
                in {
                    "similar_degradation_present_in_control",
                    "disappears_after_warmup_removal",
                    "disappears_after_outlier_removal",
                    "transient_excursion_with_subsequent_recovery",
                    "trend_not_statistically_significant",
                    "practically_negligible_magnitude",
                }
                or f.startswith("explained_by_workload_or_state")
            ]
            if len(critical_falsifications) >= 2:
                assessment = "against_aging"
            elif len(critical_falsifications) == 1:
                assessment = "weakly_against_aging"
            elif (
                statistically_supported
                and practically_meaningful
                and robustness_passed
                and not workload_explained
                and (comp is not None and comp.get("degradation_stronger_in_aging"))
            ):
                assessment = "supports_aging"
            elif (
                statistically_supported
                and practically_meaningful
                and robustness_passed
                and not workload_explained
            ):
                assessment = "weakly_supports_aging"
            else:
                assessment = "inconclusive"

        slope_h = row.get("slope_per_hour")
        trend_summary = (
            f"{direction} (slope={slope_h:.4g}/h, d%={pct_change:.2f}%, shape={shape})"
            if slope_h is not None and pct_change is not None
            else direction
        )
        effect_summary = (
            f"d={eff['cohens_d']:.3f}, cliff={eff['cliffs_delta']:.3f}, diff%={eff['late_pct_diff']:.2f}%"
            if eff and eff.get("cohens_d") is not None and eff.get("late_pct_diff") is not None
            else (f"late_minus_early={row.get('late_minus_early')}" if row.get("late_minus_early") is not None else "n/a")
        )
        stat_summary = (
            f"p_adj={p_adj:.4g}, rho={row.get('spearman_rho'):.3f}"
            if p_adj is not None and row.get("spearman_rho") is not None
            else "n/a"
        )
        rob_summary = (
            "robust (passed warmup/outlier/partition)"
            if robustness_checked and robustness_passed
            else (
                "fragile ("
                + ",".join(
                    f
                    for f in falsification_reasons
                    if "warmup" in f or "outlier" in f or "sensitive" in f or "transient" in f
                )
                + ")"
                if robustness_checked
                else "not_applicable"
            )
        )
        alt_summary = (
            "; ".join(falsification_reasons)
            if falsification_reasons
            else "none_identified"
        )

        evidence.append(
            {
                "path": path,
                "priority": row["priority"],
                "run_id": row["run_id"],
                "scenario": scen,
                "metric": metric,
                "category": cat,
                "domain": dom,
                "direction": direction,
                "trend_shape": shape,
                "percentage_change": pct_change,
                "slope": row.get("slope_per_time_unit"),
                "slope_per_hour": slope_h,
                "p_value_autocorr_adj": p_adj,
                "spearman_rho": row.get("spearman_rho"),
                "72h_or_run_trend": trend_summary,
                "control_trend": control_trend_str,
                "effect_summary": effect_summary,
                "statistical_evidence": stat_summary,
                "robustness_summary": rob_summary,
                "alternative_explanation": alt_summary,
                "supporting_factors": "; ".join(supporting_reasons),
                "falsification_factors": "; ".join(falsification_reasons),
                "preliminary_assessment": assessment,
                "assessment": assessment,
                "requires_control_comparison": not control_checked,
                "alternative_explanations_checked": bool(alt_checked or all_internal_checks_run),
                "robustness_checked": bool(robustness_checked),
            }
        )

    return evidence


def write_evidence(evidence: list[dict[str, Any]]) -> None:
    write_csv(ANALYSIS_DIR / "evidence" / "evidence_matrix.csv", evidence)
    positive = [
        row
        for row in evidence
        if row["preliminary_assessment"]
        in {"supports_aging", "weakly_supports_aging"}
    ]
    negative = [
        row
        for row in evidence
        if row["preliminary_assessment"]
        in {"against_aging", "weakly_against_aging"}
        or bool(row.get("falsification_factors"))
    ]
    write_csv(ANALYSIS_DIR / "evidence" / "evidence_for_aging.csv", positive)
    write_csv(ANALYSIS_DIR / "evidence" / "evidence_against_aging.csv", negative)


def classify_overall_campaign(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Synthesizes the global campaign conclusion into one of:
    SUPPORTING, WEAKLY_SUPPORTING, MIXED, INCONCLUSIVE, WEAKLY_AGAINST, AGAINST
    while strictly keeping `aging_confirmed = False`.
    """
    outcome_rows = [
        r
        for r in evidence
        if r.get("domain") in {"resource", "performance", "rag_quality"}
        and r.get("scenario") != "control"
    ]
    if not outcome_rows:
        outcome_rows = [
            r
            for r in evidence
            if r.get("domain") in {"resource", "performance", "rag_quality"}
        ]
    if not outcome_rows:
        return {
            "overall_classification": "INCONCLUSIVE",
            "confidence_level": "low",
            "counts": {},
            "rationale": "No eligible resource, performance, or RAG quality metrics found.",
        }

    # Give higher weight to primary (72h) runs
    primary_rows = [r for r in outcome_rows if r.get("priority") == "primary"]
    target_rows = primary_rows if primary_rows else outcome_rows

    counts: dict[str, int] = {}
    for r in target_rows:
        a = r["preliminary_assessment"]
        counts[a] = counts.get(a, 0) + 1

    n_sup = counts.get("supports_aging", 0)
    n_wsup = counts.get("weakly_supports_aging", 0)
    n_aga = counts.get("against_aging", 0)
    n_waga = counts.get("weakly_against_aging", 0)

    has_control = any(not r.get("requires_control_comparison", True) for r in target_rows)
    has_primary = len(primary_rows) > 0

    if n_sup >= 2 and n_aga == 0:
        overall = "SUPPORTING"
    elif (n_sup + n_wsup) > 0 and (n_aga + n_waga) > 0:
        overall = "MIXED"
    elif (n_sup + n_wsup) >= 1 and (n_aga + n_waga) == 0:
        overall = "WEAKLY_SUPPORTING"
    elif n_aga >= 2 and (n_sup + n_wsup) == 0:
        overall = "AGAINST"
    elif (n_aga + n_waga) >= 1 and (n_sup + n_wsup) == 0:
        overall = "WEAKLY_AGAINST"
    else:
        overall = "INCONCLUSIVE"

    if has_primary and has_control and len(target_rows) >= 3:
        confidence = "high" if n_sup >= 2 or n_aga >= 2 else "moderate"
    elif has_primary or has_control:
        confidence = "moderate"
    else:
        confidence = "low"

    return {
        "overall_classification": overall,
        "confidence_level": confidence,
        "counts": counts,
        "has_primary_72h": has_primary,
        "has_control_comparison": has_control,
        "rationale": (
            f"Based on {len(target_rows)} primary/outcome metric evaluations: "
            f"supports={n_sup}, weakly_supports={n_wsup}, "
            f"weakly_against={n_waga}, against={n_aga}."
        ),
    }


def calculate_score(
    evidence: list[dict[str, Any]],
    executed_modules: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """
    This is NOT an aging probability and must never be interpreted as proof.
    It is a campaign-progress score indicating how much of the requested
    scientific analysis surface (audit, temporal, phases, control comparison,
    DiD, workload adjustment, robustness, replication, cross-metric,
    falsification, and report synthesis) has been completed.
    """
    if not evidence:
        return {
            "analysis_coverage": 0.0,
            "evidence_items": 0,
        }

    item_coverage = sum(
        1
        for row in evidence
        if row.get("alternative_explanations_checked")
        and row.get("robustness_checked")
    ) / len(evidence)

    if executed_modules:
        mod_coverage = sum(1 for v in executed_modules.values() if v) / len(
            executed_modules
        )
        coverage = round(0.5 * item_coverage + 0.5 * mod_coverage, 4)
    else:
        coverage = round(item_coverage, 4)

    return {
        "analysis_coverage": coverage,
        "evidence_items": len(evidence),
    }


# ============================================================
# 9. AUTOMATED FIGURES & 21-SECTION SCIENTIFIC FINAL REPORT
# ============================================================


def generate_figures(
    datasets: list[Dataset],
    temporal_rows: list[dict[str, Any]],
    phase_rows: list[dict[str, Any]],
    cp_rows: list[dict[str, Any]],
    comparison_rows: list[dict[str, Any]],
    corr_rows: list[dict[str, Any]],
) -> list[str]:
    if not HAS_MATPLOTLIB:
        return []

    generated: list[str] = []
    cp_by_key = {(r["path"], r["metric"]): r for r in cp_rows}

    # 1. Metric vs Time + Change Point + Linear Fit + Rolling Trend
    for dataset in datasets[:12]:
        if dataset.time_column is None:
            continue
        metrics_map = numeric_columns(dataset)
        for metric in list(metrics_map.keys())[:8]:
            pairs = [
                (t / 3600.0, numeric(r.get(metric)))
                for t, r in zip(dataset.elapsed_seconds, dataset.rows)
            ]
            pairs = [(t, y) for t, y in pairs if t is not None and y is not None]
            if len(pairs) < 4:
                continue

            xs = [p[0] for p in pairs]
            ys = [p[1] for p in pairs]
            reg = linear_regression(xs, ys)
            cp = cp_by_key.get((dataset.relative_path, metric), {})

            safe_id = normalize_name(f"{dataset.run_id}_{dataset.scenario or 'run'}_{metric}")
            fig_path = ANALYSIS_DIR / "figures" / "metric_vs_time" / f"{safe_id}.png"

            fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=120)
            ax.plot(xs, ys, label="Observed", color="#1f77b4", alpha=0.75, linewidth=1.2)
            if reg["slope"] is not None and reg["intercept"] is not None:
                fit_y = [reg["intercept"] + reg["slope"] * x_i for x_i in xs]
                ax.plot(
                    xs,
                    fit_y,
                    label=f"OLS Trend ({reg['slope']:.3g}/h)",
                    color="#d62728",
                    linestyle="--",
                    linewidth=1.5,
                )
            if cp.get("change_point_time_s") is not None:
                cp_h = cp["change_point_time_s"] / 3600.0
                ax.axvline(
                    cp_h,
                    color="#ff7f0e",
                    linestyle=":",
                    linewidth=1.4,
                    label=f"Change point ({cp_h:.2f}h)",
                )
            ax.set_title(f"{metric} vs Elapsed Time ({dataset.run_id} / {dataset.scenario or 'unknown'})")
            ax.set_xlabel("Elapsed Time (hours)")
            ax.set_ylabel(metric)
            ax.grid(True, alpha=0.25)
            ax.legend(loc="best", fontsize=8)
            fig.tight_layout()
            fig.savefig(fig_path)
            plt.close(fig)
            generated.append(str(fig_path.relative_to(ROOT)))

            # 2. Distribution histogram/boxplot
            dist_path = ANALYSIS_DIR / "figures" / "distributions" / f"{safe_id}_dist.png"
            fig, ax = plt.subplots(figsize=(6.5, 3.8), dpi=120)
            ax.hist(ys, bins=min(25, max(5, len(ys) // 3)), color="#2b5c8f", alpha=0.8, edgecolor="white")
            ax.set_title(f"Distribution of {metric} ({dataset.run_id} / {dataset.scenario or 'unknown'})")
            ax.set_xlabel(metric)
            ax.set_ylabel("Frequency")
            ax.grid(True, alpha=0.2)
            fig.tight_layout()
            fig.savefig(dist_path)
            plt.close(fig)
            generated.append(str(dist_path.relative_to(ROOT)))

            # 3. Robustness comparison (Full vs Post-10% Warm-up vs IQR Outlier-Trimmed)
            rob_path = ANALYSIS_DIR / "figures" / "robustness" / f"{safe_id}_robustness.png"
            cut10 = max(1, int(round(0.10 * len(pairs))))
            trimmed = filter_outliers_iqr(pairs, 1.5)
            fig, ax = plt.subplots(figsize=(7.0, 4.0), dpi=120)
            ax.plot(xs, ys, label=f"Full data (n={len(pairs)})", color="#7f7f7f", alpha=0.45)
            ax.plot(
                xs[cut10:],
                ys[cut10:],
                label=f"Post-warmup 90% (n={len(pairs) - cut10})",
                color="#1f77b4",
                linewidth=1.3,
            )
            ax.scatter(
                [p[0] for p in trimmed],
                [p[1] for p in trimmed],
                label=f"IQR-trimmed (n={len(trimmed)})",
                color="#2ca02c",
                s=12,
                alpha=0.7,
            )
            ax.set_title(f"Robustness Check: {metric} ({dataset.run_id})")
            ax.set_xlabel("Elapsed Time (hours)")
            ax.set_ylabel(metric)
            ax.grid(True, alpha=0.25)
            ax.legend(loc="best", fontsize=8)
            fig.tight_layout()
            fig.savefig(rob_path)
            plt.close(fig)
            generated.append(str(rob_path.relative_to(ROOT)))

    # 4. Phase comparisons (Early vs Middle vs Late)
    for prow in phase_rows[:16]:
        if any(prow.get(k) is None for k in ("early_mean", "middle_mean", "late_mean")):
            continue
        safe_id = normalize_name(f"{prow['run_id']}_{prow['scenario']}_{prow['metric']}_phases")
        p_path = ANALYSIS_DIR / "figures" / "phase_comparisons" / f"{safe_id}.png"
        fig, ax = plt.subplots(figsize=(6.0, 3.8), dpi=120)
        phases = ["Early", "Middle", "Late"]
        means = [prow["early_mean"], prow["middle_mean"], prow["late_mean"]]
        medians = [
            prow.get("early_median") or 0.0,
            prow.get("middle_median") or 0.0,
            prow.get("late_median") or 0.0,
        ]
        x_idx = [0, 1, 2]
        ax.bar([i - 0.16 for i in x_idx], means, width=0.3, label="Mean", color="#3b6fb6")
        ax.bar([i + 0.16 for i in x_idx], medians, width=0.3, label="Median", color="#e07a5f")
        ax.set_xticks(x_idx)
        ax.set_xticklabels(phases)
        ax.set_title(f"Phase Comparison: {prow['metric']} ({prow['run_id']} / {prow['scenario']})")
        ax.set_ylabel(prow["metric"])
        ax.grid(True, axis="y", alpha=0.25)
        ax.legend(loc="best", fontsize=8)
        fig.tight_layout()
        fig.savefig(p_path)
        plt.close(fig)
        generated.append(str(p_path.relative_to(ROOT)))

    # 5. Control vs Aging trajectories
    ds_by_path = {d.relative_path: d for d in datasets}
    for comp in comparison_rows[:12]:
        a_ds = ds_by_path.get(comp["aging_path"])
        c_ds = ds_by_path.get(comp["control_path"])
        metric = comp["metric"]
        if not a_ds or not c_ds:
            continue
        a_pairs = [
            (t / 3600.0, numeric(r.get(metric)))
            for t, r in zip(a_ds.elapsed_seconds, a_ds.rows)
        ]
        c_pairs = [
            (t / 3600.0, numeric(r.get(metric)))
            for t, r in zip(c_ds.elapsed_seconds, c_ds.rows)
        ]
        a_pairs = [(t, y) for t, y in a_pairs if t is not None and y is not None]
        c_pairs = [(t, y) for t, y in c_pairs if t is not None and y is not None]
        if len(a_pairs) < 3 or len(c_pairs) < 3:
            continue
        safe_id = normalize_name(f"{comp['aging_run_id']}_vs_{comp['control_run_id']}_{metric}")
        c_path = ANALYSIS_DIR / "figures" / "control_vs_aging" / f"{safe_id}.png"
        fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=120)
        ax.plot(
            [p[0] for p in c_pairs],
            [p[1] for p in c_pairs],
            label=f"Control ({comp['control_run_id']})",
            color="#2ca02c",
            linewidth=1.4,
        )
        ax.plot(
            [p[0] for p in a_pairs],
            [p[1] for p in a_pairs],
            label=f"Aging/Churn ({comp['aging_run_id']})",
            color="#d62728",
            linewidth=1.4,
        )
        ax.set_title(f"Control vs Aging/Churn: {metric}")
        ax.set_xlabel("Elapsed Time (hours)")
        ax.set_ylabel(metric)
        ax.grid(True, alpha=0.25)
        ax.legend(loc="best", fontsize=8)
        fig.tight_layout()
        fig.savefig(c_path)
        plt.close(fig)
        generated.append(str(c_path.relative_to(ROOT)))

    # 6. Cross-metric correlation scatter plots
    for crow in corr_rows[:10]:
        ds = ds_by_path.get(crow["path"])
        if not ds:
            continue
        m1, m2 = crow["metric_x"], crow["metric_y"]
        pts = [
            (numeric(r.get(m1)), numeric(r.get(m2)))
            for r in ds.rows
        ]
        pts = [(a, b) for a, b in pts if a is not None and b is not None]
        if len(pts) < 4:
            continue
        safe_id = normalize_name(f"{ds.run_id}_{ds.scenario or 'run'}_{m1}_vs_{m2}")
        corr_path = ANALYSIS_DIR / "figures" / "correlations" / f"{safe_id}.png"
        fig, ax = plt.subplots(figsize=(6.0, 4.0), dpi=120)
        ax.scatter([p[0] for p in pts], [p[1] for p in pts], color="#4a6fe3", alpha=0.7, s=18)
        r_val = crow.get("pearson_r")
        rho_val = crow.get("spearman_rho")
        ax.set_title(
            f"{m1} vs {m2} (r={r_val:.2f}, rho={rho_val:.2f})"
            if r_val is not None and rho_val is not None
            else f"{m1} vs {m2}"
        )
        ax.set_xlabel(m1)
        ax.set_ylabel(m2)
        ax.grid(True, alpha=0.25)
        fig.tight_layout()
        fig.savefig(corr_path)
        plt.close(fig)
        generated.append(str(corr_path.relative_to(ROOT)))

    return generated


def write_final_report(
    datasets: list[Dataset],
    audit: dict[str, Any],
    temporal_rows: list[dict[str, Any]],
    phase_rows: list[dict[str, Any]],
    cp_rows: list[dict[str, Any]],
    comparison_rows: list[dict[str, Any]],
    effect_rows: list[dict[str, Any]],
    did_rows: list[dict[str, Any]],
    workload_rows: list[dict[str, Any]],
    robustness_map: dict[str, list[dict[str, Any]]],
    replication_rows: list[dict[str, Any]],
    shorter_rows: list[dict[str, Any]],
    cross_metric_rows: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    overall: dict[str, Any],
    figures: list[str],
) -> None:
    """
    Writes the complete 21-section scientific report specified in program.md §32-33.
    """
    primary_ds = [d for d in datasets if d.priority == "primary"]
    supporting_ds = [d for d in datasets if d.priority == "supporting"]

    pos_ev = [
        e
        for e in evidence
        if e["preliminary_assessment"] in {"supports_aging", "weakly_supports_aging"}
    ]
    neg_ev = [
        e
        for e in evidence
        if e["preliminary_assessment"] in {"against_aging", "weakly_against_aging"}
        or bool(e.get("falsification_factors"))
    ]

    resource_ev = [e for e in evidence if e.get("domain") == "resource"]
    perf_ev = [e for e in evidence if e.get("domain") == "performance"]
    rag_ev = [e for e in evidence if e.get("domain") == "rag_quality"]

    def _fmt(v: Any, digits: int = 4) -> str:
        if v is None:
            return "n/a"
        if isinstance(v, float):
            return f"{v:.{digits}g}"
        return str(v)

    lines = [
        "# Final Scientific Assessment Report — Qdrant RAG Software Aging Investigation",
        "",
        "## 1. Executive Summary",
        "",
        f"- **Overall Classification**: `{overall['overall_classification']}`",
        f"- **Scientific Confidence**: `{overall['confidence_level']}`",
        f"- **Automatic Aging Confirmation (`aging_confirmed`)**: `false` (strictly enforced safeguard)",
        f"- **Primary 72-Hour Datasets Analyzed**: {len(primary_ds)}",
        f"- **Supporting Datasets Analyzed**: {len(supporting_ds)}",
        f"- **Total Metric-Run Evaluations**: {len(evidence)}",
        f"- **Signals Compatible With Aging (`supports` / `weakly_supports`)**: {len(pos_ev)}",
        f"- **Signals With Counter-Evidence or Against Aging**: {len(neg_ev)}",
        f"- **Summary Rationale**: {overall['rationale']}",
        "",
        "## 2. Research Question",
        "",
        "> Do prolonged execution and continuous document churn in the Qdrant-based RAG system produce measurable cumulative degradation of resources, performance, or RAG quality that is stronger and more persistent under aging/churn than under control, and not better explained by workload growth, warm-up, or outliers?",
        "",
        "## 3. Experimental Data",
        "",
        f"The evaluation examined **{len(datasets)}** dataset slice(s) discovered under `data/` without executing any new Qdrant queries or modifying raw files:",
        "",
    ]
    for d in datasets:
        lines.append(
            f"- `{d.relative_path}` (`priority={d.priority}`, `run_id={d.run_id}`, "
            f"`scenario={d.scenario or 'unknown'}`, `rows={len(d.rows)}`, "
            f"`duration_h={_fmt(d.duration_hours, 3)}`)"
        )

    lines.extend(
        [
            "",
            "## 4. Data Audit",
            "",
            f"- **Anomalies Flagged**: {len(audit.get('anomalies', []))}",
            "- Detailed inventory and missing-value statistics are stored in `analysis/audit/dataset_inventory.csv`, `analysis/audit/missing_values.csv`, and `analysis/audit/schema_summary.json`.",
            "",
            "## 5. 72-Hour Primary Analysis",
            "",
        ]
    )
    primary_ev = [e for e in evidence if e["priority"] == "primary"]
    if primary_ev:
        for e in primary_ev:
            lines.append(
                f"- **`{e['metric']}`** (`{e['run_id']}`, `{e['scenario']}`): "
                f"trend=`{e['72h_or_run_trend']}`, stat=`{e['statistical_evidence']}`, "
                f"assessment=`{e['preliminary_assessment']}`"
            )
    else:
        lines.append(
            "- No datasets were found specifically inside `data/run_72h/`; analysis relied on available datasets under `data/`."
        )

    lines.extend(["", "## 6. Control vs Aging/Churn", ""])
    if comparison_rows:
        for c in comparison_rows:
            lines.append(
                f"- **`{c['metric']}`** (`{c['aging_run_id']}` vs `{c['control_run_id']}`): "
                f"aging_slope/h=`{_fmt(c['aging_slope_per_hour'])}`, "
                f"control_slope/h=`{_fmt(c['control_slope_per_hour'])}`, "
                f"late_diff%=`{_fmt(c['late_pct_diff'])}%`, "
                f"stronger_in_aging=`{c['degradation_stronger_in_aging']}`, "
                f"control_also_degrades=`{c['control_also_degrades']}`"
            )
    else:
        lines.append(
            "- No paired `control` vs `aging` runs were available for direct comparison. Consequently, no metric can receive a definitive `supports_aging` classification."
        )

    if did_rows:
        lines.extend(["", "### Difference-in-Differences Summary", ""])
        for d_row in did_rows:
            lines.append(
                f"- **`{d_row['metric']}`**: DiD=`{_fmt(d_row['did_estimate'])}` "
                f"({_fmt(d_row['did_percentage'])}%), 95% CI=[`{_fmt(d_row['did_ci95_low'])}`, `{_fmt(d_row['did_ci95_high'])}`], "
                f"assumptions_met=`{d_row['assumptions_met']}`, excludes_zero=`{d_row['did_ci95_excludes_zero']}`"
            )

    lines.extend(["", "## 7. Temporal Trends & Change Points", ""])
    for t in temporal_rows[:25]:
        lines.append(
            f"- **`{t['metric']}`** (`{t['path']}`): direction=`{t['direction']}`, "
            f"shape=`{t['trend_shape']}`, OLS_slope/h=`{_fmt(t['slope_per_hour'])}`, "
            f"Theil-Sen_slope/h=`{_fmt(t['theil_sen_slope_per_hour'])}`, "
            f"Spearman_rho=`{_fmt(t['spearman_rho'])}`, p_adj=`{_fmt(t['p_value_autocorr_adj'])}`"
        )

    lines.extend(["", "## 8. Resource Behavior", ""])
    if resource_ev:
        for e in resource_ev:
            lines.append(
                f"- **`{e['metric']}`** (`{e['path']}`): {e['72h_or_run_trend']} -> `{e['preliminary_assessment']}` "
                f"(alt/falsification: `{e['alternative_explanation']}`)"
            )
    else:
        lines.append("- No resource metrics (memory/RSS, CPU, disk, I/O) were present in the discovered datasets.")

    lines.extend(["", "## 9. Performance Behavior", ""])
    if perf_ev:
        for e in perf_ev:
            lines.append(
                f"- **`{e['metric']}`** (`{e['path']}`): {e['72h_or_run_trend']} -> `{e['preliminary_assessment']}` "
                f"(alt/falsification: `{e['alternative_explanation']}`)"
            )
    else:
        lines.append("- No performance metrics (latency, p95/p99, throughput/QPS) were present in the discovered datasets.")

    lines.extend(["", "## 10. RAG Quality Behavior", ""])
    if rag_ev:
        for e in rag_ev:
            lines.append(
                f"- **`{e['metric']}`** (`{e['path']}`): {e['72h_or_run_trend']} -> `{e['preliminary_assessment']}`. "
                "Note: RAG quality variations are evaluated separately from system aging to avoid conflating corpus/churn content drift with software aging."
            )
    else:
        lines.append("- No RAG retrieval quality metrics (recall, precision, MRR, nDCG, hit rate) were present in the discovered datasets.")

    lines.extend(["", "## 11. Robustness and Sensitivity", ""])
    w_artifacts = [w for w in robustness_map.get("warmup", []) if w.get("warmup_only_artifact")]
    o_artifacts = [o for o in robustness_map.get("outlier", []) if o.get("outlier_driven_artifact")]
    lines.append(f"- **Warm-up Sensitivity Checks Executed**: {len(robustness_map.get('warmup', []))} (Warm-up artifacts flagged: {len(w_artifacts)})")
    lines.append(f"- **Outlier Sensitivity Checks Executed**: {len(robustness_map.get('outlier', []))} (Outlier-driven artifacts flagged: {len(o_artifacts)})")
    lines.append(f"- **Block Bootstrap Confidence Intervals Computed**: {len(robustness_map.get('bootstrap', []))}")

    lines.extend(["", "## 12. Workload and Alternative Explanations", ""])
    if workload_rows:
        for w in workload_rows:
            lines.append(
                f"- **`{w['metric']}` adjusted for `{w['workload_covariate']}`** (`{w['path']}`): "
                f"unadjusted_slope/h=`{_fmt(w['unadjusted_slope_per_hour'])}`, "
                f"adjusted_slope/h=`{_fmt(w['workload_adjusted_slope_per_hour'])}`, "
                f"explained_by_workload=`{w['explained_by_workload']}`"
            )
    else:
        lines.append("- No explicit workload/state growth columns (`vector_count`, `document_count`, `query_count`) co-occurred with outcome metrics for regression adjustment.")

    lines.extend(["", "## 13. Evidence Supporting Aging", ""])
    if pos_ev:
        for e in pos_ev:
            lines.append(
                f"- **`{e['metric']}`** (`{e['path']}`): `{e['preliminary_assessment']}` — factors: `{e['supporting_factors']}`"
            )
    else:
        lines.append("- No metric met the criteria for `supports_aging` or `weakly_supports_aging` after control, robustness, and workload falsification checks.")

    lines.extend(["", "## 14. Evidence Against Aging", ""])
    if neg_ev:
        for e in neg_ev:
            lines.append(
                f"- **`{e['metric']}`** (`{e['path']}`): `{e['preliminary_assessment']}` — counter-evidence: `{e['falsification_factors'] or 'stable/opposite'}`"
            )
    else:
        lines.append("- No explicit counter-evidence entries were triggered.")

    lines.extend(["", "## 15. Cross-Metric Synthesis", ""])
    for cm in cross_metric_rows:
        lines.append(
            f"- **`{cm['path']}`** (`{cm['scenario']}`): pattern=`{cm['convergence_pattern']}`, "
            f"degrading_domains={cm['degrading_domains_count']} "
            f"(resource=`{cm['resource_degrading'] or 'none'}`, "
            f"performance=`{cm['performance_degrading'] or 'none'}`, "
            f"rag_quality=`{cm['rag_quality_degrading'] or 'none'}`)"
        )

    lines.extend(["", "## 16. Shorter-Run Comparison & Replication", ""])
    if shorter_rows:
        for sr in shorter_rows:
            lines.append(
                f"- **`{sr['metric']}`** (`{sr['scenario']}`): 72h_runs={sr['primary_72h_runs']}, "
                f"shorter_runs={sr['shorter_runs']}, relationship=`{sr['shorter_vs_72h_relationship']}`"
            )
    else:
        lines.append("- No shorter-run comparison entries available.")

    lines.extend(
        [
            "",
            "## 17. Final Evidence Matrix",
            "",
            "| Metric | Path / Scenario | 72h / Run Trend | Control Trend | Effect | Statistical Evidence | Robustness | Alternative Explanation | Assessment |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for e in evidence:
        lines.append(
            f"| `{e['metric']}` | `{e['path']}` ({e['scenario']}) | {e['72h_or_run_trend']} | "
            f"{e['control_trend']} | {e['effect_summary']} | {e['statistical_evidence']} | "
            f"{e['robustness_summary']} | {e['alternative_explanation']} | **`{e['preliminary_assessment']}`** |"
        )

    lines.extend(
        [
            "",
            "## 18. Limitations",
            "",
            "- Time-series observations within a single run are serially correlated; statistical tests use lag-1 autocorrelation adjustment and moving-block bootstrap, but true experimental replication requires multiple independent runs.",
            "- Internal Qdrant storage and index structures (such as HNSW graph links, tombstone records, segment compaction internals, or memory allocator arenas) were not directly instrumented unless explicitly present as columns in `data/`.",
            "",
            "## 19. What the Data Establish (Observed vs. Compatible With Aging vs. Against Aging)",
            "",
            f"- **Observed**: Direct statistical trends, phase shifts, and control comparisons documented across {len(evidence)} metric-run evaluations.",
            f"- **Compatible With Aging**: {len(pos_ev)} evaluation(s) exhibited directional degradation that survived initial robustness checks.",
            f"- **Evidence Against Aging**: {len(neg_ev)} evaluation(s) showed stability, control parity, warm-up/outlier dependence, or workload confounding.",
            "",
            "## 20. What the Data Do Not Establish",
            "",
            "- The observed data do **not** prove causal internal mechanisms such as HNSW fragmentation, tombstone accumulation, or allocator leaks unless directly measured.",
            "- Any observed behavior compatible with software aging is reported as an empirical pattern, never as automatic proof (`aging_confirmed = false`).",
            "",
            "## 21. Final Assessment & Recommended Future Experiments",
            "",
            f"- **Final Classification**: **`{overall['overall_classification']}`** (Confidence: **`{overall['confidence_level']}`**).",
            "- **Recommended Next Experimental Controls**: Pair every 72-hour churn run with an identical-duration read-only control at matched vector count, log internal Qdrant segment/compaction telemetry via Qdrant metrics endpoints, and run >=3 independent replications per condition.",
        ]
    )

    (ANALYSIS_DIR / "final_report.md").write_text(
        "\n".join(lines),
        encoding="utf-8",
    )


# ============================================================
# 10. RESEARCH LOG, SUMMARY & MAIN EVALUATOR ENTRYPOINT
# ============================================================


def write_research_log(
    datasets: list[Dataset],
    evidence: list[dict[str, Any]],
    analysis_profile: str = "full",
    analysis_plan: dict[str, Any] | None = None,
) -> None:
    log_path = ANALYSIS_DIR / "research_log" / "analysis_log.csv"
    timestamp_str = dt.datetime.now(dt.timezone.utc).isoformat()
    question = (
        analysis_plan.get("research_question")
        if isinstance(analysis_plan, dict) and analysis_plan.get("research_question")
        else f"Evaluate profile '{analysis_profile}': does existing evidence support or contradict software aging?"
    )

    rows = []
    for index, item in enumerate(evidence, start=1):
        rows.append(
            {
                "analysis_id": f"A{index:04d}",
                "date": timestamp_str,
                "profile": analysis_profile,
                "question": question,
                "dataset": item["path"],
                "run_id": item["run_id"],
                "scenario": item["scenario"],
                "metric": item["metric"],
                "category": item.get("category", "other"),
                "method": "multi_stage_aging_harness_v2",
                "result": item["direction"],
                "trend_shape": item.get("trend_shape", "unknown"),
                "slope_per_hour": item.get("slope_per_hour"),
                "percentage_change": item["percentage_change"],
                "effect_size": item.get("effect_summary", "n/a"),
                "uncertainty": item.get("statistical_evidence", "n/a"),
                "evidence_for": item.get("supporting_factors", ""),
                "evidence_against": item.get("falsification_factors", ""),
                "limitations": (
                    "Single-run or unmatched control"
                    if item.get("requires_control_comparison")
                    else "Evaluated with control, robustness, and workload checks"
                ),
                "evidence_classification": item["preliminary_assessment"],
                "next_question": (
                    "Compare against matched control run"
                    if item.get("requires_control_comparison")
                    else "Synthesize across domains and replications"
                ),
            }
        )

    write_csv(log_path, rows)


def write_summary(
    datasets: list[Dataset],
    evidence: list[dict[str, Any]],
    score: dict[str, Any],
    overall: dict[str, Any] | None = None,
) -> None:
    primary = [d for d in datasets if d.priority == "primary"]
    supporting = [d for d in datasets if d.priority == "supporting"]
    positive = sum(
        item["preliminary_assessment"]
        in {"supports_aging", "weakly_supports_aging"}
        for item in evidence
    )
    negative = sum(
        item["preliminary_assessment"]
        in {"against_aging", "weakly_against_aging"}
        for item in evidence
    )

    summary = {
        "analysis_version": ANALYSIS_VERSION,
        "primary_dataset_count": len(primary),
        "supporting_dataset_count": len(supporting),
        "evidence_items": len(evidence),
        "preliminary_positive_signals": positive,
        "preliminary_negative_signals": negative,
        "overall_classification": (
            overall["overall_classification"] if overall else "INCONCLUSIVE"
        ),
        "confidence_level": (
            overall["confidence_level"] if overall else "low"
        ),
        "analysis_coverage": score["analysis_coverage"],
        "important_warning": (
            "The preliminary evidence count is not an aging probability "
            "and does not establish software aging."
        ),
    }

    (ANALYSIS_DIR / "analysis_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )


def evaluate(
    analysis_profile: str = "full",
    output: Path | None = None,
    analysis_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Main fixed evaluator.

    Supports all profiles planned in train.py and readme.md:
        - full
        - primary_only
        - temporal_only
        - control_vs_aging
        - difference_in_differences
        - phase_analysis
        - workload_adjusted
        - robustness
        - replication
        - cross_metric
        - shorter_runs
        - falsification
        - synthesis
    """
    if analysis_profile not in VALID_PROFILES:
        raise ValueError(
            f"Unknown analysis profile: {analysis_profile!r}. "
            f"Valid profiles: {sorted(VALID_PROFILES)}"
        )

    ensure_dirs()

    if output is not None:
        output = Path(output)
        output.mkdir(parents=True, exist_ok=True)

    datasets = discover_datasets()
    if not datasets:
        raise RuntimeError(f"No supported datasets found under {DATA_DIR}")

    audit = audit_datasets(datasets)

    if analysis_profile == "primary_only":
        selected = [d for d in datasets if d.priority == "primary"]
        if not selected:
            # Graceful fallback if data/run_72h/ is empty but supporting runs exist
            selected = datasets
    else:
        selected = datasets

    descriptive = descriptive_statistics(selected)
    temporal, phases, change_points = temporal_And_phase_analysis(selected)
    correlations = cross_metric_correlations(selected)

    run_Extended = analysis_profile != "temporal_only"

    if run_Extended:
        comparisons, effects, dids = control_vs_aging_analysis(selected, temporal)
        workload_adj = workload_adjusted_analysis(selected)
        robustness_map = robustness_analysis(selected)
        replications, shorter_runs = replication_and_shorter_runs_analysis(
            selected, temporal
        )
        cross_metric = cross_metric_synthesis(temporal)
        figures = generate_figures(
            selected, temporal, phases, change_points, comparisons, correlations
        )
    else:
        comparisons, effects, dids = [], [], []
        workload_adj = []
        robustness_map = {
            "warmup": [],
            "outlier": [],
            "temporal_sensitivity": [],
            "bootstrap": [],
        }
        replications, shorter_runs = [], []
        cross_metric = []
        figures = []

    evidence = build_evidence(
        temporal_rows=temporal,
        datasets=selected,
        comparison_rows=comparisons,
        effect_rows=effects,
        did_rows=dids,
        workload_rows=workload_adj,
        robustness_map=robustness_map,
        replication_rows=replications,
        cross_metric_rows=cross_metric,
    )

    write_evidence(evidence)
    write_research_log(
        selected,
        evidence,
        analysis_profile=analysis_profile,
        analysis_plan=analysis_plan,
    )

    executed_modules = {
        "audit": True,
        "descriptive": len(descriptive) > 0,
        "temporal": len(temporal) > 0,
        "phases_and_changepoints": len(phases) > 0,
        "correlations": True,
        "control_vs_aging": run_Extended,
        "workload_adjusted": run_Extended,
        "robustness": run_Extended and len(robustness_map.get("warmup", [])) > 0,
        "replication_and_shorter_runs": run_Extended,
        "cross_metric_and_falsification": run_Extended,
        "final_report": run_Extended,
    }

    score = calculate_score(evidence, executed_modules=executed_modules)
    overall = classify_overall_campaign(evidence)
    write_summary(selected, evidence, score, overall=overall)

    if run_Extended:
        write_final_report(
            datasets=selected,
            audit=audit,
            temporal_rows=temporal,
            phase_rows=phases,
            cp_rows=change_points,
            comparison_rows=comparisons,
            effect_rows=effects,
            did_rows=dids,
            workload_rows=workload_adj,
            robustness_map=robustness_map,
            replication_rows=replications,
            shorter_rows=shorter_runs,
            cross_metric_rows=cross_metric,
            evidence=evidence,
            overall=overall,
            figures=figures,
        )

    code_hashes = {}
    for fname in ("prepare.py", "train.py", "program.md"):
        fpath = ROOT / fname
        if fpath.exists():
            code_hashes[fname] = hashlib.sha256(fpath.read_bytes()).hexdigest()

    metadata = {
        "analysis_version": ANALYSIS_VERSION,
        "profile": analysis_profile,
        "data_directory": str(DATA_DIR),
        "primary_directory": str(PRIMARY_DIR),
        "dataset_count": len(selected),
        "raw_data_modified": False,
        "new_experiment_executed": False,
        "primary_72h_priority": True,
        "code_sha256": code_hashes,
    }
    (ANALYSIS_DIR / "analysis_metadata.json").write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )

    result = {
        "valid": True,
        "analysis_version": ANALYSIS_VERSION,
        "analysis_profile": analysis_profile,
        "dataset_count": len(selected),
        "primary_72h_datasets": sum(d.priority == "primary" for d in selected),
        "supporting_datasets": sum(d.priority == "supporting" for d in selected),
        "temporal_analyses": len(temporal),
        "phase_analyses": len(phases),
        "change_point_analyses": len(change_points),
        "control_comparisons": len(comparisons),
        "did_analyses": len(dids),
        "workload_adjusted_analyses": len(workload_adj),
        "robustness_checks": len(robustness_map.get("warmup", [])),
        "replication_analyses": len(replications),
        "cross_metric_syntheses": len(cross_metric),
        "figures_generated": len(figures),
        "evidence_items": len(evidence),
        "evidence_for_aging_count": sum(
            e["preliminary_assessment"] in {"supports_aging", "weakly_supports_aging"}
            for e in evidence
        ),
        "evidence_against_aging_count": sum(
            e["preliminary_assessment"] in {"against_aging", "weakly_against_aging"}
            for e in evidence
        ),
        "overall_classification": overall["overall_classification"],
        "confidence_level": overall["confidence_level"],
        "analysis_coverage": score["analysis_coverage"],
        "aging_confirmed": False,
        "aging_score": None,
        "raw_data_modified": False,
        "new_experiment_executed": False,
        "analysis_dir": str(ANALYSIS_DIR),
    }

    (ANALYSIS_DIR / "evaluation.json").write_text(
        json.dumps(result, indent=2),
        encoding="utf-8",
    )

    if output is not None and output.resolve() != ANALYSIS_DIR.resolve():
        (output / "last_evaluation.json").write_text(
            json.dumps(result, indent=2),
            encoding="utf-8",
        )

    return result


if __name__ == "__main__":
    result = evaluate()

    print(f"analysis_dir: {result['analysis_dir']}")
    print(f"valid: {str(result['valid']).lower()}")
    print(f"primary_72h_datasets: {result['primary_72h_datasets']}")
    print(f"supporting_datasets: {result['supporting_datasets']}")
    print(f"temporal_analyses: {result['temporal_analyses']}")
    print(f"control_comparisons: {result['control_comparisons']}")
    print(f"robustness_checks: {result['robustness_checks']}")
    print(f"evidence_items: {result['evidence_items']}")
    print(f"overall_classification: {result['overall_classification']}")
    print(f"analysis_coverage: {result['analysis_coverage']:.4f}")
    print("aging_confirmed: false")