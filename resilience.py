"""
Wrapper genérico pra tornar chamadas ao Qdrant resilientes a timeouts/erros
transitórios de rede. Sem isso, um único timeout no meio de uma execução de
horas derruba o processo inteiro e descarta os dados já coletados — inaceitável
numa rodada de 24h.

Não silencia o problema: cada retry é logado no console, e uma falha definitiva
(depois de esgotar as tentativas) é reportada pra quem chamou decidir o que
fazer — normalmente registrar uma linha de erro no CSV e seguir em frente, não
travar o processo inteiro.
"""
import time
from qdrant_client.http.exceptions import ResponseHandlingException


class CallFailed(Exception):
    """Levantada quando todas as tentativas de retry falharam."""
    pass


def retry_call(fn, *args, max_retries=3, base_delay=1.5, label="", **kwargs):
    last_exc = None
    for attempt in range(1, max_retries + 1):
        try:
            return fn(*args, **kwargs)
        except ResponseHandlingException as e:
            last_exc = e
            if attempt == max_retries:
                break
            wait = base_delay * attempt
            print(f"[resilience] timeout/error on '{label}' (attempt {attempt}/{max_retries}): {e} - retrying in {wait:.1f}s")
            time.sleep(wait)
    print(f"[resilience] PERMANENT FAILURE on '{label}' after {max_retries} attempts: {last_exc}")
    raise CallFailed(f"{label}: {last_exc}") from last_exc
