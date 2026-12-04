"""Autonomous 4-stage Enterprise Knowledge Workflow Orchestrator with SSE fan-out & DB persistence."""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditDeliverableRecord, DocumentPacket, WorkflowEventRecord, WorkflowRun
from app.db.session import SessionLocal
from app.pipeline.chunking import SourceDocumentInput, build_shared_retrieval_context
from app.pipeline.tools import (
    SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
    TOOL_BUILD_RETRIEVAL_INDEX,
    TOOL_DETECT_CONTRADICTIONS,
    TOOL_EXTRACT_OBLIGATIONS,
    TOOL_SYNTHESIZE_DELIVERABLE,
    TOOL_VERIFY_CLAIMS,
    ClaimVerificationModelResult,
    ContradictionDetectionResult,
    DeliverableSynthesisResult,
    ObligationExtractionResult,
    RetrievalIndexResult,
)
from app.pipeline.verifier import run_deterministic_verification
from app.providers.base import BaseLLMProvider, ProviderRequest, TokenUsage
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.workflow import (
    AuditDeliverableOut,
    ContradictionItem,
    ObligationItem,
    SSEEvent,
    SSEEventType,
    WorkflowStage,
)

logger = logging.getLogger(__name__)


@dataclass
class PipelineExecutionResult:
    """In-memory result of executing the full 4-stage pipeline over a packet."""

    packet_title: str
    provider: str
    model_id: str
    execution_mode: str
    prompt_caching_enabled: bool
    cache_key: str
    deliverable: AuditDeliverableOut
    usage: TokenUsage
    total_latency_ms: float
    stage_timings_ms: dict[str, float]
    tool_calls_total: int
    tool_calls_schema_valid: int
    events: list[SSEEvent] = field(default_factory=list)


