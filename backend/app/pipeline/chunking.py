"""Stage 1: Deterministic document chunking, offset indexing, and prompt-cache key construction."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class SourceDocumentInput:
    doc_id: str
    title: str
    doc_type: str
    version: str
    content: str


@dataclass(frozen=True)
class DocumentChunk:
    chunk_id: str
    document_id: str
    chunk_index: int
    span_start: int
    span_end: int
    text: str


@dataclass(frozen=True)
class RetrievalContext:
    cache_key: str
    shared_context_prompt: str
    chunks: list[DocumentChunk]
    source_map: dict[str, str]
    total_chars: int


def chunk_document(doc: SourceDocumentInput, max_chunk_chars: int = 900) -> list[DocumentChunk]:
    """Split a document on paragraph/line boundaries while preserving exact character offsets."""
    content = doc.content
    chunks: list[DocumentChunk] = []
    pos = 0
    idx = 0
    total = len(content)

    while pos < total:
        end = min(total, pos + max_chunk_chars)
        if end < total:
            # Prefer paragraph or newline boundary so sentences stay intact
            split_at = content.rfind("\n\n", pos, end)
            if split_at == -1 or split_at <= pos + 150:
                split_at = content.rfind("\n", pos, end)
            if split_at == -1 or split_at <= pos + 150:
                split_at = content.rfind(". ", pos, end)
                if split_at != -1:
                    split_at += 1
            if split_at != -1 and split_at > pos:
                end = split_at

        chunk_text = content[pos:end]
        if chunk_text.strip():
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{doc.doc_id}#chunk-{idx:02d}",
                    document_id=doc.doc_id,
                    chunk_index=idx,
                    span_start=pos,
                    span_end=end,
                    text=chunk_text,
                )
            )
            idx += 1
        pos = end
        # Advance past leading whitespace separator between chunks while tracking exact offset
        while pos < total and content[pos] in "\r\n":
            pos += 1

    return chunks


def build_shared_retrieval_context(documents: Sequence[SourceDocumentInput]) -> RetrievalContext:
    """Build deterministic shared-context prefix and SHA-256 prompt-cache key."""
    sorted_docs = sorted(documents, key=lambda d: d.doc_id)
    hasher = hashlib.sha256()
    sections: list[str] = ["<enterprise_document_packet>"]
    all_chunks: list[DocumentChunk] = []
    source_map: dict[str, str] = {}
    total_chars = 0

    for doc in sorted_docs:
        source_map[doc.doc_id] = doc.content
        total_chars += len(doc.content)
        hasher.update(f"{doc.doc_id}:{doc.version}:{len(doc.content)}\n".encode())
        hasher.update(doc.content.encode("utf-8"))

        doc_chunks = chunk_document(doc)
        all_chunks.extend(doc_chunks)

        sections.append(
            f'<document id="{doc.doc_id}" type="{doc.doc_type}" version="{doc.version}" '
            f'title="{doc.title}" chars="{len(doc.content)}">\n{doc.content}\n</document>'
        )

    sections.append("</enterprise_document_packet>")
    shared_context = "\n\n".join(sections)
    cache_key = hasher.hexdigest()[:32]

    return RetrievalContext(
        cache_key=cache_key,
        shared_context_prompt=shared_context,
        chunks=all_chunks,
        source_map=source_map,
        total_chars=total_chars,
    )
