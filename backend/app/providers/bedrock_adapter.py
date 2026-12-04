"""AWS Bedrock Runtime Converse API adapter with prompt caching and circuit breaking."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Literal

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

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


class BedrockProvider(BaseLLMProvider):
    """Calls AWS Bedrock Runtime converse() using identical ToolDefinition & cachePoint blocks."""

    provider_name: Literal["anthropic", "bedrock", "local"] = "bedrock"

    def __init__(
        self,
        region_name: str | None = None,
        profile_name: str | None = None,
        model_id: str | None = None,
        allow_live: bool | None = None,
        local_engine: LocalClaudeEngine | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        resilience: ResilienceExecutor | None = None,
        bedrock_client: Any | None = None,
    ) -> None:
        settings = get_settings()
        self.region_name = region_name or settings.aws_region
        self.profile_name = profile_name if profile_name is not None else settings.aws_profile
        self.model_id = model_id or settings.bedrock_model_id
        self.allow_live = settings.allow_live_bedrock if allow_live is None else allow_live
        self.local_engine = local_engine or LocalClaudeEngine()
        self.circuit_breaker = circuit_breaker or CircuitBreaker(
            provider="bedrock",
            failure_threshold=settings.provider_circuit_failure_threshold,
            recovery_timeout_sec=settings.provider_circuit_recovery_sec,
        )
        self.resilience = resilience or ResilienceExecutor(
            circuit_breaker=self.circuit_breaker,
            max_retries=settings.provider_max_retries,
            base_backoff_sec=settings.provider_base_backoff_sec,
        )
        self._client = bedrock_client

    @property
    def is_live_configured(self) -> bool:
        if not self.allow_live:
            return False
        has_env_creds = bool(os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"))
        has_profile = bool(self.profile_name or os.getenv("AWS_PROFILE"))
        has_web_identity = bool(os.getenv("AWS_WEB_IDENTITY_TOKEN_FILE"))
        return has_env_creds or has_profile or has_web_identity

    def _get_client(self) -> Any:
        """Create and reuse a single thread-safe boto3 bedrock-runtime client instance."""
        if self._client is None:
            boto_config = Config(
                retries={"total_max_attempts": 1, "mode": "standard"},
                connect_timeout=10,
                read_timeout=60,
                max_pool_connections=25,
            )
            if self.profile_name:
                session = boto3.Session(
                    profile_name=self.profile_name,
                    region_name=self.region_name,
                )
                self._client = session.client("bedrock-runtime", config=boto_config)
            else:
                self._client = boto3.client(
                    "bedrock-runtime",
                    region_name=self.region_name,
                    config=boto_config,
                )
        return self._client

    def build_wire_payload(self, request: ProviderRequest) -> dict[str, Any]:
        """Compile AWS Bedrock Runtime converse() kwargs with cachePoint blocks and toolConfig."""
        system_blocks: list[dict[str, Any]] = [{"text": request.system_prompt}]
        user_content: list[dict[str, Any]] = [{"text": request.shared_context}]

        if request.use_prompt_caching:
            system_blocks.append({"cachePoint": {"type": "default"}})
            user_content.append({"cachePoint": {"type": "default"}})

        user_content.append({"text": request.user_prompt})

        return {
            "modelId": self.model_id,
            "system": system_blocks,
            "messages": [
                {
                    "role": "user",
                    "content": user_content,
                }
            ],
            "inferenceConfig": {
                "maxTokens": request.max_tokens,
                "temperature": request.temperature,
            },
            "toolConfig": {
                "tools": [
                    {
                        "toolSpec": {
                            "name": request.tool.name,
                            "description": request.tool.description,
                            "inputSchema": {"json": request.tool.input_schema},
                        }
                    }
                ],
                "toolChoice": {"tool": {"name": request.tool.name}},
            },
        }

    async def invoke_tool(self, request: ProviderRequest) -> ProviderResponse:
        wire_payload = self.build_wire_payload(request)
        wire_summary = {
            "api_format": "bedrock_converse",
            "cache_point_blocks": 2 if request.use_prompt_caching else 0,
            "tool_choice": request.tool.name,
            "model_id": self.model_id,
            "region": self.region_name,
        }

        if not self.is_live_configured:
            return await self.resilience.execute(
                lambda: self._run_offline(request, wire_summary)
            )

        return await self.resilience.execute(
            lambda: self._call_live_converse(wire_payload, request.tool.name, wire_summary)
        )

    async def _run_offline(
        self,
        request: ProviderRequest,
        wire_summary: dict[str, Any],
    ) -> ProviderResponse:
        return self.local_engine.execute_tool(
            request=request,
            provider_label="bedrock",
            model_id=self.model_id,
            wire_payload_summary=wire_summary,
        )

    def _invoke_converse_sync(self, wire_payload: dict[str, Any]) -> dict[str, Any]:
        client = self._get_client()
        try:
            return client.converse(**wire_payload)
        except client.exceptions.ThrottlingException as exc:
            raise RetryableProviderError(
                f"Bedrock ThrottlingException (429): {exc}",
                status_code=429,
                provider="bedrock",
            ) from exc
        except client.exceptions.ServiceUnavailableException as exc:
            raise RetryableProviderError(
                f"Bedrock ServiceUnavailableException (529/503): {exc}",
                status_code=529,
                provider="bedrock",
            ) from exc
        except client.exceptions.ModelTimeoutException as exc:
            raise RetryableProviderError(
                f"Bedrock ModelTimeoutException (529): {exc}",
                status_code=529,
                provider="bedrock",
            ) from exc
        except ClientError as exc:
            status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 500))
            code = exc.response.get("Error", {}).get("Code", "Unknown")
            if status in {429, 529, 503} or code in {"ThrottlingException", "TooManyRequestsException"}:
                raise RetryableProviderError(
                    f"Bedrock ClientError {code} ({status}): {exc}",
                    status_code=429 if status == 429 else 529,
                    provider="bedrock",
                ) from exc
            raise

    async def _call_live_converse(
        self,
        wire_payload: dict[str, Any],
        tool_name: str,
        wire_summary: dict[str, Any],
    ) -> ProviderResponse:
        t0 = time.perf_counter()
        response = await asyncio.to_thread(self._invoke_converse_sync, wire_payload)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        tool_input: dict[str, Any] = {}
        content_blocks = response.get("output", {}).get("message", {}).get("content", [])
        for block in content_blocks:
            tool_use = block.get("toolUse")
            if tool_use and tool_use.get("name") == tool_name:
                tool_input = dict(tool_use.get("input", {}))
                break

        raw_usage = response.get("usage", {})
        usage = TokenUsage(
            input_tokens=int(raw_usage.get("inputTokens", 0) or 0),
            cache_write_tokens=int(raw_usage.get("cacheWriteInputTokens", 0) or 0),
            cache_read_tokens=int(raw_usage.get("cacheReadInputTokens", 0) or 0),
            output_tokens=int(raw_usage.get("outputTokens", 0) or 0),
        )

        return ProviderResponse(
            provider="bedrock",
            model_id=self.model_id,
            execution_mode="live",
            tool_name=tool_name,
            tool_input=tool_input,
            usage=usage,
            latency_ms=latency_ms,
            wire_payload_summary=wire_summary,
        )
