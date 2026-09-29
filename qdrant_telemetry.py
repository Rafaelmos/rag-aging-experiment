"""
Leitura do endpoint /telemetry do Qdrant — estado interno por shard e segmento.

POR QUE ISSO IMPORTA METODOLOGICAMENTE:
A API pública de coleção (`get_collection`) só dá contagens agregadas. Com o
/telemetry é possível TESTAR a leitura do `indexed_vector_excess` em vez de
assumi-la, e observar diretamente o subsistema que produz o resíduo.

VALIDADO NO SMOKE TEST (2026-09-19, Qdrant 1.19.1, C2, 54 polls):
`indexed_vector_excess` (API pública) vs `num_deleted_vectors` (telemetry):
Pearson r = 0,9976, valores idênticos em 38/54 polls, ajuste sem intercepto
1,0149. As diferenças residuais são defasagem de amostragem entre duas
chamadas HTTP com churn em andamento.

CAMPOS DESTA VERSÃO (1.19.1) — verificados com telemetry_probe.py:

  nível de SHARD (local):
    total_optimized_points      cumulativo desde o start do PROCESSO
    num_points / num_vectors    a diferença é o mesmo excedente, 3ª fonte
    vectors_size_bytes          tamanho dos vetores
    payloads_size_bytes         tamanho dos payloads
    optimizations.count         execuções do otimizador (cumulativo)
    optimizations.fail_count    execuções que NÃO completaram (cumulativo)
    optimizations.log[]         histórico nomeado: "vacuum", "indexing", ...
    update_queue.length         profundidade da fila de atualizações
    update_queue.op_num         operações processadas (cumulativo)

  nível de SEGMENTO (info):
    num_deleted_vectors         medição direta de resíduo
    num_indexed_vectors         vetores no índice HNSW
    num_deferred_points         pontos com processamento adiado
    vectors_size_bytes          populado
    payloads_size_bytes         populado
    segment_type                "plain" | "indexed"

CAMPOS QUE NÃO SERVEM NESTA VERSÃO, e por quê:
    ram_usage_bytes   sempre 0 — payload_storage_io_backend = mmap, então o
                      Qdrant não contabiliza como RAM do segmento. Para
                      memória, use qdrant_rss_mb (nível de processo).
    disk_usage_bytes  sempre 0 — não populado na 1.19.1. Para disco, use
                      storage_disk_mb (du no bind mount) e os *_size_bytes.

CONTADORES CUMULATIVOS: total_optimized_points, opt_count, opt_fail_count,
opt_total_duration_s e update_op_num contam desde o START DO PROCESSO Qdrant,
e NÃO são zerados por `ingest.py --recreate`. Na análise use o delta em
relação ao primeiro poll do cenário (o run_experiment.sh reinicia o container
antes de cada cenário justamente para que essa linha de base seja limpa).

LIMITE CONHECIDO: o formato do /telemetry não é uma API estável documentada e
pode mudar entre versões. Todo o parsing aqui é defensivo — qualquer falha
devolve campos vazios em vez de derrubar uma execução de 24h. A versão do
Qdrant é registrada pelo run_metadata.py junto dos dados.
"""
import json
import urllib.request
from datetime import datetime, timezone

import config

EMPTY = {
    # --- resíduo (o indicador central) ---
    "deleted_vectors_total": None,
    "deleted_deferred_total": None,
    "deferred_points_total": None,
    "indexed_vectors_in_segments": None,
    # --- estrutura de segmentos ---
    "plain_segments": None,
    "indexed_segments": None,
    "segment_vectors_mb": None,
    "segment_payloads_mb": None,
    # --- shard: triangulação do excedente ---
    "shard_num_points": None,
    "shard_num_vectors": None,
    "shard_vector_excess": None,
    "shard_vectors_mb": None,
    "shard_payloads_mb": None,
    "indexed_only_excluded": None,
    # --- otimizador (custo de manutenção) ---
    "total_optimized_points": None,
    "opt_count": None,
    "opt_fail_count": None,
    "opt_fail_ratio": None,
    "opt_total_duration_s": None,
    "opt_avg_duration_ms": None,
    "opt_max_duration_ms": None,
    # --- eventos novos do otimizador desde o poll anterior ---
    "opt_new_vacuum": None,
    "opt_new_indexing": None,
    "opt_new_other": None,
    # --- contrapressão ---
    "update_queue_length": None,
    "update_op_num": None,
}

FIELDS = list(EMPTY.keys())


def _as_list(x):
    """O telemetry às vezes traz dict com chaves numéricas, às vezes lista."""
    if x is None:
        return []
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        return list(x.values())
    return []


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _parse_ts(s):
    """ISO8601 do Qdrant, com precisão de nanossegundos que o Python não aceita."""
    if not isinstance(s, str):
        return None
    try:
        s = s.rstrip("Z")
        if "." in s:
            head, frac = s.split(".", 1)
            frac = "".join(ch for ch in frac if ch.isdigit())[:6]  # microssegundos
            s = f"{head}.{frac}"
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
    except Exception:
        return None


def new_state() -> dict:
    """Estado entre chamadas, para contar eventos NOVOS do otimizador."""
    return {"last_event_ts": None}


def fetch(host: str = None, port: int = None, timeout: float = 5.0,
          collection: str = None, details_level: int = 6, state: dict = None) -> dict:
    """Métricas de shard e segmento da coleção, ou EMPTY se indisponível.

    `state` (de new_state()) permite contar quantas operações do otimizador
    ocorreram DESDE A CHAMADA ANTERIOR, por nome. Sem ele, as colunas
    opt_new_* ficam vazias. É isso que permite casar uma queda do
    indexed_vector_excess com um evento de vacuum observado, em vez de
    inferir que o otimizador passou.
    """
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
        return _parse(payload, collection, state)
    except Exception:
        return dict(EMPTY)


