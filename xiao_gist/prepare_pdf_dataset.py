"""
Converte o corpus do v6 (data/pdfs/, 246 artigos) num dataset no formato do
GIST, para rodar o mesmo protocolo de Xiao et al. nos dois conjuntos.

Etapas (reaproveitando o código do v6):
  1. extrai e divide os PDFs em chunks (pdf_utils.load_and_chunk_pdfs:
     350 palavras, sobreposição de 50);
  2. gera os embeddings com all-MiniLM-L6-v2, normalizados (embeddings.py);
  3. embute as consultas de domínio (data/queries.json, queryset.py);
  4. grava em data/datasets/pdfs/:
        pdfs_base.fvecs      N x 384   (um vetor por chunk)
        pdfs_query.fvecs     60 x 384
        pdfs_chunks.jsonl    doc_id, chunk_id, source de cada linha da base
        pdfs_info.json       modelo, contagens, data
     A verdade exata (pdfs_groundtruth) é calculada na 1ª execução do
     experimento por força bruta (datasets.load).

Com vetores normalizados, distância L2 e cosseno ordenam igual, então o
experimento usa L2 nos dois datasets.

Uso (no notebook, com internet na 1ª vez para baixar o modelo, ~80 MB):
    python -m xiao_gist.prepare_pdf_dataset
    python -m xiao_gist.prepare_pdf_dataset --pdf-dir data/pdfs --out data/datasets/pdfs

--mock usa o embedder de hashing do v6 (sem semântica): SÓ para testar o
pipeline sem baixar o modelo; os resultados não têm valor.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xiao_gist import datasets  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf-dir", default=os.path.join(ROOT, "data", "pdfs"))
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "datasets", "pdfs"))
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--mock", action="store_true", help="embedder falso, só para testar o pipeline")
    ap.add_argument("--limit-pdfs", type=int, default=0, help="usar só os primeiros N PDFs (teste)")
    a = ap.parse_args()

    os.chdir(ROOT)  # os módulos do v6 usam caminhos relativos à raiz
    import embeddings  # noqa: E402
    import pdf_utils  # noqa: E402
    import queryset  # noqa: E402
    from config import EMBEDDING_MODEL_NAME  # noqa: E402

    pdf_dir = a.pdf_dir
    if a.limit_pdfs:
        import tempfile
        from pathlib import Path
        tmp = tempfile.mkdtemp(prefix="pdfs_subset_")
        for p in sorted(Path(pdf_dir).glob("*.pdf"))[: a.limit_pdfs]:
            os.symlink(p.resolve(), os.path.join(tmp, p.name))
        pdf_dir = tmp

    t0 = time.time()
    records = pdf_utils.load_and_chunk_pdfs(pdf_dir)
    if not records:
        raise SystemExit(f"nenhum chunk extraído de {pdf_dir}")
    emb = embeddings.get_embedder(use_mock=a.mock)

    texts = [r["text"] for r in records]
    vecs, kept = [], []
    print(f"[pdfs] gerando embeddings de {len(texts)} chunks...", flush=True)
    for i in range(0, len(texts), a.batch):
        chunk = texts[i:i + a.batch]
        try:
            out = emb.encode(chunk)
            vecs.extend(out)
            kept.extend(range(i, i + len(chunk)))
        except Exception:
            for j, t in enumerate(chunk):  # isola o chunk com texto malformado
                try:
                    vecs.append(emb.encode([t])[0])
                    kept.append(i + j)
                except Exception as exc:
                    print(f"[pdfs]   pulando {records[i + j]['source']}#{records[i + j]['chunk_id']}: {exc}")
        if (i // a.batch) % 20 == 0:
            print(f"[pdfs]   {min(i + a.batch, len(texts))}/{len(texts)}", flush=True)
    base = np.asarray(vecs, dtype=np.float32)
    base /= np.linalg.norm(base, axis=1, keepdims=True).clip(min=1e-12)

    qtexts = queryset.load_query_texts()
    queries = np.asarray(emb.encode(qtexts), dtype=np.float32)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True).clip(min=1e-12)

    os.makedirs(a.out, exist_ok=True)
    datasets.write_fvecs(os.path.join(a.out, "pdfs_base.fvecs"), base)
    datasets.write_fvecs(os.path.join(a.out, "pdfs_query.fvecs"), queries)
    with open(os.path.join(a.out, "pdfs_chunks.jsonl"), "w") as f:
        for row, k in enumerate(kept):
            r = records[k]
            f.write(json.dumps({"row": row, "doc_id": r["doc_id"], "chunk_id": r["chunk_id"],
                                "source": r["source"]}) + "\n")
    for old in os.listdir(a.out):  # verdade exata antiga não vale para a base nova
        if old.startswith("gt_n"):
            os.remove(os.path.join(a.out, old))
    info = {
        "model": "MOCK (hashing, sem semântica)" if a.mock else EMBEDDING_MODEL_NAME,
        "n_pdfs": len({records[k]["doc_id"] for k in kept}), "n_chunks": int(len(base)),
        "n_skipped": len(records) - len(kept), "dim": int(base.shape[1]), "n_queries": int(len(queries)),
        "normalized": True, "distance_used_in_experiment": "L2 (equivalente ao cosseno com vetores normalizados)",
        "created_at": datetime.now(timezone.utc).isoformat(), "seconds": round(time.time() - t0, 1),
    }
    with open(os.path.join(a.out, "pdfs_info.json"), "w") as f:
        json.dump(info, f, indent=2)
    print(f"[pdfs] pronto: {info}")


if __name__ == "__main__":
    main()
