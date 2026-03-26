"""
╔══════════════════════════════════════════════════════════════════════╗
║  LLM-Powered AIOps: Automated Root Cause Analysis Pipeline         ║
║  Full Demo Runner — 3 Scenarios End-to-End                         ║
║                                                                     ║
║  Author: Sarang Mahatwo                                             ║
║  Stack:  LangGraph · AWS Bedrock · OpenSearch · Neo4j               ║
╚══════════════════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import structlog
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

from src.models import PipelineState, AlertContext
from src.config import config
from src.reporting import (
    print_banner, print_scenario_header, print_step,
    print_full_report, save_json_report, console,
)

# Configure structured logging
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.dev.ConsoleRenderer(),
    ]
)
log = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════
# TEST SCENARIOS
# ═══════════════════════════════════════════════════════════════════════

SCENARIOS = [
    {
        "name": "Database Connection Pool Exhaustion",
        "description": "payment-api error rate at 45% after v2.4.0 deployment. DB connections near limit.",
        "alert": AlertContext(
            source="prometheus",
            alert_name="HighErrorRate_PaymentAPI",
            description=(
                "payment-api error rate spiked to 45% (normally <0.1%). "
                "HTTP 503 responses increasing. Database connection timeouts observed. "
                "Started 12 minutes ago after deployment of payment-api v2.4.0."
            ),
            severity_hint="critical",
            labels={
                "service": "payment-api",
                "namespace": "production",
                "cluster": "eks-prod-east",
                "team": "payments",
            },
            annotations={
                "dashboard": "https://grafana.internal/d/payment-api",
                "runbook": "https://wiki.internal/runbooks/payment-api-errors",
            },
            raw_metrics={
                "error_rate_percent": 45.2,
                "p99_latency_ms": 12500,
                "p50_latency_ms": 3200,
                "active_db_connections": 198,
                "max_db_pool_size": 200,
                "pod_count": 8,
                "cpu_percent": 72,
                "memory_percent": 85,
                "requests_per_second": 1250,
            },
            related_logs=[
                "2025-03-13T10:23:41Z ERROR payment-api - Connection pool exhausted. Active: 198/200",
                "2025-03-13T10:23:42Z ERROR payment-api - Timeout acquiring connection from pool after 5000ms",
                "2025-03-13T10:23:43Z WARN  payment-api - Slow query detected: UPDATE transactions SET status='pending' WHERE id=... (8.2s)",
                "2025-03-13T10:23:44Z ERROR payment-api - HTTP 503 returned to client. Circuit breaker OPEN for postgres-primary",
                "2025-03-13T10:23:45Z INFO  payment-api - Deployment v2.4.0 was applied 14 minutes ago by deploy-bot",
                "2025-03-13T10:23:46Z ERROR order-processor - Upstream dependency payment-api returning 503",
                "2025-03-13T10:23:47Z WARN  checkout-ui - Payment processing failed for user session abc123",
            ],
        ),
    },
    {
        "name": "Network Latency Spike (AZ Degradation)",
        "description": "API Gateway p99 latency at 3500ms. Zone-specific to us-east-1c.",
        "alert": AlertContext(
            source="dynatrace",
            alert_name="HighLatency_APIGateway",
            description=(
                "API Gateway p99 latency jumped from 120ms to 3500ms. "
                "Affecting all downstream services. Appears zone-specific to us-east-1c. "
                "No recent deployments. Started 8 minutes ago."
            ),
            severity_hint="high",
            labels={
                "service": "api-gateway",
                "namespace": "production",
                "az": "us-east-1c",
            },
            raw_metrics={
                "p99_latency_ms": 3500,
                "baseline_p99_ms": 120,
                "error_rate_percent": 8.5,
                "packet_loss_percent": 2.1,
                "dns_resolution_ms": 450,
                "baseline_dns_ms": 5,
            },
            related_logs=[
                "2025-03-13T10:30:01Z WARN  api-gateway - Upstream timeout: user-service (us-east-1c) 3200ms",
                "2025-03-13T10:30:02Z WARN  api-gateway - DNS resolution slow for user-service.prod.internal: 420ms",
                "2025-03-13T10:30:03Z INFO  api-gateway - Health check: us-east-1a OK, us-east-1b OK, us-east-1c DEGRADED",
                "2025-03-13T10:30:04Z WARN  api-gateway - 23% of requests routed to us-east-1c experiencing >2s latency",
                "2025-03-13T10:30:05Z ERROR user-service - Connection to redis-cache timed out (us-east-1c instance)",
            ],
        ),
    },
    {
        "name": "Application Memory Leak (OOMKilled)",
        "description": "inventory-service pods OOMKilled repeatedly since v4.2.0 deployment.",
        "alert": AlertContext(
            source="prometheus",
            alert_name="OOMKilled_InventoryService",
            description=(
                "inventory-service pods being OOMKilled repeatedly. "
                "3 out of 5 pods restarted in the last 30 minutes. "
                "Memory usage climbing steadily since deployment of v4.2.0 yesterday."
            ),
            severity_hint="high",
            labels={
                "service": "inventory-service",
                "namespace": "production",
                "team": "catalog",
            },
            raw_metrics={
                "memory_usage_mb": 1950,
                "memory_limit_mb": 2048,
                "heap_usage_percent": 94,
                "gc_pause_ms": 850,
                "oomkill_count_30m": 3,
                "pod_restarts_1h": 5,
                "cpu_percent": 45,
            },
            related_logs=[
                "2025-03-13T09:55:01Z WARN  inventory-service - GC overhead limit exceeded. Heap: 1.9GB/2GB",
                "2025-03-13T09:56:12Z ERROR inventory-service - OOMKilled: pod inventory-service-7b8c9 (exit code 137)",
                "2025-03-13T09:57:00Z INFO  inventory-service - Pod restarted. Init heap: 512MB",
                "2025-03-13T10:15:00Z WARN  inventory-service - Heap climbing: 1.2GB after 18 minutes uptime",
                "2025-03-13T10:20:00Z WARN  product-catalog - Upstream inventory-service latency: 4500ms (baseline 50ms)",
                "2025-03-13T10:22:00Z INFO  inventory-service - v4.2.0 deployed yesterday at 14:30 by ci-pipeline",
            ],
        ),
    },
]


# ═══════════════════════════════════════════════════════════════════════
# PIPELINE RUNNER
# ═══════════════════════════════════════════════════════════════════════

def run_pipeline(pipeline, alert: AlertContext, scenario_name: str) -> PipelineState:
    """Execute the full AIOps pipeline on a single alert."""
    initial = PipelineState(alert=alert)

    console.print(f"  [bold]Run ID:[/]  {initial.run_id}")
    console.print(f"  [bold]Alert:[/]   {alert.alert_name}")
    console.print(f"  [bold]Source:[/]  {alert.source}")
    console.print(f"  [bold]Service:[/] {alert.labels.get('service', 'unknown')}")
    console.print()

    start = time.time()
    final_state = None

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task("Running pipeline...", total=None)

        for step_output in pipeline.stream(initial.model_dump()):
            for node_name, node_state in step_output.items():
                elapsed = time.time() - start
                ps = PipelineState(**node_state)
                progress.update(task, description=f"[cyan]{node_name}[/] ({elapsed:.1f}s)")
                print_step(node_name, elapsed, ps)
                final_state = node_state

    total = time.time() - start
    final = PipelineState(**final_state)

    console.print()
    console.print(f"  [bold green]✅ Pipeline complete in {total:.1f}s[/]")

    return final


# ═══════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════

def main():
    print_banner()

    # ── Step 1: Seed data ──
    console.print()
    console.rule("[bold]Step 1: Seed Test Data[/]", style="blue")
    from scripts.seed_data import seed_all
    seed_all()

    # ── Step 2: Build pipeline ──
    console.print()
    console.rule("[bold]Step 2: Build Pipeline[/]", style="blue")

    from src.opensearch_store import OpenSearchVectorStore
    from src.neo4j_store import Neo4jCausalGraph
    from src.graph import build_pipeline

    # Set up embeddings function
    try:
        from src.bedrock_client import bedrock
        emb_client = bedrock.get_embeddings()
        embed_fn = emb_client.embed_query
        console.print("  [green]✓[/] Bedrock embeddings active")
    except Exception:
        embed_fn = None
        console.print("  [yellow]⚠[/] Using keyword search fallback")

    opensearch = OpenSearchVectorStore(embeddings_fn=embed_fn)
    neo4j = Neo4jCausalGraph()
    pipeline = build_pipeline(opensearch=opensearch, neo4j=neo4j)
    console.print("  [green]✓[/] LangGraph pipeline compiled")

    # ── Step 3: Run scenarios ──
    results = []
    for i, scenario in enumerate(SCENARIOS, 1):
        console.print()
        console.rule(f"[bold]Step 3.{i}: Run Scenario[/]", style="blue")
        print_scenario_header(scenario["name"], scenario["description"])

        try:
            result = run_pipeline(pipeline, scenario["alert"], scenario["name"])
            results.append(result)

            # Print full report
            print_full_report(result)

            # Save JSON
            safe_name = scenario["name"].lower().replace(" ", "_").replace("(", "").replace(")", "")
            save_json_report(result, f"{config.output_dir}/report_{safe_name}.json")

        except Exception as e:
            console.print(f"  [bold red]ERROR:[/] {e}")
            log.error("scenario_failed", scenario=scenario["name"], error=str(e))

    # ── Step 4: Summary ──
    console.print()
    console.rule("[bold]DEMO SUMMARY[/]", style="green")
    console.print()

    from rich.table import Table
    from rich import box

    summary = Table(box=box.ROUNDED, title="Pipeline Results", show_lines=True)
    summary.add_column("Scenario", width=35)
    summary.add_column("Severity", width=10, justify="center")
    summary.add_column("Domain", width=15)
    summary.add_column("Root Cause", width=30)
    summary.add_column("Actions", width=8, justify="center")
    summary.add_column("Conf.", width=6, justify="center")

    for result in results:
        if result.triage and result.root_cause_analysis:
            sev = result.triage.severity.value
            summary.add_row(
                f"{result.alert.alert_name[:35]}",
                f"{SEV_EMOJI.get(sev, '⚪')} {sev}",
                result.triage.domain.value,
                result.root_cause_analysis.root_cause[:30],
                str(len(result.remediation_plan.actions)) if result.remediation_plan else "—",
                f"{result.root_cause_analysis.confidence:.0%}",
            )

    console.print(summary)

    # Metrics
    console.print()
    triage_confs = [r.triage.confidence for r in results if r.triage]
    rca_confs = [r.root_cause_analysis.confidence for r in results if r.root_cause_analysis]
    total_actions = sum(len(r.remediation_plan.actions) for r in results if r.remediation_plan)

    console.print(f"  Scenarios run:           [bold]{len(results)}[/]")
    console.print(f"  Avg triage confidence:   [bold]{sum(triage_confs)/len(triage_confs):.0%}[/]" if triage_confs else "")
    console.print(f"  Avg RCA confidence:      [bold]{sum(rca_confs)/len(rca_confs):.0%}[/]" if rca_confs else "")
    console.print(f"  Total remediation actions:[bold]{total_actions}[/]")
    console.print(f"  Reports saved to:        [bold]{config.output_dir}/[/]")

    console.print()
    console.print("[bold green]Demo complete.[/]")
    console.print()
    console.print("[dim]Next steps:[/]")
    console.print("[dim]  • Neo4j Browser:        http://localhost:7474[/]")
    console.print("[dim]  • OpenSearch Dashboards: http://localhost:5601[/]")
    console.print("[dim]  • JSON Reports:         ./output/[/]")

    # Cleanup
    neo4j.close()


# Need SEV_EMOJI at module level for summary table
SEV_EMOJI = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}


if __name__ == "__main__":
    main()
