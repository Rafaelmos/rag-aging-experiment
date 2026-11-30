"""
Operações no Weaviate (cliente Python v4, gRPC): coleção, carga,
delete/reinserção, busca e métricas Prometheus.

Ids: o Weaviate usa UUID; o ponto de id inteiro i vira UUID(int=i), e a busca
devolve o UUID, de onde se recupera o inteiro. Assim o mesmo esquema de ids
do Xiao (i ↔ i+N) vale aqui.
"""
from __future__ import annotations

import time
import urllib.request
import uuid

import numpy as np
import weaviate
from weaviate.classes.config import Configure, VectorDistances
from weaviate.classes.query import Filter, MetadataQuery

from . import config


def U(i) -> uuid.UUID:
    return uuid.UUID(int=int(i))


def client():
    return weaviate.connect_to_local(
        host=config.WEAVIATE_HOST, port=config.WEAVIATE_HTTP_PORT, grpc_port=config.WEAVIATE_GRPC_PORT,
        additional_config=weaviate.classes.init.AdditionalConfig(
            timeout=weaviate.classes.init.Timeout(init=60, query=config.QDRANT_TIMEOUT_S, insert=config.QDRANT_TIMEOUT_S)),
    )


def create_collection(c, condition: str, distance: str | None = None) -> dict:
    """Parâmetros None (perfil padrao) não são enviados: vale o padrão do
    Weaviate (ef_construction 128, maxConnections 32, ef dinâmico)."""
    cond = config.WEAVIATE_CONDITIONS[condition]
    name = config.WEAVIATE_COLLECTION
    if c.collections.exists(name):
        c.collections.delete(name)
    distance = distance or config.DISTANCE_METRIC
    metric = VectorDistances.L2_SQUARED if distance == "l2" else VectorDistances.COSINE
    hnsw = dict(distance_metric=metric, ef_construction=config.HNSW_EF_CONSTRUCT,
                max_connections=config.HNSW_M, ef=config.SEARCH_EF,
                cleanup_interval_seconds=cond["cleanup_interval_seconds"])
    hnsw = {k: v for k, v in hnsw.items() if v is not None}
    c.collections.create(name, vector_config=Configure.Vectors.self_provided(
        vector_index_config=Configure.VectorIndex.hnsw(**hnsw)))
    out = {"profile": config.PROFILE, "hnsw": {k: (v.value if hasattr(v, "value") else v) for k, v in hnsw.items()},
           "condition": cond}
    try:  # configuração efetiva, com os padrões que o servidor preencheu
        out["effective"] = str(c.collections.get(name).config.get().vector_config)
    except Exception as exc:  # a medição não depende disto
        out["effective"] = {"error": str(exc)[:200]}
    return out


def is_self_match(dist: float) -> bool:
    """O resultado é o próprio vetor? l2-squared dá exatamente 0; em cosseno
    o float32 deixa um resíduo (~1e-7)."""
    if config.DISTANCE_METRIC == "l2":
        return dist == 0  # como sempre foi medido na campanha xiao
    return abs(dist) <= 1e-6


def col(c):
    return c.collections.get(config.WEAVIATE_COLLECTION)


def insert(c, ids: np.ndarray, vectors: np.ndarray) -> int:
    co = col(c)
    with co.batch.fixed_size(batch_size=config.WEAVIATE_BATCH, concurrent_requests=2) as b:
        for i, v in zip(ids, vectors):
            b.add_object(properties={}, vector=np.asarray(v, dtype=np.float32).tolist(), uuid=U(i))
    failed = co.batch.failed_objects
    if failed:
        raise RuntimeError(f"{len(failed)} objetos falharam na inserção; primeiro erro: {failed[0].message}")
    return 0


def delete(c, ids: np.ndarray, batch: int = 1000) -> None:
    co = col(c)
    for i in range(0, len(ids), batch):
        res = co.data.delete_many(where=Filter.by_id().contains_any([U(x) for x in ids[i:i + batch]]))
        if res.failed:
            raise RuntimeError(f"delete_many falhou em {res.failed} objetos")


def count(c) -> int:
    return col(c).aggregate.over_all(total_count=True).total_count


