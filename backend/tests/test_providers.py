"""Tests for Provider Abstraction Layer (Anthropic & AWS Bedrock), prompt caching, and 429/529 resilience."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError

from app.pipeline.tools import SYSTEM_PROMPT_ENTERPRISE_AUDITOR, TOOL_EXTRACT_OBLIGATIONS
from app.providers.anthropic_adapter import AnthropicProvider
from app.providers.base import ProviderRequest
from app.providers.bedrock_adapter import BedrockProvider
from app.providers.local_engine import LocalClaudeEngine
from app.providers.registry import ProviderRegistry
from app.providers.resilience import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    ResilienceExecutor,
    RetryableProviderError,
)


def _sample_request(use_cache: bool = True) -> ProviderRequest:
    doc_text = (
        "Section 1. Security Incident Notification.\n"
        "SecOps must notify the CISO within 4 hours of initial detection of any security incident.\n"
    )
    return ProviderRequest(
        system_prompt=SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
        shared_context=f"<document id='SOP-01'>{doc_text}</document>",
        user_prompt="Extract all obligations from SOP-01.",
        tool=TOOL_EXTRACT_OBLIGATIONS,
        cache_key="test-cache-key-01",
        use_prompt_caching=use_cache,
        source_documents={"SOP-01": doc_text},
        metadata={"target_document_id": "SOP-01"},
    )


def test_anthropic_and_bedrock_share_identical_tool_schema_and_cache_blocks() -> None:
    req_cached = _sample_request(use_cache=True)
    req_uncached = _sample_request(use_cache=False)

    anthropic_provider = AnthropicProvider(api_key="")
    bedrock_provider = BedrockProvider(allow_live=False)

    ant_payload = anthropic_provider.build_wire_payload(req_cached)
    bed_payload = bedrock_provider.build_wire_payload(req_cached)

    # Identical JSON Schema tool definitions compiled for both platforms
    ant_schema = ant_payload["tools"][0]["input_schema"]
    bed_schema = bed_payload["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"]["json"]
    assert ant_schema == bed_schema == TOOL_EXTRACT_OBLIGATIONS.input_schema
    assert ant_payload["tool_choice"] == {"type": "tool", "name": "extract_document_obligations"}
    assert bed_payload["toolConfig"]["toolChoice"] == {"tool": {"name": "extract_document_obligations"}}

    # Ephemeral prompt-caching blocks enabled on both providers
    assert ant_payload["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert ant_payload["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert {"cachePoint": {"type": "default"}} in bed_payload["system"]
    assert {"cachePoint": {"type": "default"}} in bed_payload["messages"][0]["content"]

    # Prompt caching blocks omitted when disabled
    ant_no_cache = anthropic_provider.build_wire_payload(req_uncached)
    bed_no_cache = bedrock_provider.build_wire_payload(req_uncached)
    assert "cache_control" not in ant_no_cache["system"][0]
    assert {"cachePoint": {"type": "default"}} not in bed_no_cache["system"]


@pytest.mark.asyncio
async def test_single_toggle_provider_switching_and_cache_accounting() -> None:
    registry = ProviderRegistry()
    registry.local_engine.clear_cache()

    req = _sample_request(use_cache=True)

    # Toggle 1: Anthropic
    registry.switch_provider("anthropic")
    p_ant = registry.get_provider()
    assert p_ant.provider_name == "anthropic"
    r1 = await p_ant.invoke_tool(req)
    assert r1.provider == "anthropic"
    assert r1.usage.cache_write_tokens > 0
    assert r1.usage.cache_read_tokens == 0

    # Second call on same cache_key hits prompt cache
    r2 = await p_ant.invoke_tool(req)
    assert r2.usage.cache_read_tokens > 0
    assert r2.usage.cache_write_tokens == 0
    assert r2.usage.compute_cost_usd() < r1.usage.compute_cost_usd()

    # Toggle 2: AWS Bedrock via single toggle
    registry.switch_provider("bedrock")
    p_bed = registry.get_provider()
    assert p_bed.provider_name == "bedrock"
    r3 = await p_bed.invoke_tool(req)
    assert r3.provider == "bedrock"
    assert r3.wire_payload_summary["api_format"] == "bedrock_converse"
    assert r3.usage.cache_write_tokens > 0


@pytest.mark.asyncio
async def test_exponential_backoff_recovers_from_429_and_529() -> None:
    slept: list[float] = []

    async def fake_sleep(sec: float) -> None:
        slept.append(sec)

    breaker = CircuitBreaker(provider="anthropic", failure_threshold=5, recovery_timeout_sec=10.0)
    executor = ResilienceExecutor(
        circuit_breaker=breaker,
        max_retries=3,
        base_backoff_sec=0.1,
        jitter_ratio=0.0,
        sleep_fn=fake_sleep,
    )

    attempts = 0

    async def flaky_call() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RetryableProviderError("Rate limited", status_code=429, provider="anthropic")
        if attempts == 2:
            raise RetryableProviderError("Overloaded", status_code=529, provider="anthropic")
        return "ok"

    result = await executor.execute(flaky_call)
    assert result == "ok"
    assert attempts == 3
    assert slept == [0.1, 0.2]  # Exact exponential backoff: 0.1 * 2^0, 0.1 * 2^1
    assert breaker.state == "CLOSED"
    assert breaker.consecutive_failures == 0


@pytest.mark.asyncio
async def test_circuit_breaker_opens_on_sustained_429_529_and_recovers_half_open() -> None:
    now = [100.0]
    breaker = CircuitBreaker(
        provider="bedrock",
        failure_threshold=3,
        recovery_timeout_sec=30.0,
        clock=lambda: now[0],
    )

    async def noop_sleep(_sec: float) -> None:
        return None

    executor = ResilienceExecutor(
        circuit_breaker=breaker,
        max_retries=5,
        base_backoff_sec=0.05,
        jitter_ratio=0.0,
        sleep_fn=noop_sleep,
    )

    async def always_529() -> str:
        raise RetryableProviderError("Bedrock overloaded", status_code=529, provider="bedrock")

    # 3 consecutive 529s trip the breaker to OPEN
    with pytest.raises(CircuitBreakerOpenError):
        await executor.execute(always_529)

    assert breaker.state == "OPEN"
    assert breaker.total_trips == 1

    # Immediate follow-up fails fast without calling underlying fn
    called = False

    async def should_not_run() -> str:
        nonlocal called
        called = True
        return "unexpected"

    with pytest.raises(CircuitBreakerOpenError):
        await executor.execute(should_not_run)
    assert called is False

    # Advance clock past recovery window -> HALF_OPEN probe succeeds -> CLOSED
    now[0] += 31.0

    async def healthy_probe() -> str:
        return "recovered"

    assert await executor.execute(healthy_probe) == "recovered"
    assert breaker.state == "CLOSED"
    assert breaker.consecutive_failures == 0


@pytest.mark.asyncio
async def test_bedrock_live_converse_client_maps_throttling_and_parses_cache_usage() -> None:
    class FakeExceptions:
        class ThrottlingException(Exception):
            pass

        class ServiceUnavailableException(Exception):
            pass

        class ModelTimeoutException(Exception):
            pass

    class FakeBedrockClient:
        exceptions = FakeExceptions()

        def __init__(self) -> None:
            self.calls = 0

        def converse(self, **_kwargs: object) -> dict[str, object]:
            self.calls += 1
            if self.calls == 1:
                raise self.exceptions.ThrottlingException("Too many tokens per minute")
            if self.calls == 2:
                raise ClientError(
                    {
                        "Error": {"Code": "ServiceUnavailableException", "Message": "Overloaded"},
                        "ResponseMetadata": {"HTTPStatusCode": 529},
                    },
                    "Converse",
                )
            return {
                "output": {
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "toolUse": {
                                    "toolUseId": "tu_1",
                                    "name": "extract_document_obligations",
                                    "input": {"obligations": []},
                                }
                            }
                        ],
                    }
                },
                "usage": {
                    "inputTokens": 120,
                    "cacheWriteInputTokens": 0,
                    "cacheReadInputTokens": 1450,
                    "outputTokens": 95,
                },
            }

    async def noop_sleep(_s: float) -> None:
        return None

    fake_client = FakeBedrockClient()
    breaker = CircuitBreaker(provider="bedrock", failure_threshold=5, recovery_timeout_sec=10.0)
    executor = ResilienceExecutor(
        circuit_breaker=breaker,
        max_retries=3,
        base_backoff_sec=0.01,
        jitter_ratio=0.0,
        sleep_fn=noop_sleep,
    )
    provider = BedrockProvider(
        allow_live=True,
        local_engine=LocalClaudeEngine(),
        circuit_breaker=breaker,
        resilience=executor,
        bedrock_client=fake_client,
    )
    # Bypass env check by calling _call_live_converse through resilience
    wire_payload = provider.build_wire_payload(_sample_request(use_cache=True))
    resp = await provider.resilience.execute(
        lambda: provider._call_live_converse(wire_payload, "extract_document_obligations", {})
    )
    assert fake_client.calls == 3
    assert resp.execution_mode == "live"
    assert resp.usage.cache_read_tokens == 1450
    assert resp.usage.input_tokens == 120
    assert resp.usage.output_tokens == 95
