"""25 deterministic prompt/schema regression checks across all enterprise test packets.

Runs one deterministic regression test per packet (25 packets x 10 structured tool calls = 250 calls),
verifying 100% Pydantic schema validity, 100% verbatim span citation grounding, seeded contradiction
detection recall, and prompt-caching cost/token efficiency.
"""

from __future__ import annotations

import pytest

from app.eval.generator import EvalPacketSpec, load_all_eval_packets
from app.pipeline.chunking import SourceDocumentInput
from app.pipeline.orchestrator import run_pipeline_core
from app.providers.anthropic_adapter import AnthropicProvider
from app.providers.bedrock_adapter import BedrockProvider
from app.providers.local_engine import LocalClaudeEngine

EVAL_PACKETS: list[EvalPacketSpec] = load_all_eval_packets()
assert len(EVAL_PACKETS) == 25


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "packet",
    EVAL_PACKETS,
    ids=[p.packet_id for p in EVAL_PACKETS],
)
async def test_packet_prompt_and_schema_regression(packet: EvalPacketSpec) -> None:
    """Deterministic prompt/schema & verbatim citation regression check for each of the 25 packets."""
    # Alternate Anthropic & Bedrock providers across the 25 packets to verify cross-provider parity
    packet_idx = int(packet.packet_id.split("-")[1])
    local_engine = LocalClaudeEngine()
    provider = (
        AnthropicProvider(api_key="", local_engine=local_engine)
        if packet_idx % 2 == 1
        else BedrockProvider(allow_live=False, local_engine=local_engine)
    )

    docs = [
        SourceDocumentInput(
            doc_id=d.doc_id,
            title=d.title,
            doc_type=d.doc_type,
            version=d.version,
            content=d.content,
        )
        for d in packet.documents
    ]
    source_map = {d.doc_id: d.content for d in docs}

    result = await run_pipeline_core(
        workflow_id=f"reg-{packet.packet_id}",
        packet_title=packet.title,
        documents=docs,
        provider=provider,
        prompt_caching_enabled=True,
        stage_yield_delay_sec=0.0,
    )

    # 1. Exact 10 structured tool calls per packet -> 100% schema pass rate (250/250 across 25 packets)
    assert result.tool_calls_total == 10
    assert result.tool_calls_schema_valid == 10

    # 2. Prompt caching active: 1 write + 9 reads on shared context prefix
    assert result.usage.cache_write_tokens > 0
    assert result.usage.cache_read_tokens > result.usage.cache_write_tokens

    # 3. 100% verbatim span grounding on every persisted obligation & contradiction
    deliverable = result.deliverable
    assert deliverable.verification_report.all_citations_verified is True
    assert deliverable.verification_report.citation_accuracy == 1.0
    assert deliverable.verification_report.rejected_claims_count == 0
    assert len(deliverable.obligations) >= 6

    for obl in deliverable.obligations:
        c = obl.citation
        assert source_map[c.document_id][c.span_start : c.span_end] == c.quote

    for ctr in deliverable.contradictions:
        for c in (ctr.citation_a, ctr.citation_b):
            assert source_map[c.document_id][c.span_start : c.span_end] == c.quote

    # 4. Every seeded cross-document contradiction in the packet is detected accurately
    for seeded in packet.seeded_contradictions:
        expected_docs = {seeded.doc_a, seeded.doc_b}
        matched = any(
            {ctr.citation_a.document_id, ctr.citation_b.document_id} == expected_docs
            and seeded.value_a.lower() in {ctr.value_a.lower(), ctr.value_b.lower()}
            and seeded.value_b.lower() in {ctr.value_a.lower(), ctr.value_b.lower()}
            for ctr in deliverable.contradictions
        )
        assert matched, (
            f"Missing seeded contradiction in {packet.packet_id}: "
            f"{seeded.topic_key} ({seeded.doc_a}:{seeded.value_a} vs {seeded.doc_b}:{seeded.value_b})"
        )
