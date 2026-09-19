"""
Leitura do endpoint /telemetry do Qdrant — estado interno por segmento.

POR QUE ISSO IMPORTA METODOLOGICAMENTE:
A API pública de coleção (`get_collection`) só dá contagens agregadas, e por
isso `indexed_vector_excess = indexed_vectors_count - points_count` era, até
aqui, um indicador cuja leitura como "versões antigas aguardando compactação"
permanecia INTERPRETAÇÃO, não medição.

O endpoint /telemetry com `details_level` alto expõe, por segmento:

    num_deleted_vectors          vetores marcados como deletados ainda presentes
    num_deleted_deferred_points  pontos deletados com remoção adiada
    num_indexed_vectors          vetores efetivamente no índice HNSW
    segment_type                 "plain" (sem índice HNSW) ou "indexed"
    ram_usage_bytes / disk_usage_bytes

e, no nível do shard, `total_optimized_points` — contador CUMULATIVO de pontos
processados pelo otimizador desde o início do processo.

`num_deleted_vectors` é a medição mais direta de estado residual que a API
oferece. Com ela é possível **testar** a interpretação do excess, em vez de
assumi-la: se as duas séries se movem juntas, a leitura de resíduo fica
sustentada empiricamente; se divergem, a interpretação precisa ser revista —
e isso é um resultado por si só.

`total_optimized_points` é uma métrica nova de "custo de manutenção acumulado":
cresce monotonicamente e mede quanto trabalho o churn impôs ao otimizador,
algo que nenhuma das métricas anteriores capturava.

LIMITE CONHECIDO: o formato do /telemetry não é uma API estável documentada e
pode mudar entre versões do Qdrant. Por isso todo o parsing aqui é defensivo —
qualquer falha devolve campos vazios em vez de derrubar uma execução de 24h.
Registre a versão do Qdrant junto dos dados (run_metadata.py já faz isso).
"""
import json
import urllib.request

import config

EMPTY = {
    "deleted_vectors_total": None,
    "deleted_deferred_total": None,
    "indexed_vectors_in_segments": None,
    "plain_segments": None,
    "indexed_segments": None,
    "total_optimized_points": None,
    "segment_ram_mb": None,
    "segment_disk_mb": None,
}


def _as_list(x):
    """O telemetry às vezes traz dict com chaves numéricas, às vezes lista."""
    if x is None:
        return []
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        return list(x.values())
    return []


def fetch(host: str = None, port: int = None, timeout: float = 5.0,
          collection: str = None, details_level: int = 6) -> dict:
    """Retorna as métricas de segmento da coleção, ou EMPTY se indisponível."""
    host = host or config.QDRANT_HOST
    port = port or config.QDRANT_PORT
    collection = collection or config.COLLECTION_NAME
    url = f"http://{host}:{port}/telemetry?details_level={details_level}"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            payload = json.load(r)
    except Exception:
        return dict(EMPTY)

    try:
        result = payload.get("result", {})
        cols = result.get("collections")
        if isinstance(cols, dict) and "collections" in cols:
            cols = cols["collections"]
        cols = _as_list(cols)

        target = None
        for c in cols:
            if not isinstance(c, dict):
                continue
            if c.get("id") == collection or c.get("name") == collection:
                target = c
                break
        if target is None and cols:
            target = cols[0]  # instalação de coleção única
        if target is None:
            return dict(EMPTY)

        out = dict(EMPTY)
        optimized, deleted, deferred, indexed_v = 0, 0, 0, 0
        plain_n, indexed_n, ram, disk = 0, 0, 0, 0
        saw_segment = False

        for shard in _as_list(target.get("shards")):
            local = shard.get("local") if isinstance(shard, dict) else None
            if not isinstance(local, dict):
                continue
            if isinstance(local.get("total_optimized_points"), (int, float)):
                optimized += local["total_optimized_points"]
            for seg in _as_list(local.get("segments")):
                info = seg.get("info") if isinstance(seg, dict) else None
                if not isinstance(info, dict):
                    continue
                saw_segment = True
                deleted += info.get("num_deleted_vectors") or 0
                deferred += info.get("num_deleted_deferred_points") or 0
                indexed_v += info.get("num_indexed_vectors") or 0
                ram += info.get("ram_usage_bytes") or 0
                disk += info.get("disk_usage_bytes") or 0
                if str(info.get("segment_type", "")).lower() == "plain":
                    plain_n += 1
                else:
                    indexed_n += 1

        if not saw_segment:
            return dict(EMPTY)

        out.update({
            "deleted_vectors_total": deleted,
            "deleted_deferred_total": deferred,
            "indexed_vectors_in_segments": indexed_v,
            "plain_segments": plain_n,
            "indexed_segments": indexed_n,
            "total_optimized_points": optimized,
            "segment_ram_mb": round(ram / 1e6, 3) if ram else 0.0,
            "segment_disk_mb": round(disk / 1e6, 3) if disk else 0.0,
        })
        return out
    except Exception:
        return dict(EMPTY)


FIELDS = list(EMPTY.keys())


if __name__ == "__main__":
    print(json.dumps(fetch(), indent=2))
