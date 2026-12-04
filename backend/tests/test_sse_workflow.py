"""End-to-end REST + typed SSE streaming contract & reload-safe state persistence tests."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient


def _parse_sse_stream(raw_text: str) -> list[tuple[str, dict[str, object]]]:
    events: list[tuple[str, dict[str, object]]] = []
    current_event: str | None = None
    for line in raw_text.splitlines():
        if line.startswith("event: "):
            current_event = line.split("event: ", 1)[1].strip()
        elif line.startswith("data: "):
            payload = json.loads(line.split("data: ", 1)[1])
            events.append((current_event or payload["event_type"], payload))
            current_event = None
    return events


def test_full_workflow_sse_stream_and_reload_safe_persistence(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    # 1. Fetch preloaded sample packets
    packets_resp = client.get("/api/v1/packets", headers=auth_headers)
    assert packets_resp.status_code == 200
    packets = packets_resp.json()
    assert len(packets) >= 5
    packet_id = packets[0]["id"]

    # Fetch full packet text for span verification
    packet_detail = client.get(f"/api/v1/packets/{packet_id}", headers=auth_headers).json()
    doc_map = {d["doc_id"]: d["content"] for d in packet_detail["documents"]}

    # 2. Switch provider via live toggle endpoint to AWS Bedrock and verify
    toggle_resp = client.put(
        "/api/v1/providers/active",
        headers=auth_headers,
        json={"provider": "bedrock", "prompt_caching_enabled": True},
    )
    assert toggle_resp.status_code == 200
    assert toggle_resp.json()["active_provider"] == "bedrock"

    # 3. Launch workflow run
    create_resp = client.post(
        "/api/v1/workflows",
        headers=auth_headers,
        json={"packet_id": packet_id, "provider": "bedrock", "prompt_caching_enabled": True},
    )
    assert create_resp.status_code == 201
    wf_id = create_resp.json()["id"]

    # 4. Consume typed SSE stream until completion
    with client.stream(
        "GET",
        f"/api/v1/workflows/{wf_id}/stream",
        headers=auth_headers,
    ) as stream_resp:
        assert stream_resp.status_code == 200
        assert "text/event-stream" in stream_resp.headers["content-type"]
        raw_sse = "".join(stream_resp.iter_text())

    events = _parse_sse_stream(raw_sse)
    event_types = [etype for etype, _ in events]
    stages_seen = {payload["stage"] for _, payload in events}

    assert "stage_started" in event_types
    assert "stage_progress" in event_types
    assert "verification_result" in event_types
    assert event_types[-1] == "workflow_completed"
    assert stages_seen == {"retrieval", "synthesis", "verification", "output"}

    # Sequence numbers strictly monotonic
    seqs = [int(payload["sequence_num"]) for _, payload in events]
    assert seqs == sorted(seqs)
    assert len(set(seqs)) == len(seqs)

    # 5. Reload-safe state endpoint returns persisted deliverable & telemetry
    state_resp = client.get(f"/api/v1/workflows/{wf_id}", headers=auth_headers)
    assert state_resp.status_code == 200
    state = state_resp.json()
    assert state["status"] == "completed"
    assert state["provider"] == "bedrock"
    assert state["usage"]["cache_read_tokens"] > 0
    assert state["usage"]["estimated_cost_usd"] > 0
    assert len(state["events"]) == len(events)

    deliverable = state["deliverable"]
    assert deliverable is not None
    assert deliverable["verified_citation_rate"] == 1.0
    assert len(deliverable["obligations"]) >= 5
    assert len(deliverable["contradictions"]) >= 2

    # Every single persisted citation matches exact source span verbatim
    for obl in deliverable["obligations"]:
        cit = obl["citation"]
        assert doc_map[cit["document_id"]][cit["span_start"] : cit["span_end"]] == cit["quote"]
    for ctr in deliverable["contradictions"]:
        for key in ("citation_a", "citation_b"):
            cit = ctr[key]
            assert doc_map[cit["document_id"]][cit["span_start"] : cit["span_end"]] == cit["quote"]


def test_custom_packet_upload_and_missing_workflow_sse_error(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    upload_resp = client.post(
        "/api/v1/packets",
        headers=auth_headers,
        json={
            "title": "Custom Treasury SLA Packet",
            "domain": "treasury_ops",
            "description": "Uploaded test packet with seeded breach window contradiction.",
            "documents": [
                {
                    "doc_id": "SOP-CUSTOM",
                    "title": "Treasury Security SOP",
                    "doc_type": "sop",
                    "version": "1.0",
                    "content": (
                        "Treasury Security SOP.\n"
                        "SecOps must notify the CISO within 2 hours of any confirmed security incident.\n"
                        "Audit logs must be retained for 7 years.\n"
                    ),
                },
                {
                    "doc_id": "MSA-CUSTOM",
                    "title": "Vendor MSA",
                    "doc_type": "msa",
                    "version": "1.0",
                    "content": (
                        "Vendor Master Services Agreement.\n"
                        "Vendor will notify Customer of a data breach within 72 hours after triage.\n"
                        "Vendor will retain audit logs for 90 days.\n"
                    ),
                },
            ],
        },
    )
    assert upload_resp.status_code == 201
    custom_id = upload_resp.json()["id"]

    # Run workflow on uploaded packet
    wf = client.post(
        "/api/v1/workflows",
        headers=auth_headers,
        json={"packet_id": custom_id, "provider": "anthropic", "prompt_caching_enabled": True},
    ).json()

    with client.stream(
        "GET",
        f"/api/v1/workflows/{wf['id']}/stream",
        headers=auth_headers,
    ) as stream_resp:
        events = _parse_sse_stream("".join(stream_resp.iter_text()))
    assert events[-1][0] == "workflow_completed"

    final_state = client.get(f"/api/v1/workflows/{wf['id']}", headers=auth_headers).json()
    assert len(final_state["deliverable"]["contradictions"]) == 2

    # Missing workflow ID emits typed SSE error event
    with client.stream(
        "GET",
        "/api/v1/workflows/does-not-exist/stream",
        headers=auth_headers,
    ) as err_stream:
        err_events = _parse_sse_stream("".join(err_stream.iter_text()))
    assert len(err_events) == 1
    assert err_events[0][0] == "error"
    assert err_events[0][1]["event_type"] == "error"
