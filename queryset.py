"""
Carregamento do conjunto fixo de consultas de domínio.

Usado pelo workload.py (série de latência) e pelo collector.py (recall@k).
Os dois processos carregam o MESMO arquivo, então medem sobre o mesmo
conjunto de consultas — no v5 cada um gerava texto sintético aleatório por
conta própria, o que tornava as duas séries incomparáveis entre si e ambas
desconexas do corpus real.

Por que consultas fixas e de domínio:
  - fixas: permite perguntar "a MESMA consulta ficou mais lenta?", em vez de
    misturar consultas diferentes na mesma série temporal;
  - de domínio: um embedding de texto aleatório cai numa região arbitrária do
    espaço vetorial, e o top-k devolvido é praticamente insensível ao estado
    do índice. Consultas reais do corpus é que exercitam a vizinhança densa
    do grafo HNSW, onde a degradação estrutural se manifestaria.
"""
import json
import os

import config


class QuerySetError(Exception):
    pass


def load_query_texts(path: str = None):
    path = path or config.QUERY_SET_FILE
    if not os.path.exists(path):
        raise QuerySetError(
            f"conjunto de consultas não encontrado em '{path}'. Ele faz parte do "
            f"experimento (não é gerado automaticamente) — restaure o arquivo do "
            f"repositório ou aponte config.QUERY_SET_FILE para o caminho correto."
        )
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    queries = data.get("queries") or []
    if not queries:
        raise QuerySetError(f"'{path}' não contém nenhuma consulta em 'queries'.")
    return queries


def build_query_set(embedder, n: int, path: str = None):
    """Retorna as n primeiras consultas já embutidas, na ordem do arquivo.

    A ordem é determinística (não sorteia), então duas execuções do mesmo
    cenário usam exatamente as mesmas consultas nos mesmos query_id.
    """
    texts = load_query_texts(path)
    if n > len(texts):
        raise QuerySetError(
            f"pedidas {n} consultas, mas o conjunto tem apenas {len(texts)}. "
            f"Adicione mais consultas em '{path or config.QUERY_SET_FILE}' ou reduza o parâmetro."
        )
    chosen = texts[:n]
    vectors = embedder.encode(chosen)
    return [{"query_id": i, "text": t, "vector": v}
            for i, (t, v) in enumerate(zip(chosen, vectors))]
