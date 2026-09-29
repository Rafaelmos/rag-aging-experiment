"""
Extração de texto de PDFs e divisão em chunks (passagens) para indexação.
"""
import logging
import re
import time
from pathlib import Path
from pypdf import PdfReader

from config import CHUNK_SIZE_WORDS, CHUNK_OVERLAP_WORDS

# PDFs acadêmicos em LaTeX (fontes Computer Modern) frequentemente não têm
# mapeamento Unicode completo embutido. O pypdf avisa sobre isso via logging
# a cada fonte problemática — com centenas de fontes customizadas por PDF,
# isso vira ruído puro no console. Silenciado aqui; o problema de fundo (texto
# malformado) é tratado por sanitize_text() abaixo, não por esse aviso.
logging.getLogger("pypdf").setLevel(logging.ERROR)

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(text: str) -> str:
    """Remove caracteres que o pypdf pode extrair de forma malformada de fontes
    sem mapeamento Unicode completo (comum em PDFs LaTeX/Computer Modern) —
    surrogates soltos, bytes de controle. Sem isso, o tokenizer do
    sentence-transformers (Rust, exige UTF-8 válido) quebra com um erro genérico
    tipo "TextEncodeInput must be Union[...]" bem no meio de um ingest longo."""
    text = text.encode("utf-8", errors="ignore").decode("utf-8")
    text = _CONTROL_CHARS_RE.sub(" ", text)
    return text


def extract_text_from_pdf(pdf_path: str) -> str:
    reader = PdfReader(pdf_path)
    parts = []
    for page in reader.pages:
        t = page.extract_text() or ""
        parts.append(t)
    return sanitize_text("\n".join(parts))


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE_WORDS, overlap: int = CHUNK_OVERLAP_WORDS):
    """Chunking simples por contagem de palavras, com sobreposição."""
    words = text.split()
    if not words:
        return []
    chunks = []
    step = max(1, chunk_size - overlap)
    for start in range(0, len(words), step):
        chunk_words = words[start:start + chunk_size]
        if not chunk_words:
            break
        chunks.append(" ".join(chunk_words))
        if start + chunk_size >= len(words):
            break
    return chunks


def load_and_chunk_pdfs(pdf_dir: str):
    """
    Retorna lista de dicts: {"doc_id": str, "chunk_id": int, "text": str, "source": str}
    Um "documento" (PDF) vira N chunks — o que importa para o índice HNSW é o
    total de chunks, não o nº de PDFs.
    """
    records = []
    pdf_dir = Path(pdf_dir)
    paths = sorted(pdf_dir.glob("*.pdf"))
    total = len(paths)

    # Progresso explícito: esta etapa leva minutos num corpus de centenas de
    # PDFs e NÃO imprimia nada até terminar. Num script feito para rodar dias
    # sem supervisão, uma fase longa e muda leva o operador a achar que
    # travou e interromper uma execução que estava saudável.
    print(f"[ingest] lendo {total} PDF(s) de '{pdf_dir}'...", flush=True)
    t0 = time.time()
    step = max(1, total // 20)  # ~20 linhas de progresso, independente do total

    for n, pdf_path in enumerate(paths, 1):
        text = extract_text_from_pdf(str(pdf_path))
        chunks = chunk_text(text)
        for i, chunk in enumerate(chunks):
            records.append({
                "doc_id": pdf_path.stem,
                "chunk_id": i,
                "text": chunk,
                "source": pdf_path.name,
            })
        if n % step == 0 or n == total:
            elapsed = time.time() - t0
            eta = (elapsed / n) * (total - n)
            print(f"[ingest]   {n}/{total} PDFs  {len(records)} chunks  "
                  f"({elapsed:.0f}s decorridos, ~{eta:.0f}s restantes)", flush=True)
    return records
