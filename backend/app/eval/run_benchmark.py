"""25-packet enterprise knowledge workflow benchmark and regression suite.

Measures:
  - End-to-end p50 and p95 workflow latency (with vs. without prompt caching)
  - Schema validation pass rate across 250 structured tool calls (25 packets x 10 calls)
  - Citation-verified accuracy (%) and seeded contradiction recall (%)
  - Average token cost per packet ($) with vs. without prompt caching
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from pathlib import Path
from typing import Any, Literal

from app.eval.generator import EvalPacketSpec, load_all_eval_packets
from app.pipeline.chunking import SourceDocumentInput
from app.pipeline.orchestrator import run_pipeline_core
from app.providers.anthropic_adapter import AnthropicProvider
from app.providers.bedrock_adapter import BedrockProvider
from app.providers.local_engine import LocalClaudeEngine


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[rank], 3)


def _seeded_recall(packet: EvalPacketSpec, detected_contradictions: list[Any]) -> tuple[int, int]:
    total = len(packet.seeded_contradictions)
    matched = 0
    for seeded in packet.seeded_contradictions:
        expected_docs = {seeded.doc_a, seeded.doc_b}
        for ctr in detected_contradictions:
            found_docs = {ctr.citation_a.document_id, ctr.citation_b.document_id}
            vals = {ctr.value_a.lower(), ctr.value_b.lower()}
            if found_docs == expected_docs and (
                seeded.value_a.lower() in vals and seeded.value_b.lower() in vals
            ):
                matched += 1
                break
    return matched, total


async def run_suite_mode(
    packets: list[EvalPacketSpec],
    provider_name: Literal["anthropic", "bedrock"],
    prompt_caching_enabled: bool,
) -> dict[str, Any]:
    local_engine = LocalClaudeEngine()
    provider = (
        AnthropicProvider(api_key="", local_engine=local_engine)
        if provider_name == "anthropic"
        else BedrockProvider(allow_live=False, local_engine=local_engine)
    )

    latencies_ms: list[float] = []
    costs_usd: list[float] = []
    total_tool_calls = 0
    valid_tool_calls = 0
    total_claims_checked = 0
    total_claims_verified = 0
    seeded_matched_total = 0
    seeded_expected_total = 0
    total_input_tokens = 0
    total_cache_write_tokens = 0
    total_cache_read_tokens = 0
    total_output_tokens = 0

    for packet in packets:
        docs = [
            SourceDocumentInput(
                doc_id=d.doc_id,
                title=d.title,
                doc_type=d.doc_type,
                version=d.version,
                content=d.content,
            )
            for d in packet.documents
        ]
        result = await run_pipeline_core(
            workflow_id=f"bench-{provider_name}-{'cached' if prompt_caching_enabled else 'uncached'}-{packet.packet_id}",
            packet_title=packet.title,
            documents=docs,
            provider=provider,
            prompt_caching_enabled=prompt_caching_enabled,
            stage_yield_delay_sec=0.0,
        )
        latencies_ms.append(result.total_latency_ms)
        costs_usd.append(result.usage.compute_cost_usd())
        total_tool_calls += result.tool_calls_total
        valid_tool_calls += result.tool_calls_schema_valid
        total_claims_checked += result.deliverable.verification_report.total_claims_checked
        total_claims_verified += result.deliverable.verification_report.verified_claims

        matched, expected = _seeded_recall(packet, result.deliverable.contradictions)
        seeded_matched_total += matched
        seeded_expected_total += expected

        total_input_tokens += result.usage.input_tokens
        total_cache_write_tokens += result.usage.cache_write_tokens
        total_cache_read_tokens += result.usage.cache_read_tokens
        total_output_tokens += result.usage.output_tokens

    total_in_equiv = total_input_tokens + total_cache_write_tokens + total_cache_read_tokens
    cache_hit_ratio = (total_cache_read_tokens / total_in_equiv) if total_in_equiv > 0 else 0.0

    return {
        "provider": provider_name,
        "prompt_caching_enabled": prompt_caching_enabled,
        "packets_evaluated": len(packets),
        "tool_calls_total": total_tool_calls,
        "tool_calls_schema_valid": valid_tool_calls,
        "schema_validation_pass_rate_pct": round((valid_tool_calls / max(1, total_tool_calls)) * 100.0, 2),
        "claims_checked": total_claims_checked,
        "claims_verified": total_claims_verified,
        "citation_verified_accuracy_pct": round((total_claims_verified / max(1, total_claims_checked)) * 100.0, 2),
        "seeded_contradictions_detected": seeded_matched_total,
        "seeded_contradictions_total": seeded_expected_total,
        "contradiction_recall_pct": round((seeded_matched_total / max(1, seeded_expected_total)) * 100.0, 2),
        "p50_latency_ms": percentile(latencies_ms, 50.0),
        "p95_latency_ms": percentile(latencies_ms, 95.0),
        "avg_latency_ms": round(sum(latencies_ms) / max(1, len(latencies_ms)), 3),
        "avg_token_cost_usd": round(sum(costs_usd) / max(1, len(costs_usd)), 6),
        "total_token_cost_usd": round(sum(costs_usd), 6),
        "total_input_tokens": total_input_tokens,
        "total_cache_write_tokens": total_cache_write_tokens,
        "total_cache_read_tokens": total_cache_read_tokens,
        "total_output_tokens": total_output_tokens,
        "cache_hit_ratio_pct": round(cache_hit_ratio * 100.0, 2),
    }


async def run_full_benchmark(
    provider: Literal["anthropic", "bedrock"] = "anthropic",
) -> dict[str, Any]:
    packets = load_all_eval_packets()
    uncached = await run_suite_mode(packets, provider_name=provider, prompt_caching_enabled=False)
    cached = await run_suite_mode(packets, provider_name=provider, prompt_caching_enabled=True)

    p95_reduction_pct = (
        round(((uncached["p95_latency_ms"] - cached["p95_latency_ms"]) / uncached["p95_latency_ms"]) * 100.0, 2)
        if uncached["p95_latency_ms"] > 0
        else 0.0
    )
    cost_reduction_pct = (
        round(((uncached["avg_token_cost_usd"] - cached["avg_token_cost_usd"]) / uncached["avg_token_cost_usd"]) * 100.0, 2)
        if uncached["avg_token_cost_usd"] > 0
        else 0.0
    )

    return {
        "provider": provider,
        "packet_count": len(packets),
        "without_prompt_caching": uncached,
        "with_prompt_caching": cached,
        "delta": {
            "p95_latency_reduction_pct": p95_reduction_pct,
            "avg_cost_reduction_pct": cost_reduction_pct,
        },
    }


def format_report(summary: dict[str, Any]) -> str:
    u = summary["without_prompt_caching"]
    c = summary["with_prompt_caching"]
    d = summary["delta"]
    u_tools = f"{u['tool_calls_schema_valid']}/{u['tool_calls_total']}"
    c_tools = f"{c['tool_calls_schema_valid']}/{c['tool_calls_total']}"
    lines = [
        f"Enterprise Knowledge Workflow 25-Packet Benchmark ({summary['provider']})",
        "-" * 78,
        f"{'Metric':<40} | {'No Caching':>15} | {'With Caching':>15}",
        "-" * 78,
        f"{'Packets Evaluated':<40} | {u['packets_evaluated']:>15} | {c['packets_evaluated']:>15}",
        f"{'Structured Tool Calls Validated':<40} | {u_tools:>15} | {c_tools:>15}",
        f"{'Schema Validation Pass Rate (%)':<40} | {u['schema_validation_pass_rate_pct']:>14.2f}% | {c['schema_validation_pass_rate_pct']:>14.2f}%",
        f"{'Citation-Verified Accuracy (%)':<40} | {u['citation_verified_accuracy_pct']:>14.2f}% | {c['citation_verified_accuracy_pct']:>14.2f}%",
        f"{'Seeded Contradiction Recall (%)':<40} | {u['contradiction_recall_pct']:>14.2f}% | {c['contradiction_recall_pct']:>14.2f}%",
        f"{'End-to-End p50 Latency (ms)':<40} | {u['p50_latency_ms']:>15.3f} | {c['p50_latency_ms']:>15.3f}",
        f"{'End-to-End p95 Latency (ms)':<40} | {u['p95_latency_ms']:>15.3f} | {c['p95_latency_ms']:>15.3f}",
        f"{'Prompt Cache Hit Ratio (%)':<40} | {u['cache_hit_ratio_pct']:>14.2f}% | {c['cache_hit_ratio_pct']:>14.2f}%",
        f"{'Avg Token Cost / Packet (USD)':<40} | ${u['avg_token_cost_usd']:>14.5f} | ${c['avg_token_cost_usd']:>14.5f}",
        f"{'Total 25-Packet Cost (USD)':<40} | ${u['total_token_cost_usd']:>14.5f} | ${c['total_token_cost_usd']:>14.5f}",
        "-" * 78,
        f"Prompt Caching Impact: p95 latency reduced by {d['p95_latency_reduction_pct']:.2f}%, "
        f"avg packet cost reduced by {d['avg_cost_reduction_pct']:.2f}%.",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 25-packet enterprise knowledge workflow benchmark.")
    parser.add_argument(
        "--provider",
        choices=["anthropic", "bedrock"],
        default="anthropic",
        help="Provider adapter to benchmark (default: anthropic)",
    )
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parent / "benchmark_results.json"),
        help="Path to write JSON benchmark output",
    )
    args = parser.parse_args()

    summary = asyncio.run(run_full_benchmark(provider=args.provider))
    out_path = Path(args.output)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(format_report(summary))
    print(f"\nSaved benchmark report to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
