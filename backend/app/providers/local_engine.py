"""Deterministic offline Claude knowledge synthesis engine with real prefix-cache indexing.

Used automatically when live Anthropic/Bedrock credentials are absent, or when
LLM_PROVIDER=local. Operates generically over any multi-document enterprise packet
(SOPs, Vendor MSAs, DPAs, Operational Runbooks) without packet-specific hardcoding.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from app.providers.base import ProviderRequest, ProviderResponse, TokenUsage

# Sentence boundary splitter preserving decimal numbers (e.g. 99.95%, CVSS 9.0) and abbreviations
SENTENCE_RE = re.compile(
    r"(?:(?:Inc|Corp|Ltd|LLP|vs)\.|[^\n.!?]|\.(?=\d))+(?:[.!?]+|(?=\n|$))"
)

OBLIGATION_VERBS_RE = re.compile(
    r"\b(shall|must|required to|will maintain|will notify|will complete|will provide|"
    r"will remediate|will rotate|will retain|will delete|will respond|will execute|"
    r"commits to|obligated to|guarantees?|mandates?|enforces?|target(?:s|ed)?|sla of|"
    r"within \d+|at least \d+|every \d+|no later than|not exceed)\b",
    re.IGNORECASE,
)

# Policy topic detectors: (topic_key, display_name, keyword_regex, value_kind)
TOPIC_DEFINITIONS: list[tuple[str, str, re.Pattern[str], str]] = [
    (
        "incident_notification",
        "Security Incident Notification Window",
        re.compile(r"\b(breach|security incident|incident notification|notify (?:customer|security|ciso|client)|data breach)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "rto_recovery",
        "Recovery Time Objective (RTO)",
        re.compile(r"\b(rto|recovery time objective|service restoration|failover recovery|restore production)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "rpo_data_loss",
        "Recovery Point Objective (RPO)",
        re.compile(r"\b(rpo|recovery point objective|maximum data loss|replication lag)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "data_retention",
        "Audit & Data Retention Period",
        re.compile(r"(?<!-)\b(retain(?:ed|s|ing)?|retention period|log retention|archival purge|stored for)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "uptime_sla",
        "Service Availability / Uptime SLA",
        re.compile(r"\b(uptime|availability|monthly availability|service level)\b", re.IGNORECASE),
        "percent",
    ),
    (
        "patch_remediation",
        "Critical Vulnerability Patching SLA",
        re.compile(r"\b(patch(?:ed|ing)?|remediat(?:e|ed|es|ing|ion)|cve|critical vulnerabilit(?:y|ies)|zero-day)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "encryption_rotation",
        "Cryptographic Key Rotation Interval",
        re.compile(r"\b(key rotation|rotat(?:e|ed|es|ing)[^.\n]{0,55}keys?|cmk rotation)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "subprocessor_notice",
        "Subprocessor Onboarding Advance Notice",
        re.compile(r"\b(subprocessor|sub-processor|fourth-party|third-party processor)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "backup_frequency",
        "Automated Backup Cadence",
        re.compile(r"\b(backup(?:s)?|snapshot(?:s)?|point-in-time recovery)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "access_review",
        "Privileged Access Review Cadence",
        re.compile(r"\b(access review|recertif(?:y|ication)|privileged access|iam entitlement)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "data_deletion",
        "Post-Termination Data Purge Window",
        re.compile(r"\b(delete|purge|sanitize|cryptographic erasure|destroy(?:ed)? upon termination)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "escalation_sla",
        "Sev-1 / P1 On-Call Escalation SLA",
        re.compile(r"\b(sev-?1|p1|pager|on-call|acknowledg(?:e|ment)|escalat(?:e|ion))\b", re.IGNORECASE),
        "duration",
    ),
    (
        "audit_rights",
        "Customer Audit Notice Window",
        re.compile(r"\b(audit notice|on-site audit|penetration test|soc ?2|compliance audit)\b", re.IGNORECASE),
        "duration",
    ),
    (
        "change_approval",
        "Change Management Lead Time",
        re.compile(r"\b(change advisory|cab approval|change request|deployment freeze|change window)\b", re.IGNORECASE),
        "duration",
    ),
]

DURATION_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|yrs?)\b",
    re.IGNORECASE,
)
PERCENT_RE = re.compile(r"\b(\d{2,3}(?:\.\d+)?)\s*%")

OWNER_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(vendor|provider|processor|supplier)\b", re.IGNORECASE), "Vendor / Service Provider"),
    (re.compile(r"\b(sre|on-call|platform team|operations|ops)\b", re.IGNORECASE), "SRE / Platform Operations"),
    (re.compile(r"\b(security|secops|ciso|infosec|soc)\b", re.IGNORECASE), "Information Security (SecOps)"),
    (re.compile(r"\b(compliance|legal|privacy|dpo|audit)\b", re.IGNORECASE), "Legal & Compliance"),
    (re.compile(r"\b(engineering|devsecops|dba|infrastructure)\b", re.IGNORECASE), "Infrastructure Engineering"),
]


@dataclass
class IndexedSentence:
    document_id: str
    span_start: int
    span_end: int
    quote: str
    is_obligation: bool
    topics: list[tuple[str, str, str, float, str]]  # (topic_key, topic_label, raw_val, norm_val, kind)
    owner: str
    severity: Literal["critical", "high", "medium", "low"]


@dataclass
class IndexedPacketContext:
    cache_key: str
    created_at: float
    doc_token_counts: dict[str, int]
    total_context_tokens: int
    sentences_by_doc: dict[str, list[IndexedSentence]] = field(default_factory=dict)
    token_index: dict[str, int] = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """Deterministic Claude-like token estimator (~3.8 chars per token)."""
    if not text:
        return 0
    return max(1, int(len(text) / 3.8) + text.count("\n") // 4)


def _normalize_duration_to_hours(value: float, unit: str) -> float:
    u = unit.lower().rstrip("s")
    if u in {"minute", "min"}:
        return value / 60.0
    if u in {"hour", "hr"}:
        return value
    if u == "day":
        return value * 24.0
    if u == "week":
        return value * 24.0 * 7.0
    if u == "month":
        return value * 24.0 * 30.0
    if u in {"year", "yr"}:
        return value * 24.0 * 365.0
    return value


def _infer_owner(sentence: str, doc_id: str) -> str:
    for pattern, label in OWNER_PATTERNS:
        if pattern.search(sentence):
            return label
    upper = doc_id.upper()
    if "MSA" in upper or "DPA" in upper:
        return "Vendor / Service Provider"
    if "RBK" in upper or "RUN" in upper:
        return "SRE / Platform Operations"
    return "Compliance & Policy Owner"


def _infer_severity(topic_key: str, sentence: str) -> Literal["critical", "high", "medium", "low"]:
    lower = sentence.lower()
    if topic_key in {"incident_notification", "rto_recovery", "rpo_data_loss", "encryption_rotation", "patch_remediation"}:
        return "critical"
    if any(w in lower for w in ("critical", "sev-1", "p1", "breach", "zero-day", "immutable")):
        return "critical"
    if topic_key in {"uptime_sla", "data_retention", "data_deletion", "escalation_sla", "subprocessor_notice"}:
        return "high"
    if "shall" in lower or "must" in lower:
        return "high"
    return "medium"


def _extract_topic_metrics(sentence: str) -> list[tuple[str, str, str, float, str]]:
    found: list[tuple[str, str, str, float, str]] = []
    for topic_key, topic_label, kw_re, value_kind in TOPIC_DEFINITIONS:
        if not kw_re.search(sentence):
            continue
        if value_kind == "percent":
            match = PERCENT_RE.search(sentence)
            if match:
                val = float(match.group(1))
                found.append((topic_key, topic_label, f"{match.group(1)}%", val, "percent"))
        else:
            match = DURATION_RE.search(sentence)
            if match:
                num = float(match.group(1))
                unit = match.group(2)
                norm = _normalize_duration_to_hours(num, unit)
                raw = f"{match.group(1)} {unit}"
                found.append((topic_key, topic_label, raw, norm, "duration"))
    return found


def index_packet_documents(cache_key: str, source_documents: dict[str, str], shared_context: str) -> IndexedPacketContext:
    """Perform full lexical tokenization, sentence span indexing, and policy metric extraction."""
    sentences_by_doc: dict[str, list[IndexedSentence]] = {}
    doc_token_counts: dict[str, int] = {}
    token_index: dict[str, int] = {}

    # Real lexical indexing pass across full shared context (represents prefix prefill work)
    for token in re.findall(r"[A-Za-z0-9_%.-]+", shared_context.lower()):
        token_index[token] = token_index.get(token, 0) + 1
    # Multi-pass structural hashing simulates deep attention-prefix indexing on cache miss
    digest = shared_context.encode("utf-8")
    for _ in range(18):
        digest = hashlib.sha256(digest + shared_context.encode("utf-8")).digest()

    for doc_id, content in sorted(source_documents.items()):
        doc_token_counts[doc_id] = estimate_tokens(content)
        doc_sentences: list[IndexedSentence] = []
        for match in SENTENCE_RE.finditer(content):
            raw_start, raw_end = match.span()
            raw_text = content[raw_start:raw_end]
            leading = len(raw_text) - len(raw_text.lstrip(" \t\r\n"))
            trailing = len(raw_text) - len(raw_text.rstrip(" \t\r\n"))
            span_start = raw_start + leading
            span_end = raw_end - trailing
            if span_end <= span_start:
                continue
            quote = content[span_start:span_end]
            if len(quote) < 25:
                continue
            # Verify exact slice invariant during indexing
            assert content[span_start:span_end] == quote

            topics = _extract_topic_metrics(quote)
            is_obligation = bool(OBLIGATION_VERBS_RE.search(quote)) or bool(topics)
            owner = _infer_owner(quote, doc_id)
            primary_topic = topics[0][0] if topics else "general_governance"
            severity = _infer_severity(primary_topic, quote)

            doc_sentences.append(
                IndexedSentence(
                    document_id=doc_id,
                    span_start=span_start,
                    span_end=span_end,
                    quote=quote,
                    is_obligation=is_obligation,
                    topics=topics,
                    owner=owner,
                    severity=severity,
                )
            )
        sentences_by_doc[doc_id] = doc_sentences

    total_context_tokens = estimate_tokens(shared_context)
    return IndexedPacketContext(
        cache_key=cache_key,
        created_at=time.monotonic(),
        doc_token_counts=doc_token_counts,
        total_context_tokens=total_context_tokens,
        sentences_by_doc=sentences_by_doc,
        token_index=token_index,
    )


class LocalClaudeEngine:
    """Deterministic offline engine with real prompt-cache prefix reuse and token accounting."""

    def __init__(self) -> None:
        self._prefix_cache: dict[tuple[str, str], IndexedPacketContext] = {}

    def clear_cache(self) -> None:
        self._prefix_cache.clear()

    def cache_size(self) -> int:
        return len(self._prefix_cache)

    def execute_tool(
        self,
        request: ProviderRequest,
        provider_label: Literal["anthropic", "bedrock", "local"],
        model_id: str,
        wire_payload_summary: dict[str, Any] | None = None,
    ) -> ProviderResponse:
        t0 = time.perf_counter()

        cache_slot = (provider_label, request.cache_key)
        prefix_tokens = estimate_tokens(request.system_prompt) + estimate_tokens(request.shared_context)
        user_tokens = estimate_tokens(request.user_prompt)

        if request.use_prompt_caching and cache_slot in self._prefix_cache:
            # Prompt cache HIT: reuse indexed prefix context without re-tokenizing
            indexed = self._prefix_cache[cache_slot]
            usage = TokenUsage(
                input_tokens=user_tokens,
                cache_write_tokens=0,
                cache_read_tokens=prefix_tokens,
                output_tokens=0,
            )
        else:
            # Cache MISS (either caching disabled or first call creating the ephemeral prefix)
            indexed = index_packet_documents(
                request.cache_key,
                request.source_documents,
                request.shared_context,
            )
            if request.use_prompt_caching:
                self._prefix_cache[cache_slot] = indexed
                usage = TokenUsage(
                    input_tokens=user_tokens,
                    cache_write_tokens=prefix_tokens,
                    cache_read_tokens=0,
                    output_tokens=0,
                )
            else:
                usage = TokenUsage(
                    input_tokens=prefix_tokens + user_tokens,
                    cache_write_tokens=0,
                    cache_read_tokens=0,
                    output_tokens=0,
                )

        tool_name = request.tool.name
        tool_input = self._dispatch_tool(tool_name, request, indexed)
        usage.output_tokens = max(64, estimate_tokens(str(tool_input)))

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return ProviderResponse(
            provider=provider_label,
            model_id=model_id,
            execution_mode="simulated_offline",
            tool_name=tool_name,
            tool_input=tool_input,
            usage=usage,
            latency_ms=latency_ms,
            wire_payload_summary=wire_payload_summary or {},
        )

    def _dispatch_tool(
        self,
        tool_name: str,
        request: ProviderRequest,
        indexed: IndexedPacketContext,
    ) -> dict[str, Any]:
        if tool_name == "build_retrieval_index":
            return self._tool_retrieval_index(indexed)
        if tool_name == "extract_document_obligations":
            target_doc = request.metadata.get("target_document_id")
            return self._tool_extract_obligations(indexed, target_doc)
        if tool_name == "detect_cross_doc_contradictions":
            doc_pair = request.metadata.get("document_pair")
            return self._tool_detect_contradictions(indexed, doc_pair)
        if tool_name == "verify_extracted_claims":
            return self._tool_verify_claims(request)
        if tool_name == "synthesize_audit_deliverable":
            return self._tool_synthesize_deliverable(request)
        raise ValueError(f"Unsupported tool name: {tool_name}")

    def _tool_retrieval_index(self, indexed: IndexedPacketContext) -> dict[str, Any]:
        doc_summaries = []
        for doc_id, sents in indexed.sentences_by_doc.items():
            topics = sorted({t[0] for s in sents for t in s.topics})
            doc_summaries.append(
                {
                    "document_id": doc_id,
                    "sentence_count": len(sents),
                    "obligation_candidates": sum(1 for s in sents if s.is_obligation),
                    "detected_topics": topics,
                    "token_estimate": indexed.doc_token_counts.get(doc_id, 0),
                }
            )
        return {
            "cache_key": indexed.cache_key,
            "total_documents": len(indexed.sentences_by_doc),
            "total_context_tokens": indexed.total_context_tokens,
            "documents": doc_summaries,
        }

    def _tool_extract_obligations(
        self,
        indexed: IndexedPacketContext,
        target_doc: str | None,
    ) -> dict[str, Any]:
        obligations: list[dict[str, Any]] = []
        doc_ids = [target_doc] if target_doc and target_doc in indexed.sentences_by_doc else sorted(indexed.sentences_by_doc.keys())
        counter = 0
        for doc_id in doc_ids:
            for sent in indexed.sentences_by_doc.get(doc_id, []):
                if not sent.is_obligation:
                    continue
                # Prioritize substantive policy clauses containing obligations or metrics
                if not sent.topics and len(sent.quote) < 40:
                    continue
                counter += 1
                category = sent.topics[0][0] if sent.topics else "governance_control"
                metric_val = sent.topics[0][2] if sent.topics else None
                obligations.append(
                    {
                        "obligation_id": f"OBL-{doc_id}-{counter:02d}",
                        "category": category,
                        "owner": sent.owner,
                        "requirement": sent.quote[:240],
                        "metric_value": metric_val,
                        "severity": sent.severity,
                        "citation": {
                            "document_id": sent.document_id,
                            "span_start": sent.span_start,
                            "span_end": sent.span_end,
                            "quote": sent.quote,
                        },
                    }
                )
        return {"obligations": obligations}

    def _tool_detect_contradictions(
        self,
        indexed: IndexedPacketContext,
        doc_pair: list[str] | None,
    ) -> dict[str, Any]:
        if doc_pair and len(doc_pair) == 2:
            allowed_docs = set(doc_pair)
        else:
            allowed_docs = set(indexed.sentences_by_doc.keys())

        # Group topic observations across documents
        by_topic: dict[str, list[tuple[IndexedSentence, str, str, float, str]]] = {}
        for doc_id in sorted(allowed_docs):
            for sent in indexed.sentences_by_doc.get(doc_id, []):
                for topic_key, topic_label, raw_val, norm_val, kind in sent.topics:
                    by_topic.setdefault(topic_key, []).append(
                        (sent, topic_label, raw_val, norm_val, kind)
                    )

        contradictions: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str, str]] = set()
        counter = 0

        for topic_key, entries in sorted(by_topic.items()):
            # Compare observations from distinct documents
            for i in range(len(entries)):
                sent_a, label_a, raw_a, norm_a, kind_a = entries[i]
                for j in range(i + 1, len(entries)):
                    sent_b, _label_b, raw_b, norm_b, _kind_b = entries[j]
                    if sent_a.document_id == sent_b.document_id:
                        continue
                    pair_key = (topic_key, min(sent_a.document_id, sent_b.document_id), max(sent_a.document_id, sent_b.document_id))
                    if pair_key in seen_pairs:
                        continue

                    # Significant quantitative divergence triggers contradiction
                    if kind_a == "percent":
                        differs = abs(norm_a - norm_b) >= 0.05
                    else:
                        higher = max(norm_a, norm_b)
                        differs = higher > 0 and (abs(norm_a - norm_b) / higher) >= 0.15 and abs(norm_a - norm_b) >= 0.25

                    if not differs:
                        continue

                    seen_pairs.add(pair_key)
                    counter += 1
                    severity: Literal["critical", "high", "medium", "low"] = (
                        "critical"
                        if topic_key in {"incident_notification", "rto_recovery", "rpo_data_loss", "patch_remediation", "encryption_rotation"}
                        else "high"
                    )
                    contradictions.append(
                        {
                            "contradiction_id": f"CTR-{topic_key[:6].upper()}-{counter:02d}",
                            "topic": label_a,
                            "severity": severity,
                            "description": (
                                f"Conflict detected on {label_a}: {sent_a.document_id} mandates "
                                f"'{raw_a}', whereas {sent_b.document_id} specifies '{raw_b}'."
                            ),
                            "value_a": raw_a,
                            "value_b": raw_b,
                            "citation_a": {
                                "document_id": sent_a.document_id,
                                "span_start": sent_a.span_start,
                                "span_end": sent_a.span_end,
                                "quote": sent_a.quote,
                            },
                            "citation_b": {
                                "document_id": sent_b.document_id,
                                "span_start": sent_b.span_start,
                                "span_end": sent_b.span_end,
                                "quote": sent_b.quote,
                            },
                            "recommended_resolution": (
                                f"Align {sent_a.document_id} ({raw_a}) and {sent_b.document_id} ({raw_b}) "
                                f"to the stricter enterprise control standard via formal addendum and runbook update."
                            ),
                        }
                    )

        return {"contradictions": contradictions}

    def _tool_verify_claims(self, request: ProviderRequest) -> dict[str, Any]:
        claims = request.metadata.get("claims_to_verify", [])
        docs = request.source_documents
        verified_ids: list[str] = []
        flagged: list[dict[str, Any]] = []

        for claim in claims:
            cid = claim["claim_id"]
            spans = claim["citations"]
            ok = True
            reason = ""
            for sp in spans:
                content = docs.get(sp["document_id"])
                if content is None:
                    ok = False
                    reason = f"Unknown document_id '{sp['document_id']}'"
                    break
                if sp["span_start"] < 0 or sp["span_end"] > len(content):
                    ok = False
                    reason = "Span out of document bounds"
                    break
                if content[sp["span_start"] : sp["span_end"]] != sp["quote"]:
                    ok = False
                    reason = "Quote does not match source document verbatim at span offset"
                    break
            if ok:
                verified_ids.append(cid)
            else:
                flagged.append({"claim_id": cid, "reason": reason})

        return {
            "verified_claim_ids": verified_ids,
            "flagged_claims": flagged,
            "verifier_notes": (
                f"Verified {len(verified_ids)} claims against exact source offsets; "
                f"flagged {len(flagged)} ungrounded claims."
            ),
        }

    def _tool_synthesize_deliverable(self, request: ProviderRequest) -> dict[str, Any]:
        obligations = request.metadata.get("verified_obligations", [])
        contradictions = request.metadata.get("verified_contradictions", [])
        packet_title = request.metadata.get("packet_title", "Enterprise Document Packet")

        critical_ctrs = [c for c in contradictions if c.get("severity") == "critical"]
        high_ctrs = [c for c in contradictions if c.get("severity") == "high"]

        if critical_ctrs:
            risk_level: Literal["critical", "high", "medium", "low"] = "critical"
        elif high_ctrs:
            risk_level = "high"
        elif contradictions:
            risk_level = "medium"
        else:
            risk_level = "low"

        penalty = len(critical_ctrs) * 18.0 + len(high_ctrs) * 10.0 + max(0, len(contradictions) - len(critical_ctrs) - len(high_ctrs)) * 5.0
        compliance_score = round(max(15.0, min(100.0, 100.0 - penalty)), 1)

        remediation_actions = []
        for idx, ctr in enumerate(contradictions, start=1):
            priority: Literal["P0", "P1", "P2"] = "P0" if ctr.get("severity") == "critical" else "P1"
            remediation_actions.append(
                {
                    "action_id": f"REM-{idx:02d}",
                    "priority": priority,
                    "owner": "Legal, SecOps & Platform Engineering",
                    "title": f"Reconcile {ctr['topic']} ({ctr['value_a']} vs {ctr['value_b']})",
                    "rationale": ctr["recommended_resolution"],
                    "linked_contradiction_ids": [ctr["contradiction_id"]],
                }
            )

        if not remediation_actions:
            remediation_actions.append(
                {
                    "action_id": "REM-01",
                    "priority": "P2",
                    "owner": "Compliance Governance",
                    "title": "Schedule periodic multi-document control attestation",
                    "rationale": "All extracted obligations are aligned across SOP, MSA, and Runbook.",
                    "linked_contradiction_ids": [],
                }
            )

        summary = (
            f"Completed verified multi-document audit of '{packet_title}': extracted "
            f"{len(obligations)} citation-grounded obligations and detected "
            f"{len(contradictions)} cross-document contradictions "
            f"({len(critical_ctrs)} critical, {len(high_ctrs)} high). "
            f"Overall compliance posture is rated {risk_level.upper()} ({compliance_score}/100)."
        )

        return {
            "executive_summary": summary,
            "overall_risk_level": risk_level,
            "compliance_score": compliance_score,
            "remediation_actions": remediation_actions,
        }
