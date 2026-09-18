"""
Extração de texto de PDFs e divisão em chunks (passagens) para indexação.
"""
from pathlib import Path
from pypdf import PdfReader

from config import CHUNK_SIZE_WORDS, CHUNK_OVERLAP_WORDS


def extract_text_from_pdf(pdf_path: str) -> str:
    reader = PdfReader(pdf_path)
    parts = []
    for page in reader.pages:
        t = page.extract_text() or ""
        parts.append(t)
    return "\n".join(parts)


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
    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        text = extract_text_from_pdf(str(pdf_path))
        chunks = chunk_text(text)
        for i, chunk in enumerate(chunks):
            records.append({
                "doc_id": pdf_path.stem,
                "chunk_id": i,
                "text": chunk,
                "source": pdf_path.name,
            })
    return records
