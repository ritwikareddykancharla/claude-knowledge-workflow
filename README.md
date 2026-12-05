# Claude Enterprise Knowledge & Workflow Platform

**[🚀 Live Interactive Demo](https://ritwikareddykancharla.github.io/claude-knowledge-workflow/)** · **[📐 Open Editable Excalidraw File](docs/architecture.excalidraw)** · **[🏗️ Detailed Architecture](ARCHITECTURE.md)**

Production-shaped full-stack enterprise knowledge workflow application built with **FastAPI**, **Pydantic v2**, **SQLAlchemy 2.0 (PostgreSQL + SQLite fallback)**, **PyJWT**, **Anthropic Messages API**, **AWS Bedrock Runtime (`boto3` Converse)**, and **React + TypeScript (Vite)**.

Designed for multi-document compliance and legal-operations packets (Internal SOPs, Vendor MSAs/DPAs, Operational Runbooks), the platform executes an autonomous 4-stage pipeline (`retrieval -> synthesis -> verification -> output`) with shared-context **prompt caching**, **429/529 circuit breaking**, **strict verbatim character-span citation verification**, and **reload-safe typed Server-Sent Events (SSE) streaming**.

## System Architecture

![Architecture Diagram](docs/architecture.svg)

> [Open editable Excalidraw file](docs/architecture.excalidraw) · Try the **[Live Interactive Demo](https://ritwikareddykancharla.github.io/claude-knowledge-workflow/)** (auto-authenticated multi-doc SOP + Vendor MSA + Runbook packets, live 4-stage SSE pipeline stream, Anthropic/Bedrock & Prompt Caching toggles, and clickable verbatim span-highlighted citations).

See [ARCHITECTURE.md](./ARCHITECTURE.md) for Mermaid system, provider-adapter, and SSE sequence diagrams.

---

## Measured Benchmark Results (25 Multi-Document Enterprise Packets)

Evaluated via `uv run python -m app.eval.run_benchmark` across all 25 enterprise packets (`backend/app/eval/packets/packet_01.json` through `packet_25.json`), executing **10 Pydantic-validated structured tool calls per packet (250 structured tool calls total per mode)** using Claude Sonnet 4 token pricing (`$3.00/1M input`, `$3.75/1M cache write`, `$0.30/1M cache read`, `$15.00/1M output`).

### Native Anthropic Messages API Adapter

| Metric | Without Prompt Caching | With Prompt Caching | Delta |
| --- | ---: | ---: | ---: |
| Packets Evaluated (3 docs/packet) | 25 | 25 | -- |
| Structured Tool Calls Validated | 250 / 250 | 250 / 250 | 100.00% |
| Schema Validation Pass Rate | 100.00% | 100.00% | 0.00% |
| Verbatim Citation-Verified Accuracy (455 claims) | 100.00% | 100.00% | 0.00% |
| Seeded Cross-Doc Contradiction Recall (79 conflicts) | 100.00% | 100.00% | 0.00% |
| End-to-End p50 Workflow Latency | 32.287 ms | 4.035 ms | -87.50% |
| End-to-End p95 Workflow Latency | 60.558 ms | 10.486 ms | **-82.68%** |
| Prompt Cache Hit Ratio | 0.00% | **87.11%** | +87.11% |
| Avg Token Cost per Packet (USD) | $0.09184 | **$0.06575** | **-28.41%** |
| Total 25-Packet Cost (USD) | $2.29610 | $1.64378 | -$0.65232 |

### AWS Bedrock Runtime (`converse`) Adapter

| Metric | Without Prompt Caching | With Prompt Caching | Delta |
| --- | ---: | ---: | ---: |
| Structured Tool Calls Validated | 250 / 250 | 250 / 250 | 100.00% |
| Citation-Verified Accuracy & Contradiction Recall | 100.00% | 100.00% | 0.00% |
| End-to-End p95 Workflow Latency | 38.877 ms | 9.327 ms | **-76.01%** |
| Prompt Cache Hit Ratio | 0.00% | **87.11%** | +87.11% |
| Avg Token Cost per Packet (USD) | $0.09184 | **$0.06575** | **-28.41%** |

---

## Key Capabilities

1. **Dual-Provider Abstraction (`backend/app/providers/`)**
   - Single config toggle (`LLM_PROVIDER=anthropic|bedrock|local`) plus live UI/API switching (`PUT /api/v1/providers/active`).
   - Compiles identical Pydantic-derived JSON Schema `ToolDefinition`s into Anthropic `tools`/`tool_choice` + `cache_control: {"type": "ephemeral"}` blocks AND AWS Bedrock `converse()` `toolConfig`/`toolChoice` + `cachePoint: {"type": "default"}` blocks.
   - Exponential retry backoff with jitter and three-state `CircuitBreaker` (`CLOSED -> OPEN -> HALF_OPEN`) on HTTP 429/529 throttling.
   - Works 100% offline out-of-the-box via `LocalClaudeEngine` with real prefix-cache indexing when API credentials are not configured; automatically activates live Anthropic or Bedrock APIs when credentials are provided.

2. **Autonomous 4-Stage Enterprise Workflow (`backend/app/pipeline/`)**
   - **Stage 1 (`retrieval`)**: Deterministic chunking with exact character offsets and SHA-256 shared-context prompt-cache key construction.
   - **Stage 2 (`synthesis`)**: Structured obligation extraction and pairwise cross-document contradiction detection. Every finding cites `document_id`, `span_start`, `span_end`, and verbatim `quote`.
   - **Stage 3 (`verification`)**: Model verification pass + hard deterministic verbatim span gate (`source_doc[span_start:span_end] == quote`) that rejects ungrounded claims before database persistence.
   - **Stage 4 (`output`)**: Persists structured `AuditDeliverable`, executive summary, risk level, compliance score, remediation actions, events, and token/cost telemetry to PostgreSQL/SQLite.

3. **Full-Stack Enterprise UI (`frontend/`)**
   - JWT authentication gate (pre-seeded demo analyst: `analyst@enterprise.demo` / `EnterpriseClaude2026!`) plus account registration.
   - Preloaded enterprise multi-document packet selector + multi-document uploader modal (with `.txt`/`.md` file import).
   - Live Provider Switcher (`Anthropic API` vs `AWS Bedrock`) and Prompt Caching toggle.
   - Real-time **Typed SSE Pipeline Tracker** (`stage_started`, `stage_progress`, `verification_result`, `workflow_completed`, `error`).
   - Split-pane **Obligations, Contradictions & Line-Cited Audit Trail Viewer**: clicking any citation switches to the exact source document and highlights `[span_start..span_end]`.

---

## Quick Start (Local Development)

### 1. Backend (Python + `uv`)

```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

By default, the backend runs offline with automatic SQLite persistence (`./data/knowledge_workflow.db`) and seeds 10 sample enterprise packets plus the demo analyst user.

To activate live cloud providers:

```bash
# Option A: Native Anthropic Messages API
export LLM_PROVIDER=anthropic
export ANTHROPIC_API_KEY="sk-ant-..."

# Option B: AWS Bedrock Runtime Converse API
export LLM_PROVIDER=bedrock
export ALLOW_LIVE_BEDROCK=true
export AWS_REGION=us-east-1
export AWS_PROFILE=default   # or AWS_ACCESS_KEY_ID + AWS_SECRET_ACCESS_KEY
```

### 2. Frontend (Vite + React + TypeScript)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` and click **Sign In** (demo analyst credentials are prefilled).

### 3. Docker Compose (PostgreSQL 16 + FastAPI + Nginx/React)

```bash
docker compose up --build
```

- Web UI: `http://localhost:3000`
- API & OpenAPI Docs: `http://localhost:8000/docs`

---

## Verification, Testing & Benchmarks

```bash
# Backend lint + full test suite (37 tests including 25 deterministic packet regressions)
cd backend
uv run ruff check app tests
uv run pytest -v

# Run 25-packet benchmark (250 structured tool calls with vs. without prompt caching)
uv run python -m app.eval.run_benchmark --provider anthropic
uv run python -m app.eval.run_benchmark --provider bedrock

# Frontend typecheck & production build
cd ../frontend
npm run build

# Playwright E2E test spec (with backend & frontend running)
npx playwright test
```

---

## Core API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/api/v1/auth/register` | Register a new analyst account and issue JWT |
| `POST` | `/api/v1/auth/login` | Authenticate credentials and return Bearer JWT |
| `GET` | `/api/v1/auth/me` | Return authenticated user profile |
| `GET` | `/api/v1/packets` | List preloaded and user-uploaded document packets |
| `GET` | `/api/v1/packets/{packet_id}` | Fetch full multi-document packet content |
| `POST` | `/api/v1/packets` | Upload a new multi-document enterprise packet |
| `GET` | `/api/v1/providers` | Inspect active provider, models, and circuit breaker states |
| `PUT` | `/api/v1/providers/active` | Switch live provider (`anthropic` / `bedrock`) and caching toggle |
| `POST` | `/api/v1/workflows` | Launch async 4-stage knowledge workflow run |
| `GET` | `/api/v1/workflows/{id}/stream` | Typed Server-Sent Events (SSE) stream with DB event replay |
| `GET` | `/api/v1/workflows/{id}` | Reload-safe persisted workflow state, telemetry, and audit deliverable |
