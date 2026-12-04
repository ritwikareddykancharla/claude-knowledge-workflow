"""Canonical provider abstraction types shared across Anthropic Messages API and AWS Bedrock."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from app.config import get_settings


@dataclass(frozen=True)
class ToolDefinition:
    """Provider-neutral JSON Schema tool definition compiled identically for Anthropic & Bedrock."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ProviderRequest:
    """Canonical structured tool-calling request with shared-context prompt caching support."""

    system_prompt: str
    shared_context: str
    user_prompt: str
    tool: ToolDefinition
    cache_key: str
    use_prompt_caching: bool = True
    max_tokens: int = 4096
    temperature: float = 0.0
    # Optional structured source docs passed to deterministic local engine (never sent raw twice)
    source_documents: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TokenUsage:
    """Normalized token accounting including prompt-cache write and read hits."""

    input_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_input_equivalent(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens

    @property
    def cache_hit(self) -> bool:
        return self.cache_read_tokens > 0

    def compute_cost_usd(self) -> float:
        settings = get_settings()
        cost = (
            (self.input_tokens / 1_000_000) * settings.price_input_per_1m
            + (self.cache_write_tokens / 1_000_000) * settings.price_cache_write_per_1m
            + (self.cache_read_tokens / 1_000_000) * settings.price_cache_read_per_1m
            + (self.output_tokens / 1_000_000) * settings.price_output_per_1m
        )
        return round(cost, 6)

    def add(self, other: TokenUsage) -> None:
        self.input_tokens += other.input_tokens
        self.cache_write_tokens += other.cache_write_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.output_tokens += other.output_tokens


@dataclass
class ProviderResponse:
    """Normalized structured response returned by every provider adapter."""

    provider: Literal["anthropic", "bedrock", "local"]
    model_id: str
    execution_mode: Literal["live", "simulated_offline"]
    tool_name: str
    tool_input: dict[str, Any]
    usage: TokenUsage
    latency_ms: float
    wire_payload_summary: dict[str, Any] = field(default_factory=dict)


class BaseLLMProvider(ABC):
    """Abstract interface implemented by Anthropic, Bedrock, and Local providers."""

    provider_name: Literal["anthropic", "bedrock", "local"]
    model_id: str

    @abstractmethod
    def build_wire_payload(self, request: ProviderRequest) -> dict[str, Any]:
        """Compile a provider-specific wire payload (Anthropic Messages vs Bedrock Converse)."""

    @abstractmethod
    async def invoke_tool(self, request: ProviderRequest) -> ProviderResponse:
        """Execute a structured tool call with resilience, caching, and token accounting."""
