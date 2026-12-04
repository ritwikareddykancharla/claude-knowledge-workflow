"""Multi-document packet upload, listing, and retrieval endpoints."""

from __future__ import annotations

import hashlib
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.db.models import DocumentPacket, PacketDocument, User
from app.schemas.packets import PacketCreate, PacketOut, PacketSummary

router = APIRouter(prefix="/packets", tags=["packets"])


@router.get("", response_model=list[PacketSummary])
def list_packets(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> list[PacketSummary]:
    packets = (
        db.query(DocumentPacket)
        .order_by(DocumentPacket.is_sample.desc(), DocumentPacket.created_at.desc())
        .all()
    )
    return [
        PacketSummary(
            id=p.id,
            title=p.title,
            domain=p.domain,
            description=p.description,
            is_sample=p.is_sample,
            document_count=len(p.documents),
            total_chars=sum(d.char_count for d in p.documents),
            created_at=p.created_at,
        )
        for p in packets
    ]


@router.get("/{packet_id}", response_model=PacketOut)
def get_packet(
    packet_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> PacketOut:
    packet = db.query(DocumentPacket).filter(DocumentPacket.id == packet_id).first()
    if packet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Packet not found")
    return PacketOut.model_validate(packet)


@router.post("", response_model=PacketOut, status_code=status.HTTP_201_CREATED)
def create_packet(
    payload: PacketCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PacketOut:
    seen_doc_ids: set[str] = set()
    for doc in payload.documents:
        if doc.doc_id in seen_doc_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Duplicate doc_id '{doc.doc_id}' within packet",
            )
        seen_doc_ids.add(doc.doc_id)

    packet_id = f"pkt-usr-{uuid.uuid4().hex[:10]}"
    packet = DocumentPacket(
        id=packet_id,
        title=payload.title.strip(),
        domain=payload.domain.strip(),
        description=payload.description.strip(),
        is_sample=False,
        owner_id=current_user.id,
    )
    db.add(packet)
    for doc in payload.documents:
        db.add(
            PacketDocument(
                packet_id=packet_id,
                doc_id=doc.doc_id,
                title=doc.title.strip(),
                doc_type=doc.doc_type,
                version=doc.version,
                content=doc.content,
                char_count=len(doc.content),
                sha256=hashlib.sha256(doc.content.encode("utf-8")).hexdigest(),
            )
        )
    db.commit()
    db.refresh(packet)
    return PacketOut.model_validate(packet)
