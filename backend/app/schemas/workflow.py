"""Strict Pydantic v2 schemas for workflow execution, citations, verification, and SSE events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

WorkflowStage = Literal["retrieval", "synthesis", "verification", "output"]
ProviderName = Literal["anthropic", "bedrock", "local"]
SSEEventType = Literal[
    "stage_started",
    "stage_progress",
    "verification_result",
    "workflow_completed",
    "error",
]


class CitationSpan(BaseModel):
    """Exact verbatim character span grounding a claim to a source document."""

    document_id: str = Field(..., min_length=1, max_length=64)
    span_start: int = Field(..., ge=0)
    span_end: int = Field(..., gt=0)
    quote: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_span_bounds(self) -> CitationSpan:
        if self.span_end <= self.span_start:
            raise ValueError("span_end must be strictly greater than span_start")
        if (self.span_end - self.span_start) != len(self.quote):
            raise ValueError(
                f"quote length ({len(self.quote)}) must equal span_end - span_start "
                f"({self.span_end - self.span_start})"
            )
        return self


class ObligationItem(BaseModel):
    """Structured contractual or operational obligation grounded to an exact document span."""

    obligation_id: str = Field(..., min_length=1, max_length=64)
    category: str = Field(..., min_length=1, max_length=64)
    owner: str = Field(..., min_length=1, max_length=128)
    requirement: str = Field(..., min_length=5, max_length=1000)
    metric_value: str | None = Field(default=None, max_length=128)
    severity: Literal["critical", "high", "medium", "low"] = "high"
    citation: CitationSpan
    verified: bool = False


class ContradictionItem(BaseModel):
    """Cross-document contradiction citing both conflicting source spans verbatim."""

    contradiction_id: str = Field(..., min_length=1, max_length=64)
    topic: str = Field(..., min_length=2, max_length=128)
    severity: Literal["critical", "high", "medium", "low"] = "high"
    description: str = Field(..., min_length=10, max_length=1500)
    value_a: str = Field(..., min_length=1, max_length=128)
    value_b: str = Field(..., min_length=1, max_length=128)
    citation_a: CitationSpan
    citation_b: CitationSpan
    recommended_resolution: str = Field(..., min_length=10, max_length=1000)
    verified: bool = False

    @model_validator(mode="after")
    def validate_distinct_documents(self) -> ContradictionItem:
        if self.citation_a.document_id == self.citation_b.document_id:
            raise ValueError("Cross-document contradiction must reference two distinct documents")
        return self


class RejectedClaim(BaseModel):
    """Claim dropped during Stage 3 verification because its citation failed grounding."""

    claim_type: Literal["obligation", "contradiction"]
    claim_id: str
    reason: str
    document_id: str
    span_start: int
    span_end: int


class VerificationReport(BaseModel):
    """Stage 3 deterministic + model citation verification summary."""

    total_claims_checked: int = Field(..., ge=0)
    verified_claims: int = Field(..., ge=0)
    rejected_claims_count: int = Field(..., ge=0)
    citation_accuracy: float = Field(..., ge=0.0, le=1.0)
    all_citations_verified: bool
    rejected_claims: list[RejectedClaim] = Field(default_factory=list)
    verifier_notes: str = ""


class RemediationAction(BaseModel):
    action_id: str
    priority: Literal["P0", "P1", "P2"]
    owner: str
    title: str
    rationale: str
    linked_contradiction_ids: list[str] = Field(default_factory=list)


class AuditDeliverableOut(BaseModel):
    """Stage 4 persisted enterprise audit-trail deliverable."""

    executive_summary: str
    overall_risk_level: Literal["critical", "high", "medium", "low"]
    compliance_score: float = Field(..., ge=0.0, le=100.0)
    verified_citation_rate: float = Field(..., ge=0.0, le=1.0)
    obligations: list[ObligationItem]
    contradictions: list[ContradictionItem]
    verification_report: VerificationReport
    remediation_actions: list[RemediationAction]


class TokenUsageSummary(BaseModel):
    input_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    cache_hit_ratio: float = 0.0


class SSEEvent(BaseModel):
    """Typed Server-Sent Event payload emitted on /api/v1/workflows/{id}/stream."""

    event_type: SSEEventType
    workflow_id: str
    sequence_num: int = Field(..., ge=1)
    stage: WorkflowStage
    timestamp: datetime
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class WorkflowCreateRequest(BaseModel):
    packet_id: str = Field(..., min_length=1, max_length=64)
    provider: ProviderName | None = None
    prompt_caching_enabled: bool = True


class WorkflowEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sequence_num: int
    event_type: str
    stage: str
    payload: dict[str, Any]
    created_at: datetime


class WorkflowRunOut(BaseModel):
    id: str
    packet_id: str
    provider: str
    model_id: str
    execution_mode: str
    prompt_caching_enabled: bool
    status: str
    current_stage: str
    cache_key: str | None = None
    usage: TokenUsageSummary
    latency_ms: float
    stage_timings_ms: dict[str, float]
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    events: list[WorkflowEventOut] = Field(default_factory=list)
    deliverable: AuditDeliverableOut | None = None


class ProviderConfigOut(BaseModel):
    active_provider: ProviderName
    available_providers: list[str]
    anthropic_live_configured: bool
    bedrock_live_configured: bool
    anthropic_model: str
    bedrock_model_id: str
    prompt_caching_enabled: bool
    circuit_breaker_states: dict[str, dict[str, Any]]


class ProviderSwitchRequest(BaseModel):
    provider: ProviderName
    prompt_caching_enabled: bool | None = None
