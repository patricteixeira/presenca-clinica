"""Orçamento por processo para escritas e operações de alto custo."""

from threading import Lock


class RequestCapacity:
    """Reserva no máximo quatro das oito threads, até duas por origem."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._active: dict[str, int] = {}

    def reserve(self, source: str) -> bool:
        with self._lock:
            return self._try_reserve(source)

    def _try_reserve(self, source: str) -> bool:
        used = self._active.get(source, 0)
        if used >= 2 or sum(self._active.values()) >= 4:
            return False
        self._active[source] = used + 1
        return True

    def release(self, source: str) -> None:
        with self._lock:
            n = self._active.pop(source)
            self._active.update({source: n - 1} if n > 1 else {})
