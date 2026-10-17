"""
Leitura do arquivo de índice do hnswlib (saveIndex) para métricas
estruturais do grafo, na definição do artigo de Xiao et al.:

    ponto inalcançável = tem arestas de saída, mas nenhuma de entrada em
    nenhuma camada (Definição 1, §III-A).

Formato (hnswalg.h, saveIndexNoExceptions):
    size_t offsetLevel0, max_elements, cur_element_count, size_data_per_element,
           label_offset, offsetData
    int    maxlevel
    uint32 enterpoint_node
    size_t maxM, maxM0, M
    double mult
    size_t ef_construction
    bloco nível 0: cur_element_count x size_data_per_element bytes
        [uint32 cabeçalho: 16 bits = nº de vizinhos, byte 2 = marca de deletado]
        [maxM0 x uint32 vizinhos][vetor][label size_t]
    para cada elemento: uint32 linkListSize + linkListSize bytes
        (níveis 1..L, cada um [uint32 contagem][maxM x uint32])
"""
from __future__ import annotations

import struct
from collections import deque

import numpy as np

_HDR = struct.Struct("<6Q i I 3Q d Q")
DELETE_MARK = 0x01


def load(path: str) -> dict:
    with open(path, "rb") as f:
        raw = f.read(_HDR.size)
        (off0, max_el, cur, size_el, label_off, off_data, maxlevel, ep,
         max_m, max_m0, m, mult, efc) = _HDR.unpack(raw)
        lvl0 = np.fromfile(f, dtype=np.uint8, count=cur * size_el).reshape(cur, size_el)
        upper = []
        for _ in range(cur):
            (sz,) = struct.unpack("<I", f.read(4))
            upper.append(f.read(sz) if sz else b"")
    hdr = lvl0[:, :4].copy().view(np.uint32).ravel()
    counts0 = (hdr & 0xFFFF).astype(np.int64)
    deleted = ((lvl0[:, 2] & DELETE_MARK) != 0)
    links0 = lvl0[:, 4:4 + 4 * max_m0].copy().view(np.uint32)
    labels = lvl0[:, label_off:label_off + 8].copy().view(np.uint64).ravel()
    return {
        "n": cur, "entry": ep, "maxlevel": maxlevel, "max_m": max_m, "max_m0": max_m0,
        "counts0": counts0, "links0": links0, "deleted": deleted, "labels": labels, "upper": upper,
    }


def _upper_links(g, i):
    """Lista de (nível, vizinhos) dos níveis >= 1 do elemento i."""
    blob = g["upper"][i]
    if not blob:
        return []
    per = 4 * (g["max_m"] + 1)
    out = []
    for lvl in range(len(blob) // per):
        chunk = np.frombuffer(blob, dtype=np.uint32, count=g["max_m"] + 1, offset=lvl * per)
        cnt = int(chunk[0] & 0xFFFF)
        out.append((lvl + 1, chunk[1:1 + cnt]))
    return out


def metrics(path: str) -> dict:
    g = load(path)
    n = g["n"]
    active = ~g["deleted"]
    indeg = np.zeros(n, dtype=np.int64)
    indeg0 = np.zeros(n, dtype=np.int64)
    # nível 0 (arestas de pontos ativos e deletados contam como arestas do grafo;
    # o hnswlib percorre deletados na busca)
    mask = np.arange(g["max_m0"])[None, :] < g["counts0"][:, None]
    targets0 = g["links0"][mask]
    np.add.at(indeg0, targets0, 1)
    indeg += indeg0
    adj_upper = {}
    for i in range(n):
        for lvl, nb in _upper_links(g, i):
            if len(nb):
                np.add.at(indeg, nb, 1)
                adj_upper.setdefault(lvl, {})[i] = nb
    ep = g["entry"]
    no_in = (indeg == 0) & active
    no_in[ep] = False
    has_out = g["counts0"] > 0

    # BFS a partir do ponto de entrada: desce pelos níveis superiores e
    # percorre o nível 0 inteiro (equivale à busca com ef = N do código do Xiao)
    seen = np.zeros(n, dtype=bool)
    seen[ep] = True
    frontier = [ep]
    for lvl in range(g["maxlevel"], 0, -1):
        adj = adj_upper.get(lvl, {})
        q = deque(frontier)
        while q:
            u = q.popleft()
            for v in adj.get(u, ()):
                if not seen[v]:
                    seen[v] = True
                    q.append(int(v))
        frontier = list(np.flatnonzero(seen))
    q = deque(np.flatnonzero(seen).tolist())
    links0, counts0 = g["links0"], g["counts0"]
    while q:
        u = q.popleft()
        for v in links0[u, :counts0[u]]:
            if not seen[v]:
                seen[v] = True
                q.append(int(v))

    n_active = int(active.sum())
    return {
        "struct_n_active": n_active,
        "struct_n_deleted_slots": int((~active).sum()),
        "struct_unreach_indeg0": int((no_in & has_out).sum()),
        "struct_unreach_indeg0_rate": round(int((no_in & has_out).sum()) / max(n_active, 1), 7),
        "struct_unreach_bfs": int((active & ~seen).sum()),
        "struct_unreach_bfs_rate": round(int((active & ~seen).sum()) / max(n_active, 1), 7),
        "struct_indeg0_mean": round(float(indeg0[active].mean()), 4),
        "struct_indeg0_p5": float(np.percentile(indeg0[active], 5)),
        "struct_frac_indeg0_le1": round(float((indeg0[active] <= 1).mean()), 6),
        "struct_outdeg0_mean": round(float(counts0[active].mean()), 4),
        "struct_maxlevel": int(g["maxlevel"]),
    }
