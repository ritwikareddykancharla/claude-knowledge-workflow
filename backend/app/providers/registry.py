"""Single-toggle Provider Registry managing Anthropic, AWS Bedrock, and Local engines."""

from __future__ import annotations

from typing import Any, Literal

from app.config import get_settings
from app.providers.anthropic_adapter import AnthropicProvider
from app.providers.base import BaseLLMProvider, ProviderRequest, ProviderResponse
from app.providers.bedrock_adapter import BedrockProvider
from app.providers.local_engine import LocalClaudeEngine


class LocalProvider(BaseLLMProvider):
    """Explicit offline deterministic provider."""

    provider_name: Literal["anthropic", "bedrock", "local"] = "local"

    def __init__(self, local_engine: LocalClaudeEngine | None = None) -> None:
        self.model_id = "claude-sonnet-4-local-deterministic"
        self.local_engine = local_engine or LocalClaudeEngine()

    def build_wire_payload(self, request: ProviderRequest) -> dict[str, Any]:
        return {
            "provider": "local",
            "model": self.model_id,
            "cache_key": request.cache_key,
            "use_prompt_caching": request.use_prompt_caching,
            "tool": request.tool.name,
        }

    async def invoke_tool(self, request: ProviderRequest) -> ProviderResponse:
        return self.local_engine.execute_tool(
            request=request,
            provider_label="local",
            model_id=self.model_id,
            wire_payload_summary=self.build_wire_payload(request),
        )


class ProviderRegistry:
    """Holds singleton provider instances and supports single-toggle switching."""

    def __init__(self) -> None:
        settings = get_settings()
        self.local_engine = LocalClaudeEngine()
        self.active_provider_name: Literal["anthropic", "bedrock", "local"] = settings.llm_provider
        self.prompt_caching_enabled: bool = settings.enable_prompt_caching

        self._anthropic = AnthropicProvider(local_engine=self.local_engine)
        self._bedrock = BedrockProvider(local_engine=self.local_engine)
        self._local = LocalProvider(local_engine=self.local_engine)

    def get_provider(
        self,
        override: Literal["anthropic", "bedrock", "local"] | None = None,
    ) -> BaseLLMProvider:
        target = override or self.active_provider_name
        if target == "anthropic":
            return self._anthropic
        if target == "bedrock":
            return self._bedrock
        if target == "local":
            return self._local
        raise ValueError(f"Unknown LLM provider: {target}")

    def switch_provider(
        self,
        provider: Literal["anthropic", "bedrock", "local"],
        prompt_caching_enabled: bool | None = None,
    ) -> None:
        if provider not in {"anthropic", "bedrock", "local"}:
            raise ValueError(f"Unsupported provider: {provider}")
        self.active_provider_name = provider
        if prompt_caching_enabled is not None:
            self.prompt_caching_enabled = prompt_caching_enabled

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "active_provider": self.active_provider_name,
            "available_providers": ["anthropic", "bedrock", "local"],
            "anthropic_live_configured": self._anthropic.is_live_configured,
            "bedrock_live_configured": self._bedrock.is_live_configured,
            "anthropic_model": self._anthropic.model_id,
            "bedrock_model_id": self._bedrock.model_id,
            "prompt_caching_enabled": self.prompt_caching_enabled,
            "circuit_breaker_states": {
                "anthropic": self._anthropic.circuit_breaker.snapshot(),
                "bedrock": self._bedrock.circuit_breaker.snapshot(),
            },
        }


_registry: ProviderRegistry | None = None


def get_provider_registry() -> ProviderRegistry:
    global _registry
    if _registry is None:
        _registry = ProviderRegistry()
    return _registry
