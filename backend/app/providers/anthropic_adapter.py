"""Native Anthropic Messages API provider adapter with prompt caching and circuit breaking."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import anthropic

from app.config import get_settings
from app.providers.base import (
    BaseLLMProvider,
    ProviderRequest,
    ProviderResponse,
    TokenUsage,
)
from app.providers.local_engine import LocalClaudeEngine
from app.providers.resilience import (
    CircuitBreaker,
    ResilienceExecutor,
    RetryableProviderError,
)

logger = logging.getLogger(__name__)


class AnthropicProvider(BaseLLMProvider):
    """Calls native Anthropic Messages API with ephemeral cache_control blocks and tool_use."""

    provider_name: Literal["anthropic", "bedrock", "local"] = "anthropic"

    def __init__(
        self,
        api_key: str | None = None,
        model_id: str | None = None,
        local_engine: LocalClaudeEngine | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        resilience: ResilienceExecutor | None = None,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.anthropic_api_key
        self.model_id = model_id or settings.anthropic_model
        self.local_engine = local_engine or LocalClaudeEngine()
        self.circuit_breaker = circuit_breaker or CircuitBreaker(
            provider="anthropic",
            failure_threshold=settings.provider_circuit_failure_threshold,
            recovery_timeout_sec=settings.provider_circuit_recovery_sec,
        )
        self.resilience = resilience or ResilienceExecutor(
            circuit_breaker=self.circuit_breaker,
            max_retries=settings.provider_max_retries,
            base_backoff_sec=settings.provider_base_backoff_sec,
        )
        self._client = client

    @property
    def is_live_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip() and not self.api_key.startswith("sk-ant-demo"))

    def _get_client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            self._client = anthropic.AsyncAnthropic(
                api_key=self.api_key,
                max_retries=0,  # Retries and circuit breaking handled explicitly by ResilienceExecutor
                timeout=60.0,
            )
        return self._client

    def build_wire_payload(self, request: ProviderRequest) -> dict[str, Any]:
        """Compile Anthropic Messages API request with ephemeral prompt-cache blocks."""
        system_block: dict[str, Any] = {
            "type": "text",
            "text": request.system_prompt,
        }
        shared_context_block: dict[str, Any] = {
            "type": "text",
            "text": request.shared_context,
        }
        if request.use_prompt_caching:
            system_block["cache_control"] = {"type": "ephemeral"}
            shared_context_block["cache_control"] = {"type": "ephemeral"}

        return {
            "model": self.model_id,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "system": [system_block],
            "tools": [
                {
                    "name": request.tool.name,
                    "description": request.tool.description,
                    "input_schema": request.tool.input_schema,
                }
            ],
            "tool_choice": {"type": "tool", "name": request.tool.name},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        shared_context_block,
                        {"type": "text", "text": request.user_prompt},
                    ],
                }
            ],
        }

    async def invoke_tool(self, request: ProviderRequest) -> ProviderResponse:
        wire_payload = self.build_wire_payload(request)
        wire_summary = {
            "api_format": "anthropic_messages",
            "cache_control_blocks": 2 if request.use_prompt_caching else 0,
            "tool_choice": wire_payload["tool_choice"]["name"],
            "model": self.model_id,
        }

        if not self.is_live_configured:
            return await self.resilience.execute(
                lambda: self._run_offline(request, wire_summary)
            )

        return await self.resilience.execute(
            lambda: self._call_live_api(wire_payload, request.tool.name, wire_summary)
        )

    async def _run_offline(
        self,
        request: ProviderRequest,
        wire_summary: dict[str, Any],
    ) -> ProviderResponse:
        return self.local_engine.execute_tool(
            request=request,
            provider_label="anthropic",
            model_id=self.model_id,
            wire_payload_summary=wire_summary,
        )

    async def _call_live_api(
        self,
        wire_payload: dict[str, Any],
        tool_name: str,
        wire_summary: dict[str, Any],
    ) -> ProviderResponse:
        client = self._get_client()
        t0 = time.perf_counter()
        try:
            message = await client.messages.create(**wire_payload)
        except anthropic.RateLimitError as exc:
            raise RetryableProviderError(
                f"Anthropic 429 rate limited: {exc}",
                status_code=429,
                provider="anthropic",
            ) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code in {429, 529, 503}:
                raise RetryableProviderError(
                    f"Anthropic HTTP {exc.status_code}: {exc}",
                    status_code=exc.status_code,
                    provider="anthropic",
                ) from exc
            raise

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        tool_input: dict[str, Any] = {}
        for block in message.content:
            if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == tool_name:
                tool_input = dict(block.input)
                break

        raw_usage = message.usage
        usage = TokenUsage(
            input_tokens=int(getattr(raw_usage, "input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(raw_usage, "cache_creation_input_tokens", 0) or 0),
            cache_read_tokens=int(getattr(raw_usage, "cache_read_input_tokens", 0) or 0),
            output_tokens=int(getattr(raw_usage, "output_tokens", 0) or 0),
        )

        return ProviderResponse(
            provider="anthropic",
            model_id=self.model_id,
            execution_mode="live",
            tool_name=tool_name,
            tool_input=tool_input,
            usage=usage,
            latency_ms=latency_ms,
            wire_payload_summary=wire_summary,
        )