def search(c, vector, k: int):
    """Devolve (ids inteiros, distâncias). O ef usado é max(ef da coleção, k)."""
    r = col(c).query.near_vector(near_vector=np.asarray(vector, dtype=np.float32).tolist(), limit=k,
                                 return_properties=[], return_metadata=MetadataQuery(distance=True))
    ids = np.fromiter((o.uuid.int for o in r.objects), dtype=np.int64, count=len(r.objects))
    dist = np.fromiter((o.metadata.distance for o in r.objects), dtype=np.float64, count=len(r.objects))
    return ids, dist


def set_ef(c, ef: int | None) -> None:
    """ef None volta ao ef dinâmico do Weaviate (ef = -1, o padrão)."""
    from weaviate.classes.config import Reconfigure
    col(c).config.update(vector_config=Reconfigure.Vectors.update(
        vector_index_config=Reconfigure.VectorIndex.hnsw(ef=-1 if ef is None else ef)))


# --- métricas Prometheus ----------------------------------------------------

PROM_FIELDS = [
    "w_tombstones", "w_vector_index_size", "w_vector_index_operations", "w_tombstone_cleaned_total",
    "w_tombstone_reassign_neighbors_total", "w_tombstone_delete_list_size", "w_tombstone_cleanup_threads",
    "w_maintenance_ms", "go_heap_objects",
    "go_heap_alloc_mb", "go_heap_inuse_mb", "go_heap_idle_mb", "go_heap_released_mb", "go_sys_mb",
    "go_goroutines", "go_gc_count", "proc_resident_mb", "proc_open_fds", "w_object_count",
]

_PROM = {
    "vector_index_tombstones": ("w_tombstones", 1),
    "vector_index_size": ("w_vector_index_size", 1),
    "vector_index_operations": ("w_vector_index_operations", 1),
    "vector_index_tombstone_cleaned": ("w_tombstone_cleaned_total", 1),
    "tombstone_reassign_neighbors": ("w_tombstone_reassign_neighbors_total", 1),
    "tombstone_delete_list_size": ("w_tombstone_delete_list_size", 1),
    "go_memstats_heap_objects": ("go_heap_objects", 1),
    "vector_index_tombstone_cleanup_threads": ("w_tombstone_cleanup_threads", 1),
    "vector_index_maintenance_durations_ms_sum": ("w_maintenance_ms", 1),
    "go_memstats_heap_alloc_bytes": ("go_heap_alloc_mb", 1e-6),
    "go_memstats_heap_inuse_bytes": ("go_heap_inuse_mb", 1e-6),
    "go_memstats_heap_idle_bytes": ("go_heap_idle_mb", 1e-6),
    "go_memstats_heap_released_bytes": ("go_heap_released_mb", 1e-6),
    "go_memstats_sys_bytes": ("go_sys_mb", 1e-6),
    "go_goroutines": ("go_goroutines", 1),
    "go_gc_duration_seconds_count": ("go_gc_count", 1),
    "process_resident_memory_bytes": ("proc_resident_mb", 1e-6),
    "process_open_fds": ("proc_open_fds", 1),
    "object_count": ("w_object_count", 1),
}


def metrics() -> dict:
    out = {k: None for k in PROM_FIELDS}
    try:
        with urllib.request.urlopen(f"http://{config.WEAVIATE_HOST}:{config.WEAVIATE_METRICS_PORT}/metrics",
                                    timeout=30) as r:
            text = r.read().decode("utf-8", "replace")
    except Exception as exc:
        out["metrics_error"] = str(exc)[:200]
        return out
    cls = f'class_name="{config.WEAVIATE_COLLECTION}"'
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if "{" in line:
            name, _, rest = line.partition("{")
            labels, _, value = rest.partition("}")
            if "class_name=" in labels and cls not in labels:
                continue
        else:
            name, _, value = line.partition(" ")
        key = _PROM.get(name)
        if key is None:
            continue
        try:
            v = float(value.strip().split()[0]) * key[1]
        except ValueError:
            continue
        col_name = key[0]
        # métricas com vários rótulos (operação, shard...) são somadas
        out[col_name] = round((out[col_name] or 0) + v, 3)
    return out


def wait_tombstones_zero(timeout_s: float, poll_s: float = 1.0) -> tuple[float, bool]:
    t0 = time.time()
    while True:
        m = metrics()
        if (m.get("w_tombstones") or 0) == 0:
            return time.time() - t0, True
        if time.time() - t0 > timeout_s:
            return time.time() - t0, False
        time.sleep(poll_s)
