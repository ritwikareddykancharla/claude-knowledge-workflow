"""Stage 3: Deterministic + model citation-span verification gate.

Every obligation and cross-document contradiction must pass exact verbatim span
verification (`source_docs[document_id][span_start:span_end] == quote`) before
being persisted into the database. Ungrounded claims are strictly rejected.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.workflow import (
    CitationSpan,
    ContradictionItem,
    ObligationItem,
    RejectedClaim,
    VerificationReport,
)


@dataclass
class VerificationOutcome:
    verified_obligations: list[ObligationItem]
    verified_contradictions: list[ContradictionItem]
    report: VerificationReport


def verify_single_citation(citation: CitationSpan, source_docs: dict[str, str]) -> tuple[bool, str]:
    """Deterministically verify that citation matches source document verbatim at span offset."""
    content = source_docs.get(citation.document_id)
    if content is None:
        return False, f"Cited document_id '{citation.document_id}' does not exist in packet"

    if citation.span_start < 0 or citation.span_end > len(content):
        return (
            False,
            f"Span [{citation.span_start}:{citation.span_end}] out of bounds for "
            f"'{citation.document_id}' (length {len(content)})",
        )

    actual_slice = content[citation.span_start : citation.span_end]
    if actual_slice != citation.quote:
        return (
            False,
            f"Verbatim mismatch at {citation.document_id}[{citation.span_start}:{citation.span_end}]: "
            f"expected {actual_slice!r:.80}, got {citation.quote!r:.80}",
        )

    return True, "ok"


def run_deterministic_verification(
    obligations: list[ObligationItem],
    contradictions: list[ContradictionItem],
    source_docs: dict[str, str],
    model_flagged_ids: set[str] | None = None,
    verifier_notes: str = "",
) -> VerificationOutcome:
    """Verify all candidate claims; drop ungrounded claims before DB persistence."""
    flagged_by_model = model_flagged_ids or set()
    verified_obligations: list[ObligationItem] = []
    verified_contradictions: list[ContradictionItem] = []
    rejected: list[RejectedClaim] = []

    for obl in obligations:
        ok, reason = verify_single_citation(obl.citation, source_docs)
        if ok and obl.obligation_id in flagged_by_model:
            ok = False
            reason = "Flagged as ungrounded by Stage 3 verification model"

        if ok:
            verified_obligations.append(obl.model_copy(update={"verified": True}))
        else:
            rejected.append(
                RejectedClaim(
                    claim_type="obligation",
                    claim_id=obl.obligation_id,
                    reason=reason,
                    document_id=obl.citation.document_id,
                    span_start=obl.citation.span_start,
                    span_end=obl.citation.span_end,
                )
            )

    for ctr in contradictions:
        ok_a, reason_a = verify_single_citation(ctr.citation_a, source_docs)
        ok_b, reason_b = verify_single_citation(ctr.citation_b, source_docs)

        if not ok_a:
            rejected.append(
                RejectedClaim(
                    claim_type="contradiction",
                    claim_id=ctr.contradiction_id,
                    reason=f"citation_a failed: {reason_a}",
                    document_id=ctr.citation_a.document_id,
                    span_start=ctr.citation_a.span_start,
                    span_end=ctr.citation_a.span_end,
                )
            )
            continue

        if not ok_b:
            rejected.append(
                RejectedClaim(
                    claim_type="contradiction",
                    claim_id=ctr.contradiction_id,
                    reason=f"citation_b failed: {reason_b}",
                    document_id=ctr.citation_b.document_id,
                    span_start=ctr.citation_b.span_start,
                    span_end=ctr.citation_b.span_end,
                )
            )
            continue

        if ctr.contradiction_id in flagged_by_model:
            rejected.append(
                RejectedClaim(
                    claim_type="contradiction",
                    claim_id=ctr.contradiction_id,
                    reason="Flagged as ungrounded by Stage 3 verification model",
                    document_id=ctr.citation_a.document_id,
                    span_start=ctr.citation_a.span_start,
                    span_end=ctr.citation_a.span_end,
                )
            )
            continue

        verified_contradictions.append(ctr.model_copy(update={"verified": True}))

    total_checked = len(obligations) + len(contradictions)
    verified_count = len(verified_obligations) + len(verified_contradictions)
    accuracy = round(verified_count / total_checked, 4) if total_checked > 0 else 1.0

    report = VerificationReport(
        total_claims_checked=total_checked,
        verified_claims=verified_count,
        rejected_claims_count=len(rejected),
        citation_accuracy=accuracy,
        all_citations_verified=(len(rejected) == 0),
        rejected_claims=rejected,
        verifier_notes=verifier_notes
        or (
            f"Deterministic span gate checked {total_checked} claims: "
            f"{verified_count} verified verbatim, {len(rejected)} rejected."
        ),
    )

    return VerificationOutcome(
        verified_obligations=verified_obligations,
        verified_contradictions=verified_contradictions,
        report=report,
    )
