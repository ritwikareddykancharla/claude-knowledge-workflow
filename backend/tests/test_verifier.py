"""Tests for Stage 3 deterministic span-citation verification & ungrounded claim rejection."""

from __future__ import annotations

from app.pipeline.verifier import run_deterministic_verification, verify_single_citation
from app.schemas.workflow import CitationSpan, ContradictionItem, ObligationItem


def test_exact_verbatim_citations_pass_verification() -> None:
    sop_text = "Section 1. SecOps must notify the CISO within 4 hours of detection."
    msa_text = "Clause 6.2 Vendor will notify Customer within 72 hours after forensic triage."
    source_docs = {"SOP-01": sop_text, "MSA-01": msa_text}

    quote_a = "SecOps must notify the CISO within 4 hours of detection."
    start_a = sop_text.index(quote_a)
    end_a = start_a + len(quote_a)

    quote_b = "Vendor will notify Customer within 72 hours after forensic triage."
    start_b = msa_text.index(quote_b)
    end_b = start_b + len(quote_b)

    obl = ObligationItem(
        obligation_id="OBL-1",
        category="incident_notification",
        owner="SecOps",
        requirement="Notify CISO within 4 hours",
        metric_value="4 hours",
        severity="critical",
        citation=CitationSpan(document_id="SOP-01", span_start=start_a, span_end=end_a, quote=quote_a),
    )
    ctr = ContradictionItem(
        contradiction_id="CTR-1",
        topic="Security Incident Notification Window",
        severity="critical",
        description="SOP requires 4 hours while MSA specifies 72 hours.",
        value_a="4 hours",
        value_b="72 hours",
        citation_a=CitationSpan(document_id="SOP-01", span_start=start_a, span_end=end_a, quote=quote_a),
        citation_b=CitationSpan(document_id="MSA-01", span_start=start_b, span_end=end_b, quote=quote_b),
        recommended_resolution="Amend MSA Clause 6.2 to 4 hours.",
    )

    outcome = run_deterministic_verification([obl], [ctr], source_docs)
    assert outcome.report.all_citations_verified is True
    assert outcome.report.citation_accuracy == 1.0
    assert outcome.report.rejected_claims_count == 0
    assert len(outcome.verified_obligations) == 1
    assert outcome.verified_obligations[0].verified is True
    assert len(outcome.verified_contradictions) == 1
    assert outcome.verified_contradictions[0].verified is True


def test_ungrounded_claims_are_rejected_before_db_persistence() -> None:
    sop_text = "Section 1. SecOps must notify the CISO within 4 hours of detection."
    msa_text = "Clause 6.2 Vendor will notify Customer within 72 hours after forensic triage."
    source_docs = {"SOP-01": sop_text, "MSA-01": msa_text}

    valid_quote = "SecOps must notify the CISO within 4 hours of detection."
    valid_start = sop_text.index(valid_quote)
    valid_end = valid_start + len(valid_quote)

    # 1. Valid obligation
    good_obl = ObligationItem(
        obligation_id="OBL-GOOD",
        category="incident_notification",
        owner="SecOps",
        requirement="Valid grounded obligation",
        citation=CitationSpan(
            document_id="SOP-01",
            span_start=valid_start,
            span_end=valid_end,
            quote=valid_quote,
        ),
    )

    # 2. Paraphrased / altered quote (same length, wrong characters -> must be rejected!)
    tampered_quote = "SecOps must notify the CISO within 9 hours of detection."
    tampered_obl = ObligationItem(
        obligation_id="OBL-TAMPERED",
        category="incident_notification",
        owner="SecOps",
        requirement="Fabricated 9 hour requirement",
        citation=CitationSpan(
            document_id="SOP-01",
            span_start=valid_start,
            span_end=valid_end,
            quote=tampered_quote,
        ),
    )

    # 3. Unknown document_id -> must be rejected!
    ghost_quote = "Fabricated clause from nonexistent doc"
    ghost_obl = ObligationItem(
        obligation_id="OBL-GHOST-DOC",
        category="rto_recovery",
        owner="Vendor",
        requirement="Fabricated ghost doc obligation",
        citation=CitationSpan(
            document_id="SOP-999",
            span_start=0,
            span_end=len(ghost_quote),
            quote=ghost_quote,
        ),
    )

    # 4. Out-of-bounds offset -> must be rejected!
    oob_quote = "Out of bounds text"
    oob_obl = ObligationItem(
        obligation_id="OBL-OOB",
        category="data_retention",
        owner="Vendor",
        requirement="Out of bounds citation",
        citation=CitationSpan(
            document_id="MSA-01",
            span_start=500,
            span_end=500 + len(oob_quote),
            quote=oob_quote,
        ),
    )

    # 5. Contradiction where citation_a is valid but citation_b is hallucinated -> must be rejected!
    bad_ctr = ContradictionItem(
        contradiction_id="CTR-HALLUCINATED",
        topic="Incident Notice",
        severity="critical",
        description="Hallucinated second citation",
        value_a="4 hours",
        value_b="99 hours",
        citation_a=CitationSpan(
            document_id="SOP-01",
            span_start=valid_start,
            span_end=valid_end,
            quote=valid_quote,
        ),
        citation_b=CitationSpan(
            document_id="MSA-01",
            span_start=0,
            span_end=20,
            quote="Hallucinated 20 char",
        ),
        recommended_resolution="Should not be persisted.",
    )

    outcome = run_deterministic_verification(
        obligations=[good_obl, tampered_obl, ghost_obl, oob_obl],
        contradictions=[bad_ctr],
        source_docs=source_docs,
    )

    assert len(outcome.verified_obligations) == 1
    assert outcome.verified_obligations[0].obligation_id == "OBL-GOOD"
    assert len(outcome.verified_contradictions) == 0
    assert outcome.report.total_claims_checked == 5
    assert outcome.report.verified_claims == 1
    assert outcome.report.rejected_claims_count == 4
    assert outcome.report.all_citations_verified is False
    assert outcome.report.citation_accuracy == 0.2

    rejected_ids = {r.claim_id for r in outcome.report.rejected_claims}
    assert rejected_ids == {"OBL-TAMPERED", "OBL-GHOST-DOC", "OBL-OOB", "CTR-HALLUCINATED"}

    ok, reason = verify_single_citation(tampered_obl.citation, source_docs)
    assert ok is False
    assert "mismatch" in reason.lower()
