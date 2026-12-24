"""Limitação de taxa em memória para reduzir abuso antes do banco."""

from __future__ import annotations

import hashlib
import hmac
import time
from collections import deque
from dataclasses import dataclass
from math import ceil
from threading import Lock
from typing import Callable


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Resultado da avaliação de limitação de taxa."""

    allowed: bool
    retry_after_seconds: int = 0


class InMemoryRateLimiter:
    """Controla volume por origem e por sessão sem tocar no banco."""

    def __init__(
        self,
        *,
        secret_key: str,
        window_seconds: int,
        source_limit: int,
        session_limit: int,
        write_source_limit: int,
        write_session_limit: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Inicializa os limites usados em cada janela curta."""
        clean = (secret_key or "").strip()
        if not clean:
            # C-04: o pepper "rate-limit" estático tornava as chaves dos buckets reversíveis.
            raise RuntimeError(
                "InMemoryRateLimiter exige APP_SECRET_KEY não-vazia para proteger as chaves de bucket."
            )
        self.secret_key = clean
        self.window_seconds = max(1, int(window_seconds))
        self.source_limit = int(source_limit)
        self.session_limit = int(session_limit)
        self.write_source_limit = int(write_source_limit)
        self.write_session_limit = int(write_session_limit)
        self.clock = clock
        self._events: dict[tuple[str, str], deque[float]] = {}
        self._lock = Lock()
        self._checks_since_cleanup = 0

    def check(
        self,
        *,
        source: str,
        session_token: str = "",
        method: str,
    ) -> RateLimitDecision:
        """Registra a requisição quando ela ainda cabe nos limites."""
        now = self.clock()
        buckets = self._buckets(
            source=source,
            session_token=session_token,
            method=method,
        )
        if not buckets:
            return RateLimitDecision(allowed=True)

        with self._lock:
            self._checks_since_cleanup += 1
            if self._checks_since_cleanup >= 1000:
                self._cleanup(now)
                self._checks_since_cleanup = 0

            queues: list[deque[float]] = []
            for bucket_type, bucket_key, limit in buckets:
                queue = self._events.setdefault((bucket_type, bucket_key), deque())
                self._prune(queue, now)
                if len(queue) >= limit:
                    return RateLimitDecision(
                        allowed=False,
                        retry_after_seconds=self._retry_after(queue, now),
                    )
                queues.append(queue)

            for queue in queues:
                queue.append(now)

        return RateLimitDecision(allowed=True)

    def _buckets(
        self,
        *,
        source: str,
        session_token: str,
        method: str,
    ) -> list[tuple[str, str, int]]:
        """Monta os contadores aplicáveis à requisição atual."""
        buckets: list[tuple[str, str, int]] = []
        source_key = self._hash_key("source", source.strip() or "unknown")
        session_key = (
            self._hash_key("session", session_token.strip())
            if session_token.strip()
            else ""
        )
        is_write = method.upper() not in {"GET", "HEAD", "OPTIONS"}

        self._append_bucket(buckets, "source", source_key, self.source_limit)
        if session_key:
            self._append_bucket(buckets, "session", session_key, self.session_limit)
        if is_write:
            self._append_bucket(buckets, "write_source", source_key, self.write_source_limit)
            if session_key:
                self._append_bucket(
                    buckets,
                    "write_session",
                    session_key,
                    self.write_session_limit,
                )
        return buckets

    def _append_bucket(
        self,
        buckets: list[tuple[str, str, int]],
        bucket_type: str,
        bucket_key: str,
        limit: int,
    ) -> None:
        """Adiciona um contador ativo."""
        if limit > 0:
            buckets.append((bucket_type, bucket_key, limit))

    def _hash_key(self, label: str, value: str) -> str:
        """Protege origem e sessão contra exposição em memória ou debug."""
        return hmac.new(
            self.secret_key.encode("utf-8"),
            f"{label}|{value}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]

    def _prune(self, queue: deque[float], now: float) -> None:
        """Remove eventos fora da janela atual."""
        oldest_allowed = now - self.window_seconds
        while queue and queue[0] <= oldest_allowed:
            queue.popleft()

    def _retry_after(self, queue: deque[float], now: float) -> int:
        """Calcula quando o primeiro espaço da janela será liberado."""
        if not queue:
            return 1
        return max(1, ceil(self.window_seconds - (now - queue[0])))

    def _cleanup(self, now: float) -> None:
        """Remove chaves sem eventos recentes para conter crescimento de memória."""
        empty_keys: list[tuple[str, str]] = []
        for key, queue in self._events.items():
            self._prune(queue, now)
            if not queue:
                empty_keys.append(key)
        for key in empty_keys:
            del self._events[key]