class WorkflowEventBroker:
    """Non-blocking asyncio pub/sub fan-out for live SSE workflow streaming."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[SSEEvent | None]]] = {}

    def subscribe(self, workflow_id: str) -> asyncio.Queue[SSEEvent | None]:
        queue: asyncio.Queue[SSEEvent | None] = asyncio.Queue()
        self._subscribers.setdefault(workflow_id, []).append(queue)
        return queue

    def unsubscribe(self, workflow_id: str, queue: asyncio.Queue[SSEEvent | None]) -> None:
        queues = self._subscribers.get(workflow_id)
        if not queues:
            return
        if queue in queues:
            queues.remove(queue)
        if not queues:
            self._subscribers.pop(workflow_id, None)

    def publish(self, workflow_id: str, event: SSEEvent | None) -> None:
        for queue in list(self._subscribers.get(workflow_id, [])):
            queue.put_nowait(event)


_broker = WorkflowEventBroker()


def get_event_broker() -> WorkflowEventBroker:
    return _broker


async def run_pipeline_core(
    workflow_id: str,
    packet_title: str,
    documents: list[SourceDocumentInput],
    provider: BaseLLMProvider,
    prompt_caching_enabled: bool = True,
    on_event: Callable[[SSEEvent], None] | None = None,
    stage_yield_delay_sec: float = 0.0,
) -> PipelineExecutionResult:
    """Execute the 4-stage pipeline (retrieval -> synthesis -> verification -> output).

    Per 3-document packet, executes exactly 10 strict Pydantic-validated structured tool calls:
      - Stage 1 (retrieval):    1x build_retrieval_index
      - Stage 2 (synthesis):    3x extract_document_obligations + 3x detect_cross_doc_contradictions
      - Stage 3 (verification): 2x verify_extracted_claims (obligations + contradictions) + deterministic span gate
      - Stage 4 (output):       1x synthesize_audit_deliverable
    """
    t_total_start = time.perf_counter()
    seq = 0
    collected_events: list[SSEEvent] = []
    total_usage = TokenUsage()
    stage_timings_ms: dict[str, float] = {}
    tool_calls_total = 0
    tool_calls_schema_valid = 0
    execution_mode = "simulated_offline"

    def emit(event_type: SSEEventType, stage: WorkflowStage, message: str, data: dict[str, Any] | None = None) -> None:
        nonlocal seq
        seq += 1
        evt = SSEEvent(
            event_type=event_type,
            workflow_id=workflow_id,
            sequence_num=seq,
            stage=stage,
            timestamp=datetime.now(UTC),
            message=message,
            data=data or {},
        )
        collected_events.append(evt)
        if on_event is not None:
            on_event(evt)

    # =========================================================================
    # STAGE 1: RETRIEVAL — Chunking, offset indexing, prompt-cache key setup
    # =========================================================================
    t_stage = time.perf_counter()
    emit(
        "stage_started",
        "retrieval",
        f"Chunking {len(documents)} documents and building shared prompt-cache context.",
        {"document_count": len(documents), "prompt_caching_enabled": prompt_caching_enabled},
    )
    if stage_yield_delay_sec > 0:
        await asyncio.sleep(stage_yield_delay_sec)

    retrieval_ctx = build_shared_retrieval_context(documents)

    idx_resp = await provider.invoke_tool(
        ProviderRequest(
            system_prompt=SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
            shared_context=retrieval_ctx.shared_context_prompt,
            user_prompt=(
                "Index all documents in the packet, count obligation candidates, "
                "and enumerate policy topics per document."
            ),
            tool=TOOL_BUILD_RETRIEVAL_INDEX,
            cache_key=retrieval_ctx.cache_key,
            use_prompt_caching=prompt_caching_enabled,
            source_documents=retrieval_ctx.source_map,
        )
    )
    tool_calls_total += 1
    execution_mode = idx_resp.execution_mode
    total_usage.add(idx_resp.usage)
    idx_parsed = RetrievalIndexResult.model_validate(idx_resp.tool_input)
    tool_calls_schema_valid += 1

    stage_timings_ms["retrieval"] = round((time.perf_counter() - t_stage) * 1000.0, 3)
    emit(
        "stage_progress",
        "retrieval",
        f"Indexed {len(retrieval_ctx.chunks)} chunks across {idx_parsed.total_documents} docs "
        f"(cache_key={retrieval_ctx.cache_key[:12]}...).",
        {
            "cache_key": retrieval_ctx.cache_key,
            "chunk_count": len(retrieval_ctx.chunks),
            "total_context_tokens": idx_parsed.total_context_tokens,
            "cache_write_tokens": idx_resp.usage.cache_write_tokens,
            "cache_read_tokens": idx_resp.usage.cache_read_tokens,
            "provider": provider.provider_name,
            "wire_payload": idx_resp.wire_payload_summary,
        },
    )

    # =========================================================================
    # STAGE 2: SYNTHESIS — Structured obligation extraction & cross-doc conflicts
    # =========================================================================
    t_stage = time.perf_counter()
    emit(
        "stage_started",
        "synthesis",
        f"Extracting grounded obligations and detecting cross-document contradictions via {provider.provider_name}.",
        {"provider": provider.provider_name, "model_id": provider.model_id},
    )
    if stage_yield_delay_sec > 0:
        await asyncio.sleep(stage_yield_delay_sec)

    sorted_doc_ids = sorted(retrieval_ctx.source_map.keys())
    candidate_obligations: list[ObligationItem] = []

    for doc_id in sorted_doc_ids:
        obl_resp = await provider.invoke_tool(
            ProviderRequest(
                system_prompt=SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
                shared_context=retrieval_ctx.shared_context_prompt,
                user_prompt=(
                    f"Extract all structured obligations from document '{doc_id}' with exact "
                    "document_id, span_start, span_end, and verbatim quote."
                ),
                tool=TOOL_EXTRACT_OBLIGATIONS,
                cache_key=retrieval_ctx.cache_key,
                use_prompt_caching=prompt_caching_enabled,
                source_documents=retrieval_ctx.source_map,
                metadata={"target_document_id": doc_id},
            )
        )
        tool_calls_total += 1
        total_usage.add(obl_resp.usage)
        obl_parsed = ObligationExtractionResult.model_validate(obl_resp.tool_input)
        tool_calls_schema_valid += 1
        candidate_obligations.extend(obl_parsed.obligations)

        emit(
            "stage_progress",
            "synthesis",
            f"Extracted {len(obl_parsed.obligations)} candidate obligations from {doc_id}.",
            {
                "document_id": doc_id,
                "obligations_found": len(obl_parsed.obligations),
                "cache_hit": obl_resp.usage.cache_hit,
                "cache_read_tokens": obl_resp.usage.cache_read_tokens,
            },
        )
        if stage_yield_delay_sec > 0:
            await asyncio.sleep(stage_yield_delay_sec)

    candidate_contradictions: list[ContradictionItem] = []
    doc_pairs = list(itertools.combinations(sorted_doc_ids, 2))
    seen_ctr_keys: set[tuple[str, str, str]] = set()
    ctr_seq = 0

    for doc_a, doc_b in doc_pairs:
        ctr_resp = await provider.invoke_tool(
            ProviderRequest(
                system_prompt=SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
                shared_context=retrieval_ctx.shared_context_prompt,
                user_prompt=(
                    f"Compare documents '{doc_a}' and '{doc_b}' to identify any cross-document "
                    "contradictions in SLAs, notification windows, retention, recovery objectives, "
                    "or security controls. Cite both exact spans verbatim."
                ),
                tool=TOOL_DETECT_CONTRADICTIONS,
                cache_key=retrieval_ctx.cache_key,
                use_prompt_caching=prompt_caching_enabled,
                source_documents=retrieval_ctx.source_map,
                metadata={"document_pair": [doc_a, doc_b]},
            )
        )
        tool_calls_total += 1
        total_usage.add(ctr_resp.usage)
        ctr_parsed = ContradictionDetectionResult.model_validate(ctr_resp.tool_input)
        tool_calls_schema_valid += 1

        for item in ctr_parsed.contradictions:
            dedupe_key = (
                item.topic,
                min(item.citation_a.document_id, item.citation_b.document_id),
                max(item.citation_a.document_id, item.citation_b.document_id),
            )
            if dedupe_key in seen_ctr_keys:
                continue
            seen_ctr_keys.add(dedupe_key)
            ctr_seq += 1
            candidate_contradictions.append(
                item.model_copy(update={"contradiction_id": f"CTR-{ctr_seq:02d}"})
            )

        emit(
            "stage_progress",
            "synthesis",
            f"Analyzed pair ({doc_a} vs {doc_b}): {len(ctr_parsed.contradictions)} conflict(s).",
            {
                "pair": [doc_a, doc_b],
                "contradictions_in_pair": len(ctr_parsed.contradictions),
                "cache_hit": ctr_resp.usage.cache_hit,
            },
        )

    stage_timings_ms["synthesis"] = round((time.perf_counter() - t_stage) * 1000.0, 3)

    # =========================================================================
    # STAGE 3: VERIFICATION — Model + Deterministic verbatim span gate
    # =========================================================================
    t_stage = time.perf_counter()
    emit(
        "stage_started",
        "verification",
        f"Verifying {len(candidate_obligations)} obligations and "
        f"{len(candidate_contradictions)} contradictions against exact character spans.",
        {
            "candidate_obligations": len(candidate_obligations),
            "candidate_contradictions": len(candidate_contradictions),
        },
    )
    if stage_yield_delay_sec > 0:
        await asyncio.sleep(stage_yield_delay_sec)

    # Pass 3A: Model verification call over obligation spans
    obl_claim_payload = [
        {"claim_id": o.obligation_id, "citations": [o.citation.model_dump()]}
        for o in candidate_obligations
    ]
    ver_obl_resp = await provider.invoke_tool(
        ProviderRequest(
            system_prompt=SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
            shared_context=retrieval_ctx.shared_context_prompt,
            user_prompt="Verify every extracted obligation citation matches its exact document span.",
            tool=TOOL_VERIFY_CLAIMS,
            cache_key=retrieval_ctx.cache_key,
            use_prompt_caching=prompt_caching_enabled,
            source_documents=retrieval_ctx.source_map,
            metadata={"claims_to_verify": obl_claim_payload},
        )
    )
    tool_calls_total += 1
    total_usage.add(ver_obl_resp.usage)
    ver_obl_parsed = ClaimVerificationModelResult.model_validate(ver_obl_resp.tool_input)
    tool_calls_schema_valid += 1

    # Pass 3B: Model verification call over contradiction spans
    ctr_claim_payload = [
        {
            "claim_id": c.contradiction_id,
            "citations": [c.citation_a.model_dump(), c.citation_b.model_dump()],
        }
        for c in candidate_contradictions
    ]
    ver_ctr_resp = await provider.invoke_tool(
        ProviderRequest(
            system_prompt=SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
            shared_context=retrieval_ctx.shared_context_prompt,
            user_prompt="Verify every cross-document contradiction citation pair matches exact document spans.",
            tool=TOOL_VERIFY_CLAIMS,
            cache_key=retrieval_ctx.cache_key,
            use_prompt_caching=prompt_caching_enabled,
            source_documents=retrieval_ctx.source_map,
            metadata={"claims_to_verify": ctr_claim_payload},
        )
    )
    tool_calls_total += 1
    total_usage.add(ver_ctr_resp.usage)
    ver_ctr_parsed = ClaimVerificationModelResult.model_validate(ver_ctr_resp.tool_input)
    tool_calls_schema_valid += 1

    model_flagged_ids = {f.claim_id for f in ver_obl_parsed.flagged_claims} | {
        f.claim_id for f in ver_ctr_parsed.flagged_claims
    }

    # Pass 3C: Hard deterministic verbatim byte/character span verification gate
    verification_outcome = run_deterministic_verification(
        obligations=candidate_obligations,
        contradictions=candidate_contradictions,
        source_docs=retrieval_ctx.source_map,
        model_flagged_ids=model_flagged_ids,
        verifier_notes=(
            f"Dual verification passed: {len(ver_obl_parsed.verified_claim_ids)} obligation(s) and "
            f"{len(ver_ctr_parsed.verified_claim_ids)} contradiction(s) confirmed verbatim."
        ),
    )

    stage_timings_ms["verification"] = round((time.perf_counter() - t_stage) * 1000.0, 3)
    emit(
        "verification_result",
        "verification",
        f"Citation gate: {verification_outcome.report.verified_claims}/"
        f"{verification_outcome.report.total_claims_checked} claims verified verbatim "
        f"({verification_outcome.report.rejected_claims_count} rejected).",
        verification_outcome.report.model_dump(),
    )

    # =========================================================================
    # STAGE 4: OUTPUT — Executive audit-trail deliverable synthesis
    # =========================================================================
    t_stage = time.perf_counter()
    emit(
        "stage_started",
        "output",
        "Synthesizing structured audit-trail deliverable from verified claims.",
        {
            "verified_obligations": len(verification_outcome.verified_obligations),
            "verified_contradictions": len(verification_outcome.verified_contradictions),
        },
    )
    if stage_yield_delay_sec > 0:
        await asyncio.sleep(stage_yield_delay_sec)

    synth_resp = await provider.invoke_tool(
        ProviderRequest(
            system_prompt=SYSTEM_PROMPT_ENTERPRISE_AUDITOR,
            shared_context=retrieval_ctx.shared_context_prompt,
            user_prompt=(
                "Synthesize the final executive audit deliverable, risk rating, compliance score, "
                "and prioritized remediation actions using only verified obligations and contradictions."
            ),
            tool=TOOL_SYNTHESIZE_DELIVERABLE,
            cache_key=retrieval_ctx.cache_key,
            use_prompt_caching=prompt_caching_enabled,
            source_documents=retrieval_ctx.source_map,
            metadata={
                "packet_title": packet_title,
                "verified_obligations": [o.model_dump() for o in verification_outcome.verified_obligations],
                "verified_contradictions": [c.model_dump() for c in verification_outcome.verified_contradictions],
            },
        )
    )
    tool_calls_total += 1
    total_usage.add(synth_resp.usage)
    synth_parsed = DeliverableSynthesisResult.model_validate(synth_resp.tool_input)
    tool_calls_schema_valid += 1

    deliverable = AuditDeliverableOut(
        executive_summary=synth_parsed.executive_summary,
        overall_risk_level=synth_parsed.overall_risk_level,
        compliance_score=synth_parsed.compliance_score,
        verified_citation_rate=verification_outcome.report.citation_accuracy,
        obligations=verification_outcome.verified_obligations,
        contradictions=verification_outcome.verified_contradictions,
        verification_report=verification_outcome.report,
        remediation_actions=synth_parsed.remediation_actions,
    )

    stage_timings_ms["output"] = round((time.perf_counter() - t_stage) * 1000.0, 3)
    total_latency_ms = round((time.perf_counter() - t_total_start) * 1000.0, 3)

    emit(
        "workflow_completed",
        "output",
        f"Workflow completed in {total_latency_ms:.1f}ms (risk={deliverable.overall_risk_level}, "
        f"score={deliverable.compliance_score}/100, cost=${total_usage.compute_cost_usd():.5f}).",
        {
            "overall_risk_level": deliverable.overall_risk_level,
            "compliance_score": deliverable.compliance_score,
            "verified_obligations": len(deliverable.obligations),
            "verified_contradictions": len(deliverable.contradictions),
            "estimated_cost_usd": total_usage.compute_cost_usd(),
            "latency_ms": total_latency_ms,
            "cache_read_tokens": total_usage.cache_read_tokens,
            "cache_write_tokens": total_usage.cache_write_tokens,
            "stage_timings_ms": stage_timings_ms,
        },
    )

    return PipelineExecutionResult(
        packet_title=packet_title,
        provider=provider.provider_name,
        model_id=provider.model_id,
        execution_mode=execution_mode,
        prompt_caching_enabled=prompt_caching_enabled,
        cache_key=retrieval_ctx.cache_key,
        deliverable=deliverable,
        usage=total_usage,
        total_latency_ms=total_latency_ms,
        stage_timings_ms=stage_timings_ms,
        tool_calls_total=tool_calls_total,
        tool_calls_schema_valid=tool_calls_schema_valid,
        events=collected_events,
    )


async def execute_persisted_workflow(
    workflow_id: str,
    registry: ProviderRegistry | None = None,
    stage_yield_delay_sec: float = 0.04,
) -> None:
    """Background task executing a persisted WorkflowRun and publishing live SSE events."""
    reg = registry or get_provider_registry()
    broker = get_event_broker()

    db: Session = SessionLocal()
    try:
        run = db.query(WorkflowRun).filter(WorkflowRun.id == workflow_id).first()
        if run is None:
            logger.error("WorkflowRun %s not found", workflow_id)
            return

        packet = db.query(DocumentPacket).filter(DocumentPacket.id == run.packet_id).first()
        if packet is None:
            run.status = "failed"
            run.error_message = f"Packet '{run.packet_id}' not found"
            db.commit()
            return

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

        provider = reg.get_provider(run.provider)  # type: ignore[arg-type]
        run.status = "running"
        run.current_stage = "retrieval"
        db.commit()

        def persist_and_publish(evt: SSEEvent) -> None:
            rec = WorkflowEventRecord(
                workflow_id=workflow_id,
                sequence_num=evt.sequence_num,
                event_type=evt.event_type,
                stage=evt.stage,
                payload=evt.model_dump(mode="json"),
                created_at=evt.timestamp,
            )
            db.add(rec)
            run.current_stage = evt.stage
            db.commit()
            broker.publish(workflow_id, evt)

        result = await run_pipeline_core(
            workflow_id=workflow_id,
            packet_title=packet.title,
            documents=docs,
            provider=provider,
            prompt_caching_enabled=run.prompt_caching_enabled,
            on_event=persist_and_publish,
            stage_yield_delay_sec=stage_yield_delay_sec,
        )

        # Persist final verified AuditDeliverable (Stage 4 DB persistence)
        deliverable_record = AuditDeliverableRecord(
            workflow_id=workflow_id,
            executive_summary=result.deliverable.executive_summary,
            overall_risk_level=result.deliverable.overall_risk_level,
            compliance_score=result.deliverable.compliance_score,
            verified_citation_rate=result.deliverable.verified_citation_rate,
            obligations_json=[o.model_dump(mode="json") for o in result.deliverable.obligations],
            contradictions_json=[c.model_dump(mode="json") for c in result.deliverable.contradictions],
            verification_report_json=result.deliverable.verification_report.model_dump(mode="json"),
            remediation_actions_json=[
                r.model_dump(mode="json") for r in result.deliverable.remediation_actions
            ],
        )
        db.add(deliverable_record)

        run.status = "completed"
        run.current_stage = "output"
        run.execution_mode = result.execution_mode
        run.cache_key = result.cache_key
        run.total_input_tokens = result.usage.input_tokens
        run.cache_write_tokens = result.usage.cache_write_tokens
        run.cache_read_tokens = result.usage.cache_read_tokens
        run.total_output_tokens = result.usage.output_tokens
        run.estimated_cost_usd = result.usage.compute_cost_usd()
        run.latency_ms = result.total_latency_ms
        run.stage_timings_ms = result.stage_timings_ms
        run.completed_at = datetime.now(UTC)
        db.commit()

    except Exception as exc:
        logger.exception("Workflow %s failed: %s", workflow_id, exc)
        run = db.query(WorkflowRun).filter(WorkflowRun.id == workflow_id).first()
        if run is not None:
            run.status = "failed"
            run.error_message = str(exc)
            last_seq = (
                db.query(WorkflowEventRecord)
                .filter(WorkflowEventRecord.workflow_id == workflow_id)
                .count()
            )
            err_evt = SSEEvent(
                event_type="error",
                workflow_id=workflow_id,
                sequence_num=last_seq + 1,
                stage=run.current_stage if run.current_stage in {"retrieval", "synthesis", "verification", "output"} else "output",  # type: ignore[arg-type]
                timestamp=datetime.now(UTC),
                message=f"Workflow error: {exc}",
                data={"error_type": type(exc).__name__, "detail": str(exc)},
            )
            db.add(
                WorkflowEventRecord(
                    workflow_id=workflow_id,
                    sequence_num=err_evt.sequence_num,
                    event_type=err_evt.event_type,
                    stage=err_evt.stage,
                    payload=err_evt.model_dump(mode="json"),
                    created_at=err_evt.timestamp,
                )
            )
            db.commit()
            broker.publish(workflow_id, err_evt)
    finally:
        broker.publish(workflow_id, None)
        db.close()


async def stream_workflow_sse(workflow_id: str) -> AsyncIterator[str]:
    """Async SSE generator: replays persisted DB events, then streams live events until terminal."""
    broker = get_event_broker()
    queue = broker.subscribe(workflow_id)
    last_sent_seq = 0

    try:
        # 1. Replay already-persisted events from DB (reload-safe)
        db = SessionLocal()
        try:
            run = db.query(WorkflowRun).filter(WorkflowRun.id == workflow_id).first()
            if run is None:
                missing_evt = SSEEvent(
                    event_type="error",
                    workflow_id=workflow_id,
                    sequence_num=1,
                    stage="retrieval",
                    timestamp=datetime.now(UTC),
                    message=f"Workflow '{workflow_id}' not found",
                    data={"status_code": 404},
                )
                yield f"event: error\ndata: {missing_evt.model_dump_json()}\n\n"
                return

            existing_events = (
                db.query(WorkflowEventRecord)
                .filter(WorkflowEventRecord.workflow_id == workflow_id)
                .order_by(WorkflowEventRecord.sequence_num.asc())
                .all()
            )
            for rec in existing_events:
                evt = SSEEvent.model_validate(rec.payload)
                last_sent_seq = max(last_sent_seq, evt.sequence_num)
                yield f"event: {evt.event_type}\ndata: {evt.model_dump_json()}\n\n"

            if run.status in {"completed", "failed"}:
                return
        finally:
            db.close()

        # 2. Stream live events from non-blocking asyncio.Queue
        while True:
            try:
                evt = await asyncio.wait_for(queue.get(), timeout=15.0)
            except TimeoutError:
                # Keepalive comment prevents proxy timeouts
                yield ": keepalive\n\n"
                db = SessionLocal()
                try:
                    run = db.query(WorkflowRun).filter(WorkflowRun.id == workflow_id).first()
                    if run is None or run.status in {"completed", "failed"}:
                        break
                finally:
                    db.close()
                continue

            if evt is None:
                break
            if evt.sequence_num <= last_sent_seq:
                continue
            last_sent_seq = evt.sequence_num
            yield f"event: {evt.event_type}\ndata: {evt.model_dump_json()}\n\n"
            if evt.event_type in {"workflow_completed", "error"}:
                break
    finally:
        broker.unsubscribe(workflow_id, queue)
