"""
Diagnóstico do /telemetry: mostra quais campos o Qdrant desta versão realmente
expõe por segmento, e com que valores.

POR QUE EXISTE: no smoke test de 2026-09-19 (Qdrant 1.19.1) as colunas
`segment_ram_mb`, `segment_disk_mb` e `deleted_deferred_total` vieram zeradas
em todos os 54 polls, enquanto `num_deleted_vectors` e `num_indexed_vectors`
funcionaram. Duas explicações possíveis: (a) os campos existem mas o Qdrant
reporta 0 para segmentos mmap, ou (b) mudaram de nome e o parsing defensivo
do qdrant_telemetry.py está devolvendo o default silenciosamente.

O formato do /telemetry não é uma API estável documentada, então a única
forma de decidir é olhar o payload bruto desta versão.

Uso:
    python telemetry_probe.py              # resumo dos campos por segmento
    python telemetry_probe.py --raw        # despeja o JSON inteiro
    python telemetry_probe.py --raw > telemetry_raw.json
"""
import argparse
import json
import urllib.request

import config
from qdrant_telemetry import _as_list


def fetch_raw(details_level=6):
    url = f"http://{config.QDRANT_HOST}:{config.QDRANT_PORT}/telemetry?details_level={details_level}"
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", action="store_true", help="dump the whole JSON payload")
    ap.add_argument("--details-level", type=int, default=6)
    args = ap.parse_args()

    payload = fetch_raw(args.details_level)
    if args.raw:
        print(json.dumps(payload, indent=2))
        return

    result = payload.get("result", {})
    print(f"qdrant version : {result.get('app', {}).get('version')}")
    print(f"details_level  : {args.details_level}")

    cols = result.get("collections")
    if isinstance(cols, dict) and "collections" in cols:
        cols = cols["collections"]
    cols = _as_list(cols)
    print(f"collections    : {len(cols)}")

    target = None
    for c in cols:
        if isinstance(c, dict) and (c.get("id") == config.COLLECTION_NAME
                                    or c.get("name") == config.COLLECTION_NAME):
            target = c
            break
    if target is None and cols:
        target = cols[0]
    if target is None:
        print("nenhuma coleção encontrada no telemetry.")
        return

    for si, shard in enumerate(_as_list(target.get("shards"))):
        local = shard.get("local") if isinstance(shard, dict) else None
        if not isinstance(local, dict):
            continue
        print(f"\nshard {si} — chaves do nível local:")
        for k, v in local.items():
            if not isinstance(v, (dict, list)):
                print(f"    {k} = {v}")
            else:
                print(f"    {k} : <{type(v).__name__}>")

        segs = _as_list(local.get("segments"))
        print(f"\n  {len(segs)} segmento(s)")
        for gi, seg in enumerate(segs):
            info = seg.get("info") if isinstance(seg, dict) else None
            if not isinstance(info, dict):
                continue
            print(f"\n  --- segmento {gi} ---")
            print(f"      chaves de 'seg' (fora de info): "
                  f"{[k for k in seg.keys() if k != 'info']}")
            for k, v in sorted(info.items()):
                if isinstance(v, (dict, list)):
                    # imprime um nível a mais: ram/disk podem estar aninhados
                    print(f"      {k} : <{type(v).__name__}>")
                    if isinstance(v, dict):
                        for k2, v2 in list(v.items())[:12]:
                            mark = "  <<<" if ("ram" in str(k2).lower()
                                               or "disk" in str(k2).lower()
                                               or "size" in str(k2).lower()
                                               or "byte" in str(k2).lower()) else ""
                            print(f"          {k2} = "
                                  f"{v2 if not isinstance(v2,(dict,list)) else '<'+type(v2).__name__+'>'}{mark}")
                else:
                    mark = "  <<<" if ("ram" in k.lower() or "disk" in k.lower()
                                       or "size" in k.lower() or "byte" in k.lower()
                                       or "deleted" in k.lower()) else ""
                    print(f"      {k} = {v}{mark}")
            if gi >= 1:
                print(f"\n  (restam {len(segs) - gi - 1} segmento(s); "
                      f"use --raw para ver todos)")
                break


if __name__ == "__main__":
    main()
