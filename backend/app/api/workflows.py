"""Workflow execution, reload-safe state persistence, typed SSE streaming, and provider toggle."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_current_user_sse, get_db
from app.db.models import DocumentPacket, User, WorkflowRun
from app.pipeline.orchestrator import execute_persisted_workflow, stream_workflow_sse
from app.providers.registry import get_provider_registry
from app.schemas.workflow import (
    AuditDeliverableOut,
    ContradictionItem,
    ObligationItem,
    ProviderConfigOut,
    ProviderSwitchRequest,
    RemediationAction,
    TokenUsageSummary,
    VerificationReport,
    WorkflowCreateRequest,
    WorkflowEventOut,
    WorkflowRunOut,
)

router = APIRouter(tags=["workflows"])

# Keep strong references to background asyncio tasks so GC never drops them mid-flight
_background_tasks: set[asyncio.Task[None]] = set()


def _serialize_workflow(run: WorkflowRun) -> WorkflowRunOut:
    total_in = run.total_input_tokens + run.cache_write_tokens + run.cache_read_tokens
    hit_ratio = round(run.cache_read_tokens / total_in, 4) if total_in > 0 else 0.0

    deliverable_out: AuditDeliverableOut | None = None
    if run.deliverable is not None:
        d = run.deliverable
        deliverable_out = AuditDeliverableOut(
            executive_summary=d.executive_summary,
            overall_risk_level=d.overall_risk_level,  # type: ignore[arg-type]
            compliance_score=d.compliance_score,
            verified_citation_rate=d.verified_citation_rate,
            obligations=[ObligationItem.model_validate(o) for o in d.obligations_json],
            contradictions=[ContradictionItem.model_validate(c) for c in d.contradictions_json],
            verification_report=VerificationReport.model_validate(d.verification_report_json),
            remediation_actions=[RemediationAction.model_validate(r) for r in d.remediation_actions_json],
        )

    return WorkflowRunOut(
        id=run.id,
        packet_id=run.packet_id,
        provider=run.provider,
        model_id=run.model_id,
        execution_mode=run.execution_mode,
        prompt_caching_enabled=run.prompt_caching_enabled,
        status=run.status,
        current_stage=run.current_stage,
        cache_key=run.cache_key,
        usage=TokenUsageSummary(
            input_tokens=run.total_input_tokens,
            cache_write_tokens=run.cache_write_tokens,
            cache_read_tokens=run.cache_read_tokens,
            output_tokens=run.total_output_tokens,
            estimated_cost_usd=run.estimated_cost_usd,
            cache_hit_ratio=hit_ratio,
        ),
        latency_ms=run.latency_ms,
        stage_timings_ms=run.stage_timings_ms or {},
        error_message=run.error_message,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
        events=[WorkflowEventOut.model_validate(e) for e in run.events],
        deliverable=deliverable_out,
    )


@router.get("/providers", response_model=ProviderConfigOut)
def get_provider_config(_user: User = Depends(get_current_user)) -> ProviderConfigOut:
    registry = get_provider_registry()
    return ProviderConfigOut(**registry.status_snapshot())


@router.put("/providers/active", response_model=ProviderConfigOut)
def switch_active_provider(
    payload: ProviderSwitchRequest,
    _user: User = Depends(get_current_user),
) -> ProviderConfigOut:
    registry = get_provider_registry()
    registry.switch_provider(
        provider=payload.provider,
        prompt_caching_enabled=payload.prompt_caching_enabled,
    )
    return ProviderConfigOut(**registry.status_snapshot())


@router.post("/workflows", response_model=WorkflowRunOut, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    payload: WorkflowCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkflowRunOut:
    packet = db.query(DocumentPacket).filter(DocumentPacket.id == payload.packet_id).first()
    if packet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document packet not found")

    registry = get_provider_registry()
    provider_name = payload.provider or registry.active_provider_name
    provider = registry.get_provider(provider_name)

    run = WorkflowRun(
        packet_id=packet.id,
        user_id=current_user.id,
        provider=provider.provider_name,
        model_id=provider.model_id,
        execution_mode="live" if getattr(provider, "is_live_configured", False) else "simulated_offline",
        prompt_caching_enabled=payload.prompt_caching_enabled,
        status="queued",
        current_stage="retrieval",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    # Launch non-blocking background coroutine on the event loop
    task = asyncio.create_task(execute_persisted_workflow(run.id, registry=registry))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return _serialize_workflow(run)


@router.get("/workflows", response_model=list[WorkflowRunOut])
def list_workflows(
    limit: int = 25,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[WorkflowRunOut]:
    runs = (
        db.query(WorkflowRun)
        .order_by(WorkflowRun.created_at.desc())
        .limit(min(max(limit, 1), 100))
        .all()
    )
    return [_serialize_workflow(r) for r in runs]


@router.get("/workflows/{workflow_id}", response_model=WorkflowRunOut)
def get_workflow_state(
    workflow_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> WorkflowRunOut:
    """Reload-safe persisted state endpoint returning workflow progress, events, and deliverable."""
    run = db.query(WorkflowRun).filter(WorkflowRun.id == workflow_id).first()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow run not found")
    return _serialize_workflow(run)


@router.get("/workflows/{workflow_id}/stream")
async def stream_workflow(
    workflow_id: str,
    _user: User = Depends(get_current_user_sse),
) -> StreamingResponse:
    """Streaming SSE contract emitting typed JSON events without blocking worker threads."""
    return StreamingResponse(
        stream_workflow_sse(workflow_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