def _parse(payload, collection, state):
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

    # acumuladores de segmento
    deleted = deferred_del = deferred_pts = indexed_v = 0
    plain_n = indexed_n = 0
    seg_vec_b = seg_pay_b = 0
    saw_segment = False

    # acumuladores de shard
    optimized = shard_pts = shard_vecs = 0
    shard_vec_b = shard_pay_b = 0
    excluded = 0
    opt_count = opt_fail = opt_total_us = 0
    opt_avg_us = opt_max_us = 0.0
    q_len = q_ops = 0
    saw_shard = False

    # eventos novos do log do otimizador
    prev_ts = (state or {}).get("last_event_ts")
    max_ts = prev_ts
    new_counts = {"vacuum": 0, "indexing": 0, "other": 0}

    for shard in _as_list(target.get("shards")):
        local = shard.get("local") if isinstance(shard, dict) else None
        if not isinstance(local, dict):
            continue
        saw_shard = True

        optimized += _num(local.get("total_optimized_points")) or 0
        shard_pts += _num(local.get("num_points")) or 0
        shard_vecs += _num(local.get("num_vectors")) or 0
        shard_vec_b += _num(local.get("vectors_size_bytes")) or 0
        shard_pay_b += _num(local.get("payloads_size_bytes")) or 0

        excl = local.get("indexed_only_excluded_vectors")
        if isinstance(excl, dict):
            excluded += sum(v for v in excl.values() if isinstance(v, (int, float)))

        q = local.get("update_queue")
        if isinstance(q, dict):
            q_len += _num(q.get("length")) or 0
            q_ops += _num(q.get("op_num")) or 0

        opts = local.get("optimizations")
        if isinstance(opts, dict):
            stats = opts.get("optimizations")
            if isinstance(stats, dict):
                opt_count += _num(stats.get("count")) or 0
                opt_fail += _num(stats.get("fail_count")) or 0
                opt_total_us += _num(stats.get("total_duration_micros")) or 0
                opt_avg_us = max(opt_avg_us, _num(stats.get("avg_duration_micros")) or 0)
                opt_max_us = max(opt_max_us, _num(stats.get("max_duration_micros")) or 0)
            for entry in _as_list(opts.get("log")):
                if not isinstance(entry, dict):
                    continue
                ts = _parse_ts(entry.get("end_at")) or _parse_ts(entry.get("start_at"))
                if ts is None:
                    continue
                if max_ts is None or ts > max_ts:
                    max_ts = ts
                if prev_ts is not None and ts > prev_ts:
                    name = str(entry.get("name", "")).lower()
                    key = name if name in ("vacuum", "indexing") else "other"
                    new_counts[key] += 1

        for seg in _as_list(local.get("segments")):
            info = seg.get("info") if isinstance(seg, dict) else None
            if not isinstance(info, dict):
                continue
            saw_segment = True
            deleted += _num(info.get("num_deleted_vectors")) or 0
            deferred_del += _num(info.get("num_deleted_deferred_points")) or 0
            deferred_pts += _num(info.get("num_deferred_points")) or 0
            indexed_v += _num(info.get("num_indexed_vectors")) or 0
            seg_vec_b += _num(info.get("vectors_size_bytes")) or 0
            seg_pay_b += _num(info.get("payloads_size_bytes")) or 0
            if str(info.get("segment_type", "")).lower() == "plain":
                plain_n += 1
            else:
                indexed_n += 1

    if not (saw_segment or saw_shard):
        return dict(EMPTY)

    if state is not None:
        state["last_event_ts"] = max_ts

    mb = lambda b: round(b / 1e6, 3)
    out.update({
        "deleted_vectors_total": deleted,
        "deleted_deferred_total": deferred_del,
        "deferred_points_total": deferred_pts,
        "indexed_vectors_in_segments": indexed_v,
        "plain_segments": plain_n,
        "indexed_segments": indexed_n,
        "segment_vectors_mb": mb(seg_vec_b),
        "segment_payloads_mb": mb(seg_pay_b),
        "shard_num_points": shard_pts,
        "shard_num_vectors": shard_vecs,
        "shard_vector_excess": shard_vecs - shard_pts,
        "shard_vectors_mb": mb(shard_vec_b),
        "shard_payloads_mb": mb(shard_pay_b),
        "indexed_only_excluded": excluded,
        "total_optimized_points": optimized,
        "opt_count": opt_count,
        "opt_fail_count": opt_fail,
        "opt_fail_ratio": round(opt_fail / opt_count, 5) if opt_count else None,
        "opt_total_duration_s": round(opt_total_us / 1e6, 3),
        "opt_avg_duration_ms": round(opt_avg_us / 1000.0, 3),
        "opt_max_duration_ms": round(opt_max_us / 1000.0, 3),
        # None no primeiro poll (não há janela anterior), inteiro depois
        "opt_new_vacuum": new_counts["vacuum"] if prev_ts is not None else None,
        "opt_new_indexing": new_counts["indexing"] if prev_ts is not None else None,
        "opt_new_other": new_counts["other"] if prev_ts is not None else None,
        "update_queue_length": q_len,
        "update_op_num": q_ops,
    })
    return out


if __name__ == "__main__":
    import time
    st = new_state()
    print(json.dumps(fetch(state=st), indent=2))
    print("\n--- segunda leitura em 5s (mostra opt_new_*) ---")
    time.sleep(5)
    print(json.dumps(fetch(state=st), indent=2))
