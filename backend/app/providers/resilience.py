"""Exponential retry backoff and circuit breaker for 429/529 LLM provider throttling."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

T = TypeVar("T")

THROTTLE_STATUS_CODES = {429, 529, 503}


class RetryableProviderError(Exception):
    """Raised on HTTP 429 (rate limit), 529 (overloaded), or transient 503 throttling."""

    def __init__(
        self,
        message: str,
        status_code: int = 429,
        provider: str = "unknown",
        retry_after_sec: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.provider = provider
        self.retry_after_sec = retry_after_sec


class CircuitBreakerOpenError(Exception):
    """Raised immediately when the provider circuit breaker is OPEN due to repeated 429/529."""

    def __init__(self, provider: str, retry_after_sec: float) -> None:
        super().__init__(
            f"Circuit breaker OPEN for provider '{provider}'; retry after {retry_after_sec:.2f}s"
        )
        self.provider = provider
        self.retry_after_sec = retry_after_sec


@dataclass
class CircuitBreaker:
    """Three-state circuit breaker protecting against sustained 429/529 provider storms."""

    provider: str
    failure_threshold: int = 3
    recovery_timeout_sec: float = 30.0
    clock: Callable[[], float] = time.monotonic

    state: Literal["CLOSED", "OPEN", "HALF_OPEN"] = "CLOSED"
    consecutive_failures: int = 0
    opened_at: float | None = None
    total_trips: int = 0

    def allow_request(self) -> bool:
        if self.state == "CLOSED":
            return True
        if self.state == "OPEN":
            assert self.opened_at is not None
            elapsed = self.clock() - self.opened_at
            if elapsed >= self.recovery_timeout_sec:
                self.state = "HALF_OPEN"
                return True
            return False
        # HALF_OPEN allows a single probe request
        return True

    def time_until_retry(self) -> float:
        if self.state != "OPEN" or self.opened_at is None:
            return 0.0
        remaining = self.recovery_timeout_sec - (self.clock() - self.opened_at)
        return max(0.0, remaining)

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.state = "CLOSED"
        self.opened_at = None

    def record_failure(self, status_code: int) -> None:
        if status_code not in THROTTLE_STATUS_CODES:
            return
        self.consecutive_failures += 1
        if self.state == "HALF_OPEN" or self.consecutive_failures >= self.failure_threshold:
            self.state = "OPEN"
            self.opened_at = self.clock()
            self.total_trips += 1

    def snapshot(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "state": self.state,
            "consecutive_failures": self.consecutive_failures,
            "failure_threshold": self.failure_threshold,
            "total_trips": self.total_trips,
            "retry_after_sec": round(self.time_until_retry(), 2),
        }


class ResilienceExecutor:
    """Executes async provider calls with exponential backoff and circuit breaking."""

    def __init__(
        self,
        circuit_breaker: CircuitBreaker,
        max_retries: int = 3,
        base_backoff_sec: float = 0.25,
        max_backoff_sec: float = 8.0,
        jitter_ratio: float = 0.15,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.circuit_breaker = circuit_breaker
        self.max_retries = max_retries
        self.base_backoff_sec = base_backoff_sec
        self.max_backoff_sec = max_backoff_sec
        self.jitter_ratio = jitter_ratio
        self.sleep_fn = sleep_fn
        self.last_attempt_count = 0
        self.last_backoff_delays: list[float] = []

    async def execute(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Invoke fn with exponential backoff on 429/529 and circuit breaker enforcement."""
        self.last_attempt_count = 0
        self.last_backoff_delays = []
        last_exc: RetryableProviderError | None = None

        for attempt in range(self.max_retries + 1):
            if not self.circuit_breaker.allow_request():
                raise CircuitBreakerOpenError(
                    self.circuit_breaker.provider,
                    self.circuit_breaker.time_until_retry(),
                )

            self.last_attempt_count = attempt + 1
            try:
                result = await fn()
                self.circuit_breaker.record_success()
                return result
            except RetryableProviderError as exc:
                last_exc = exc
                self.circuit_breaker.record_failure(exc.status_code)
                if self.circuit_breaker.state == "OPEN":
                    raise CircuitBreakerOpenError(
                        self.circuit_breaker.provider,
                        self.circuit_breaker.time_until_retry(),
                    ) from exc

                if attempt >= self.max_retries:
                    break

                exp_delay = min(self.max_backoff_sec, self.base_backoff_sec * (2**attempt))
                if exc.retry_after_sec is not None:
                    delay = min(self.max_backoff_sec, exc.retry_after_sec)
                else:
                    jitter = exp_delay * self.jitter_ratio * random.uniform(-1.0, 1.0)
                    delay = max(0.01, exp_delay + jitter)

                self.last_backoff_delays.append(round(delay, 4))
                await self.sleep_fn(delay)

        assert last_exc is not None
        raise last_exc
