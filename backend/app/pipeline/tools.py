"""Shared structured tool definitions & strict Pydantic output envelopes.

Compiled identically into Anthropic `tools` (input_schema) and AWS Bedrock
`toolConfig` (toolSpec.inputSchema.json).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.providers.base import ToolDefinition
from app.schemas.workflow import ContradictionItem, ObligationItem, RemediationAction


class RetrievalDocSummary(BaseModel):
    document_id: str
    sentence_count: int = Field(..., ge=0)
    obligation_candidates: int = Field(..., ge=0)
    detected_topics: list[str] = Field(default_factory=list)
    token_estimate: int = Field(..., ge=0)


class RetrievalIndexResult(BaseModel):
    cache_key: str
    total_documents: int = Field(..., ge=1)
    total_context_tokens: int = Field(..., ge=1)
    documents: list[RetrievalDocSummary]


class ObligationExtractionResult(BaseModel):
    obligations: list[ObligationItem]


class ContradictionDetectionResult(BaseModel):
    contradictions: list[ContradictionItem]


class FlaggedClaimItem(BaseModel):
    claim_id: str
    reason: str


class ClaimVerificationModelResult(BaseModel):
    verified_claim_ids: list[str] = Field(default_factory=list)
    flagged_claims: list[FlaggedClaimItem] = Field(default_factory=list)
    verifier_notes: str = ""


class DeliverableSynthesisResult(BaseModel):
    executive_summary: str = Field(..., min_length=20)
    overall_risk_level: Literal["critical", "high", "medium", "low"]
    compliance_score: float = Field(..., ge=0.0, le=100.0)
    remediation_actions: list[RemediationAction] = Field(..., min_length=1)


SYSTEM_PROMPT_ENTERPRISE_AUDITOR = (
    "You are an enterprise compliance and legal-operations knowledge synthesis agent. "
    "You analyze multi-document packets consisting of internal SOPs, vendor MSAs/DPAs, "
    "and operational runbooks. Every extracted obligation and cross-document contradiction "
    "MUST include exact document_id, 0-indexed character span_start, span_end, and an "
    "exact verbatim quote matching source_document[span_start:span_end]. Never fabricate "
    "or paraphrase quotes. Return strictly valid tool JSON."
)


TOOL_BUILD_RETRIEVAL_INDEX = ToolDefinition(
    name="build_retrieval_index",
    description="Index the multi-document packet and summarize obligation candidates and policy topics per document.",
    input_schema=RetrievalIndexResult.model_json_schema(),
)

TOOL_EXTRACT_OBLIGATIONS = ToolDefinition(
    name="extract_document_obligations",
    description="Extract structured contractual and operational obligations with exact verbatim document span citations.",
    input_schema=ObligationExtractionResult.model_json_schema(),
)

TOOL_DETECT_CONTRADICTIONS = ToolDefinition(
    name="detect_cross_doc_contradictions",
    description="Identify cross-document contradictions between distinct documents with exact verbatim citations for both sides.",
    input_schema=ContradictionDetectionResult.model_json_schema(),
)

TOOL_VERIFY_CLAIMS = ToolDefinition(
    name="verify_extracted_claims",
    description="Audit candidate obligations and contradictions against source spans and flag any ungrounded claims.",
    input_schema=ClaimVerificationModelResult.model_json_schema(),
)

TOOL_SYNTHESIZE_DELIVERABLE = ToolDefinition(
    name="synthesize_audit_deliverable",
    description="Produce executive summary, compliance risk rating, score, and prioritized remediation actions from verified findings.",
    input_schema=DeliverableSynthesisResult.model_json_schema(),
)

ALL_PIPELINE_TOOLS: dict[str, ToolDefinition] = {
    TOOL_BUILD_RETRIEVAL_INDEX.name: TOOL_BUILD_RETRIEVAL_INDEX,
    TOOL_EXTRACT_OBLIGATIONS.name: TOOL_EXTRACT_OBLIGATIONS,
    TOOL_DETECT_CONTRADICTIONS.name: TOOL_DETECT_CONTRADICTIONS,
    TOOL_VERIFY_CLAIMS.name: TOOL_VERIFY_CLAIMS,
    TOOL_SYNTHESIZE_DELIVERABLE.name: TOOL_SYNTHESIZE_DELIVERABLE,
}
