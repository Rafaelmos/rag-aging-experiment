"""Gera PDFs sintéticos só para testar o pipeline sem documentos reais."""
import random
from pathlib import Path
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

TOPICS = ["software aging", "concept drift", "bancos vetoriais", "índices HNSW",
          "sistemas RAG", "MLOps", "detecção de anomalias", "séries temporais"]


def make_pdf(path: Path, title: str, n_paragraphs: int = 8):
    doc = SimpleDocTemplate(str(path), pagesize=letter)
    styles = getSampleStyleSheet()
    story = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
    for _ in range(n_paragraphs):
        topic = random.choice(TOPICS)
        body = (f"Este é um parágrafo sintético sobre {topic}, gerado apenas para "
                f"validar a extração de texto, o chunking e a indexação no pipeline "
                f"de teste. ") * 6
        story.append(Paragraph(body, styles["Normal"]))
        story.append(Spacer(1, 8))
    doc.build(story)


if __name__ == "__main__":
    out_dir = Path("./data/pdfs")
    out_dir.mkdir(parents=True, exist_ok=True)
    n = 12
    for i in range(n):
        make_pdf(out_dir / f"doc_{i:03d}.pdf", f"Documento sintético {i:03d}")
    print(f"{n} PDFs sintéticos gerados em {out_dir}")
