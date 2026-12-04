"""SQLAlchemy 2.0 ORM models for enterprise knowledge workflows."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid_str() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), default="analyst", nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class DocumentPacket(Base):
    __tablename__ = "document_packets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid_str)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    domain: Mapped[str] = mapped_column(String(120), default="enterprise_compliance", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    owner_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    documents: Mapped[list[PacketDocument]] = relationship(
        back_populates="packet",
        cascade="all, delete-orphan",
        order_by="PacketDocument.doc_id",
    )
    workflows: Mapped[list[WorkflowRun]] = relationship(
        back_populates="packet",
        cascade="all, delete-orphan",
    )


class PacketDocument(Base):
    __tablename__ = "packet_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    packet_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("document_packets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    doc_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(64), nullable=False)  # sop | msa | runbook | policy
    version: Mapped[str] = mapped_column(String(32), default="1.0", nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    packet: Mapped[DocumentPacket] = relationship(back_populates="documents")


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    packet_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("document_packets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # anthropic | bedrock | local
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(32), default="simulated_offline", nullable=False)
    prompt_caching_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    current_stage: Mapped[str] = mapped_column(String(32), default="retrieval", nullable=False)
    cache_key: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Telemetry persisted incrementally so reload preserves exact metrics
    total_input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    stage_timings_ms: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    packet: Mapped[DocumentPacket] = relationship(back_populates="workflows")
    events: Mapped[list[WorkflowEventRecord]] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        order_by="WorkflowEventRecord.sequence_num",
    )
    deliverable: Mapped[AuditDeliverableRecord | None] = relationship(
        back_populates="workflow",
        cascade="all, delete-orphan",
        uselist=False,
    )


class WorkflowEventRecord(Base):
    __tablename__ = "workflow_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sequence_num: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    workflow: Mapped[WorkflowRun] = relationship(back_populates="events")


class AuditDeliverableRecord(Base):
    __tablename__ = "audit_deliverables"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    workflow_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_runs.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)
    overall_risk_level: Mapped[str] = mapped_column(String(32), nullable=False)
    compliance_score: Mapped[float] = mapped_column(Float, nullable=False)
    verified_citation_rate: Mapped[float] = mapped_column(Float, nullable=False)
    obligations_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    contradictions_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    verification_report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    remediation_actions_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    workflow: Mapped[WorkflowRun] = relationship(back_populates="deliverable")
