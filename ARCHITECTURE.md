# Architecture — Claude Enterprise Knowledge & Workflow Platform

![Architecture Diagram](docs/architecture.svg)

> [Open editable Excalidraw file](docs/architecture.excalidraw) · [Live Interactive Demo](https://ritwikareddykancharla.github.io/claude-knowledge-workflow/)

This document describes the system topology, provider abstraction layer, 4-stage autonomous knowledge pipeline, verbatim span verification gate, and reload-safe Server-Sent Events (SSE) streaming architecture.

## 1. End-to-End System Architecture

```mermaid
flowchart TB
    subgraph Client["React + TypeScript Workspace (Vite / Nginx)"]
        UI_Auth["JWT Auth Gate"]
        UI_Switcher["Live Provider Switcher (Anthropic / Bedrock) + Cache Toggle"]
        UI_Packets["Packet Selector & Multi-Doc Uploader"]
        UI_SSE["Typed SSE Pipeline Tracker"]
        UI_Split["Split-Pane Audit Trail & Span-Highlighted Source Viewer"]
    end

    subgraph API["FastAPI Async API Layer (/api/v1)"]
        AuthMW["PyJWT Bearer Middleware"]
        PacketAPI["/packets (Upload & Preloaded Samples)"]
        WorkflowAPI["/workflows + /workflows/{id}/stream (SSE)"]
        ProviderAPI["/providers & /providers/active"]
    end

    subgraph Orchestrator["4-Stage Autonomous Pipeline Orchestrator"]
        S1["Stage 1: Retrieval (Chunking, Offsets, SHA-256 Cache Key)"]
        S2["Stage 2: Synthesis (Obligations & Cross-Doc Contradictions)"]
        S3["Stage 3: Verification Gate (Model + Exact Verbatim Span Check)"]
        S4["Stage 4: Output (Audit Deliverable & Remediation Persistence)"]
        Broker["Non-Blocking Asyncio SSE Event Broker"]
    end

    subgraph Providers["Provider Abstraction Layer (Single Config Toggle)"]
        Registry["ProviderRegistry (LLM_PROVIDER=anthropic|bedrock|local)"]
        Resilience["ResilienceExecutor (Exponential Backoff + 429/529 Circuit Breaker)"]
        Ant["AnthropicProvider (Messages API + cache_control ephemeral)"]
        Bed["BedrockProvider (boto3 converse + cachePoint default)"]
        Local["LocalClaudeEngine (Deterministic Offline Engine + Prefix Cache)"]
    end

    subgraph Storage["Persistence Layer (SQLAlchemy 2.0)"]
        PG["PostgreSQL 16 (Primary) / SQLite (Dev & Test Fallback)"]
    end

    UI_Auth --> AuthMW
    UI_Packets --> PacketAPI
    UI_Switcher --> ProviderAPI
    UI_SSE <--> WorkflowAPI
    UI_Split --> WorkflowAPI

    WorkflowAPI --> Broker
    WorkflowAPI --> S1
    S1 --> S2 --> S3 --> S4
    S1 -.-> Broker
    S2 -.-> Broker
    S3 -.-> Broker
    S4 -.-> Broker

    S1 --> Registry
    S2 --> Registry
    S3 --> Registry
    S4 --> Registry

    Registry --> Resilience
    Resilience --> Ant
    Resilience --> Bed
    Ant -. "Offline fallback when API key unset" .-> Local
    Bed -. "Offline fallback when AWS creds unset" .-> Local

    PacketAPI --> PG
    S1 --> PG
    S3 --> PG
    S4 --> PG
```

## 2. Provider Abstraction Layer & Resilience (429/529 Circuit Breaker)

Both native **Anthropic Messages API** and **AWS Bedrock Runtime (`converse`)** consume the exact same canonical `ProviderRequest` and `ToolDefinition` objects. A single toggle (`LLM_PROVIDER=anthropic|bedrock|local`, or live via `PUT /api/v1/providers/active` / per-workflow override) switches execution target without changing any pipeline prompt or Pydantic schema.

```mermaid
flowchart LR
    Req["Canonical ProviderRequest + ToolDefinition"] --> Reg["ProviderRegistry"]
    Reg -->|"anthropic"| AntCompile["Anthropic Wire Compiler: system/context cache_control=ephemeral + tools/tool_choice"]
    Reg -->|"bedrock"| BedCompile["Bedrock Converse Compiler: system/context cachePoint=default + toolConfig/toolChoice"]

    AntCompile --> Exec["ResilienceExecutor"]
    BedCompile --> Exec

    Exec --> CB{"CircuitBreaker State"}
    CB -->|"CLOSED"| Call["Invoke Provider API (AsyncAnthropic / asyncio.to_thread boto3.converse)"]
    CB -->|"OPEN (Retry Window Active)"| FastFail["Raise CircuitBreakerOpenError immediately"]
    CB -->|"HALF_OPEN (Recovery Probe)"| Call

    Call -->|"200 OK"| Reset["Reset failure counter -> CLOSED + Return TokenUsage (input, cache_write, cache_read, output)"]
    Call -->|"429 RateLimit / 529 Overloaded / ThrottlingException"| Retry["Record failure -> Exponential Backoff + Jitter"]
    Retry -->|"Consecutive failures >= threshold"| Trip["Trip Breaker -> OPEN"]
    Retry -->|"Attempts remaining"| Exec
```

### Wire-Format Parity Matrix

| Capability | Anthropic Messages API (`anthropic_adapter.py`) | AWS Bedrock Runtime (`bedrock_adapter.py`) |
| --- | --- | --- |
| SDK & Transport | `anthropic.AsyncAnthropic` (`messages.create`) | Reused `boto3.client("bedrock-runtime")` (`converse` via `asyncio.to_thread`) |
| Structured Tools | `tools[].input_schema` + `tool_choice: {"type": "tool", "name": ...}` | `toolConfig.tools[].toolSpec.inputSchema.json` + `toolChoice: {"tool": {"name": ...}}` |
| Prompt Caching | `cache_control: {"type": "ephemeral"}` on system + shared packet block | `{"cachePoint": {"type": "default"}}` after system + shared packet block |
| Cache Token Accounting | `cache_creation_input_tokens`, `cache_read_input_tokens` | `cacheWriteInputTokens`, `cacheReadInputTokens` |
| Throttling Handling | `RateLimitError` (429), `APIStatusError` (529/503) | `ThrottlingException`, `ServiceUnavailableException`, `ModelTimeoutException`, `ClientError` (429/529) |

## 3. Reload-Safe SSE Streaming & Verbatim Verification Sequence

```mermaid
sequenceDiagram
    autonumber
    participant UI as React Frontend
    participant API as FastAPI Backend
    participant DB as PostgreSQL / SQLite
    participant Pipe as Async Pipeline Orchestrator
    participant Gate as Stage 3 Verbatim Span Gate

    UI->>API: POST /api/v1/workflows (packet_id, provider, prompt_caching)
    API->>DB: Insert WorkflowRun (status=queued)
    API->>Pipe: asyncio.create_task(execute_persisted_workflow)
    API-->>UI: 201 Created (workflow_id)

    UI->>API: GET /api/v1/workflows/{id}/stream (Bearer JWT)
    API->>DB: Replay persisted WorkflowEvents (reload-safe)

    Pipe->>DB: Persist & publish stage_started (retrieval)
    Pipe-->>UI: SSE event: stage_started [retrieval]
    Pipe->>DB: Persist & publish stage_progress (chunking + cache_key)
    Pipe-->>UI: SSE event: stage_progress [retrieval]

    Pipe->>DB: Persist & publish stage_started (synthesis)
    Pipe-->>UI: SSE event: stage_started [synthesis]
    loop Per Document & Document Pair (Cache Read Hits)
        Pipe->>DB: Persist & publish stage_progress (obligations / conflicts)
        Pipe-->>UI: SSE event: stage_progress [synthesis]
    end

    Pipe->>Gate: Verify every document_id + content[span_start:span_end] == quote
    Gate-->>Pipe: Verified claims + RejectedClaim audit log (ungrounded dropped)
    Pipe->>DB: Persist & publish verification_result
    Pipe-->>UI: SSE event: verification_result [verification]

    Pipe->>DB: Persist AuditDeliverableRecord (verified claims only) + usage + cost
    Pipe-->>UI: SSE event: workflow_completed [output]

    Note over UI,DB: Browser page reload restores complete state
    UI->>API: GET /api/v1/workflows/{id}
    API->>DB: Load WorkflowRun + WorkflowEvents + AuditDeliverable
    API-->>UI: 200 OK (Full persisted audit trail & telemetry)
```

## 4. Stage 3 Citation Verification Gate Design

Hallucinated or subtly paraphrased policy citations create unacceptable legal and regulatory risk in enterprise compliance workflows. Stage 3 enforces a strict two-layer verification gate before any finding is persisted to `audit_deliverables`:

1. **Model Verification Pass (`verify_extracted_claims`)**: Reviews candidate obligations and cross-document contradictions against the cached document context to flag semantic mismatches.
2. **Hard Deterministic Span Gate (`run_deterministic_verification`)**: For every single `CitationSpan` across all obligations (`citation`) and contradictions (`citation_a`, `citation_b`):
   - Verifies `document_id` exists in the packet's source map.
   - Verifies `0 <= span_start < span_end <= len(source_content)` and `span_end - span_start == len(quote)`.
   - Verifies exact byte/character equality: `source_content[span_start:span_end] == quote`.
   - Any claim failing any check is **dropped from verified output** and logged in `verification_report.rejected_claims` with the exact failure reason.
