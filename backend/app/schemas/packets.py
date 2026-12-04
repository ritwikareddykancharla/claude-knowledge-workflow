"""Multi-document packet schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentInput(BaseModel):
    doc_id: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    title: str = Field(..., min_length=2, max_length=255)
    doc_type: Literal["sop", "msa", "runbook", "policy", "dpa", "sla"] = "sop"
    version: str = Field(default="1.0", max_length=32)
    content: str = Field(..., min_length=20)


class PacketCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=255)
    domain: str = Field(default="enterprise_compliance", min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)
    documents: list[DocumentInput] = Field(..., min_length=1, max_length=20)


class PacketDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    doc_id: str
    title: str
    doc_type: str
    version: str
    content: str
    char_count: int
    sha256: str


class PacketSummary(BaseModel):
    id: str
    title: str
    domain: str
    description: str
    is_sample: bool
    document_count: int
    total_chars: int
    created_at: datetime


class PacketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    domain: str
    description: str
    is_sample: bool
    created_at: datetime
    documents: list[PacketDocumentOut]
