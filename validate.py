"""
Validação do estado do índice antes de iniciar um cenário.

Por que isso importa: se o workload começar enquanto o otimizador ainda está
indexando (status=yellow, indexed_vectors_count < points_count), os primeiros
minutos da série temporal refletem o fim da indexação inicial, não o efeito do
workload — e `indexed_vector_excess`, que é o indicador mais sensível, começa
negativo. Este script espera o índice estabilizar antes de liberar a execução.

Uso:
    python validate.py                 # espera até ~5 min pelo estado pronto
    python validate.py --timeout 600   # espera mais, em corpus grande
"""
import argparse
import sys
import time

import config
from ingest import get_client


def wait_ready(timeout_seconds: float = 300, poll_seconds: float = 5.0) -> bool:
    client = get_client()
    deadline = time.time() + timeout_seconds
    print(f"[validate] waiting for index to become ready at {config.QDRANT_HOST}:{config.QDRANT_PORT}"
          f"/{config.COLLECTION_NAME} (timeout {timeout_seconds:.0f}s)...")
    while True:
        info = client.get_collection(config.COLLECTION_NAME)
        status = str(info.status)
        excess = (info.indexed_vectors_count - info.points_count
                  if info.indexed_vectors_count is not None else None)
        ready = ("GREEN" in status.upper()) and (info.indexed_vectors_count == info.points_count)
        print(f"  points_count={info.points_count} "
              f"indexed_vectors_count={info.indexed_vectors_count} "
              f"excess={excess} segments={info.segments_count} status={status} "
              f"{'OK' if ready else '...'}")
        if ready:
            print("[validate] index ready - collector and workload can start.")
            return True
        if time.time() >= deadline:
            print("[validate] WARNING: index did not become ready within the timeout.")
            print("[validate] Starting now would contaminate the beginning of the time "
                  "series. Wait longer or inspect optimizer_status.")
            return False
        time.sleep(poll_seconds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validate index state before running a scenario.")
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args()
    sys.exit(0 if wait_ready(args.timeout) else 1)
