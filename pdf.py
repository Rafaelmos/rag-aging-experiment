from pathlib import Path

# Pasta onde estão os PDFs
pasta = Path("./data/pdfs")

# Pega todos os arquivos PDF
pdfs = sorted(pasta.glob("*.pdf"))

# Renomeia
for i, pdf in enumerate(pdfs):
    novo_nome = pasta / f"doc_{i:03d}.pdf"
    pdf.rename(novo_nome)

print(f"{len(pdfs)} PDFs renomeados com sucesso!")