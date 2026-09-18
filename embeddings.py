"""
Camada de embedding, com duas implementações intercambiáveis:

- SentenceTransformerEmbedder: embedding real (semântico). Usa esta no seu PC,
  onde há acesso à internet para baixar o modelo do Hugging Face na primeira
  execução (depois fica em cache local, ~80MB para o all-MiniLM-L6-v2).

- MockEmbedder: embedding determinístico (hashing), sem baixar nada. Serve só
  para validar a mecânica do pipeline (inserção/remoção/telemetria) offline.
  NÃO tem significado semântico — não use para medir recall de verdade.

Ambas implementam a mesma interface: .encode(list[str]) -> list[list[float]]
"""
import hashlib
import numpy as np

from config import EMBEDDING_DIM


class MockEmbedder:
    """Embedding determinístico via hashing, só para testes de mecânica/offline."""

    def __init__(self, dim: int = EMBEDDING_DIM):
        self.dim = dim

    def encode(self, texts):
        vectors = []
        for text in texts:
            # hash determinístico -> semente -> vetor pseudo-aleatório reprodutível
            seed = int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16) % (2**32)
            rng = np.random.default_rng(seed)
            v = rng.normal(size=self.dim)
            v = v / np.linalg.norm(v)
            vectors.append(v.tolist())
        return vectors


class SentenceTransformerEmbedder:
    """Embedding real via sentence-transformers. Requer internet na 1ª execução."""

    def __init__(self, model_name: str = None):
        from sentence_transformers import SentenceTransformer
        from config import EMBEDDING_MODEL_NAME
        self.model = SentenceTransformer(model_name or EMBEDDING_MODEL_NAME)

    def encode(self, texts):
        return self.model.encode(texts, show_progress_bar=False, normalize_embeddings=True).tolist()


def get_embedder(use_mock: bool = False):
    if use_mock:
        return MockEmbedder()
    return SentenceTransformerEmbedder()
