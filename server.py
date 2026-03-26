"""
FastAPI backend for the AIOps Demo Dashboard.
Runs the real LangGraph pipeline against live OpenSearch, Neo4j, and AWS Bedrock.
Streams results to the frontend via Server-Sent Events (SSE).
"""

from __future__ import annotations

import json
import time
import asyncio
import traceback
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncGenerator

import structlog
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ── Pipeline imports (reuse everything from the existing project) ──
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from src.config import config
from src.models import PipelineState, AlertContext, IncidentDomain
from src.opensearch_store import OpenSearchVectorStore
from src.neo4j_store import Neo4jCausalGraph
from src.graph import build_pipeline

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.dev.ConsoleRenderer(),
    ]
)
log = structlog.get_logger()

# ── Global state ──
pipeline = None
opensearch = None
neo4j_db = None
is_ready = False


# ═══════════════════════════════════════════════════════════════════
# LIFESPAN — Initialize all services on startup
# ═══════════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    global pipeline, opensearch, neo4j_db, is_ready
    log.info("startup_begin")

    try:
        # 1. OpenSearch
        log.info("connecting_opensearch", endpoint=config.opensearch_endpoint[:50])
        try:
            from src.bedrock_client import bedrock
            emb_client = bedrock.get_embeddings()
            embed_fn = emb_client.embed_query
            log.info("embeddings_active", model=config.embedding_model_id)
        except Exception as e:
            embed_fn = None
            log.warn("embeddings_fallback_to_keyword", error=str(e))

        opensearch = OpenSearchVectorStore(embeddings_fn=embed_fn)
        opensearch.wait_for_ready(timeout=60)
        opensearch.create_indices()

        # Check if data is seeded
        try:
            test = opensearch.search_similar("database connection", config.runbook_index, k=1)
            if not test:
                raise Exception("No data")
            log.info("opensearch_data_found")
        except Exception:
            log.info("seeding_opensearch_data")
            opensearch.seed_runbooks()
            opensearch.seed_incidents()
            log.info("opensearch_seeded")

        # 2. Neo4j
        log.info("connecting_neo4j", uri=config.neo4j_uri)
        neo4j_db = Neo4jCausalGraph()
        neo4j_db.wait_for_ready(timeout=60)

        stats = neo4j_db.get_graph_stats()
        if stats["nodes"] == 0:
            log.info("seeding_neo4j_graph")
            neo4j_db.seed_graph()
        log.info("neo4j_ready", **neo4j_db.get_graph_stats())

        # 3. Build pipeline
        log.info("building_pipeline")
        pipeline = build_pipeline(opensearch=opensearch, neo4j=neo4j_db)
        log.info("pipeline_ready")

        is_ready = True
        log.info("startup_complete", status="ALL SYSTEMS GO")

    except Exception as e:
        log.error("startup_failed", error=str(e))
        log.error("traceback", tb=traceback.format_exc())
        # Allow app to start but mark as not ready
        is_ready = False

    yield

    # Shutdown
    log.info("shutdown")
    if neo4j_db:
        neo4j_db.close()


# ═══════════════════════════════════════════════════════════════════
# APP
# ═══════════════════════════════════════════════════════════════════

app = FastAPI(
    title="AIOps RCA Pipeline API",
    description="LLM-Powered Root Cause Analysis with LangGraph, AWS Bedrock, OpenSearch & Neo4j",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ═══════════════════════════════════════════════════════════════════
# TEST SCENARIOS
# ═══════════════════════════════════════════════════════════════════

SCENARIOS = {
    "db-pool": AlertContext(
        source="prometheus",
        alert_name="HighErrorRate_PaymentAPI",
        description="payment-api error rate spiked to 45% (normally <0.1%). HTTP 503 responses increasing. Database connection timeouts observed. Started 12 minutes ago after deployment of payment-api v2.4.0.",
        severity_hint="critical",
        labels={"service": "payment-api", "namespace": "production", "cluster": "eks-prod-east", "team": "payments"},
        raw_metrics={"error_rate_percent": 45.2, "p99_latency_ms": 12500, "active_db_connections": 198, "max_db_pool_size": 200, "pod_count": 8, "cpu_percent": 72, "memory_percent": 85},
        related_logs=[
            "2025-03-13T10:23:41Z ERROR payment-api - Connection pool exhausted. Active: 198/200",
            "2025-03-13T10:23:42Z ERROR payment-api - Timeout acquiring connection from pool after 5000ms",
            "2025-03-13T10:23:43Z WARN  payment-api - Slow query: UPDATE transactions SET status='pending' (8.2s)",
            "2025-03-13T10:23:44Z ERROR payment-api - HTTP 503 returned. Circuit breaker OPEN for postgres-primary",
            "2025-03-13T10:23:45Z INFO  payment-api - Deployment v2.4.0 applied 14 minutes ago by deploy-bot",
            "2025-03-13T10:23:46Z ERROR order-processor - Upstream payment-api returning 503",
        ],
    ),
    "network-az": AlertContext(
        source="dynatrace",
        alert_name="HighLatency_APIGateway",
        description="API Gateway p99 latency jumped from 120ms to 3500ms. Affecting all downstream services. Zone-specific to us-east-1c. No recent deployments.",
        severity_hint="high",
        labels={"service": "api-gateway", "namespace": "production", "az": "us-east-1c"},
        raw_metrics={"p99_latency_ms": 3500, "baseline_p99_ms": 120, "error_rate_percent": 8.5, "packet_loss_percent": 2.1, "dns_resolution_ms": 450},
        related_logs=[
            "2025-03-13T10:30:01Z WARN  api-gateway - Upstream timeout: user-service (us-east-1c) 3200ms",
            "2025-03-13T10:30:02Z WARN  api-gateway - DNS resolution slow: user-service.prod.internal: 420ms",
            "2025-03-13T10:30:03Z INFO  api-gateway - Health check: us-east-1a OK, us-east-1b OK, us-east-1c DEGRADED",
            "2025-03-13T10:30:04Z WARN  api-gateway - 23% requests to us-east-1c experiencing >2s latency",
            "2025-03-13T10:30:05Z ERROR api-gateway - Connection to redis-cache timed out (us-east-1c)",
        ],
    ),
    "memory-leak": AlertContext(
        source="prometheus",
        alert_name="OOMKilled_InventoryService",
        description="inventory-service pods OOMKilled repeatedly. 3/5 pods restarted in 30 minutes. Memory climbing since v4.2.0 deployment yesterday.",
        severity_hint="high",
        labels={"service": "inventory-service", "namespace": "production", "team": "catalog"},
        raw_metrics={"memory_usage_mb": 1950, "memory_limit_mb": 2048, "heap_usage_percent": 94, "gc_pause_ms": 850, "oomkill_count_30m": 3, "pod_restarts_1h": 5, "cpu_percent": 45},
        related_logs=[
            "2025-03-13T09:55:01Z WARN  inventory-service - GC overhead limit exceeded. Heap: 1.9GB/2GB",
            "2025-03-13T09:56:12Z ERROR inventory-service - OOMKilled: pod inventory-service-7b8c9 (exit code 137)",
            "2025-03-13T09:57:00Z INFO  inventory-service - Pod restarted. Init heap: 512MB",
            "2025-03-13T10:15:00Z WARN  inventory-service - Heap climbing: 1.2GB after 18 minutes uptime",
            "2025-03-13T10:20:00Z WARN  product-catalog - Upstream inventory-service latency: 4500ms (baseline 50ms)",
            "2025-03-13T10:22:00Z INFO  inventory-service - v4.2.0 deployed yesterday at 14:30 by ci-pipeline",
        ],
    ),
}


# ═══════════════════════════════════════════════════════════════════
# API ENDPOINTS
# ═══════════════════════════════════════════════════════════════════

@app.get("/api/health")
def health():
    return {
        "status": "ready" if is_ready else "initializing",
        "opensearch": opensearch is not None,
        "neo4j": neo4j_db is not None,
        "pipeline": pipeline is not None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/scenarios")
def list_scenarios():
    return {
        sid: {
            "id": sid,
            "name": alert.alert_name,
            "source": alert.source,
            "service": alert.labels.get("service", "unknown"),
            "description": alert.description[:120],
            "severity_hint": alert.severity_hint,
            "metrics": alert.raw_metrics,
        }
        for sid, alert in SCENARIOS.items()
    }


@app.get("/api/graph/blast-radius/{service}")
def blast_radius(service: str):
    if not neo4j_db:
        raise HTTPException(503, "Neo4j not ready")
    return neo4j_db.get_blast_radius(service)


@app.get("/api/graph/stats")
def graph_stats():
    if not neo4j_db:
        raise HTTPException(503, "Neo4j not ready")
    return neo4j_db.get_graph_stats()


@app.get("/api/search/runbooks")
def search_runbooks(q: str, k: int = 3):
    if not opensearch:
        raise HTTPException(503, "OpenSearch not ready")
    return opensearch.search_similar(q, config.runbook_index, k=k)


@app.get("/api/search/incidents")
def search_incidents(q: str, k: int = 3):
    if not opensearch:
        raise HTTPException(503, "OpenSearch not ready")
    return opensearch.search_similar(q, config.incident_index, k=k)


# ═══════════════════════════════════════════════════════════════════
# SSE STREAMING PIPELINE EXECUTION
# ═══════════════════════════════════════════════════════════════════

def sse_event(event_type: str, data: dict) -> str:
    """Format a Server-Sent Event."""
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


async def run_pipeline_stream(scenario_id: str) -> AsyncGenerator[str, None]:
    """Generator that runs the pipeline and yields SSE events for each step."""
    if not is_ready or not pipeline:
        yield sse_event("error", {"message": "Pipeline not ready. Check /api/health"})
        return

    alert = SCENARIOS.get(scenario_id)
    if not alert:
        yield sse_event("error", {"message": f"Unknown scenario: {scenario_id}"})
        return

    initial = PipelineState(alert=alert)

    yield sse_event("pipeline_start", {
        "run_id": initial.run_id,
        "alert_id": alert.alert_id,
        "alert_name": alert.alert_name,
        "service": alert.labels.get("service", "unknown"),
        "source": alert.source,
        "metrics": alert.raw_metrics,
        "logs": alert.related_logs,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    await asyncio.sleep(0.1)

    start_time = time.time()
    step_count = 0

    try:
        # Run the LangGraph pipeline — stream each node's output
        for step_output in pipeline.stream(initial.model_dump()):
            for node_name, node_state in step_output.items():
                step_count += 1
                elapsed = time.time() - start_time
                ps = PipelineState(**node_state)

                # Build step-specific payload
                step_data = {
                    "node": node_name,
                    "step": step_count,
                    "elapsed_seconds": round(elapsed, 2),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

                if node_name == "triage" and ps.triage:
                    step_data["triage"] = {
                        "incident_id": ps.triage.incident_id,
                        "severity": ps.triage.severity.value,
                        "domain": ps.triage.domain.value,
                        "blast_radius": ps.triage.blast_radius,
                        "summary": ps.triage.summary,
                        "confidence": ps.triage.confidence,
                        "escalation_required": ps.triage.escalation_required,
                        "routing_reasoning": ps.triage.routing_reasoning,
                    }

                elif "agent" in node_name and ps.specialist_findings:
                    f = ps.specialist_findings[-1]
                    step_data["specialist"] = {
                        "agent_name": f.agent_name,
                        "domain": f.domain.value,
                        "findings": f.findings,
                        "suspected_components": f.suspected_components,
                        "confidence": f.confidence,
                        "recommended_next_steps": f.recommended_next_steps,
                        "evidence": f.evidence,
                    }

                elif node_name == "rca" and ps.root_cause_analysis:
                    r = ps.root_cause_analysis
                    step_data["rca"] = {
                        "root_cause": r.root_cause,
                        "causal_chain": [
                            {"source_event": l.source_event, "target_event": l.target_event,
                             "relationship": l.relationship, "confidence": l.confidence, "evidence": l.evidence}
                            for l in r.causal_chain
                        ],
                        "contributing_factors": r.contributing_factors,
                        "similar_past_incidents": r.similar_past_incidents,
                        "confidence": r.confidence,
                        "runbook_references": r.runbook_references,
                    }

                elif node_name == "remediation" and ps.remediation_plan:
                    p = ps.remediation_plan
                    step_data["remediation"] = {
                        "actions": [
                            {"action_id": a.action_id, "description": a.description,
                             "action_type": a.action_type, "risk_level": a.risk_level.value,
                             "target_system": a.target_system, "command": a.command,
                             "rollback_command": a.rollback_command, "requires_approval": a.requires_approval}
                            for a in p.actions
                        ],
                        "auto_executable": p.auto_executable,
                        "requires_human_approval": p.requires_human_approval,
                        "estimated_resolution_time": p.estimated_resolution_time,
                    }

                yield sse_event("step_complete", step_data)
                await asyncio.sleep(0.05)  # Small delay for streaming feel

        total_time = time.time() - start_time

        # Final state
        final_ps = PipelineState(**node_state)
        yield sse_event("pipeline_complete", {
            "run_id": initial.run_id,
            "total_seconds": round(total_time, 2),
            "steps": step_count,
            "audit_log": final_ps.execution_log,
        })

    except Exception as ex:
        log.error("pipeline_error", error=str(ex), traceback=traceback.format_exc())
        yield sse_event("error", {
            "message": str(ex),
            "elapsed_seconds": round(time.time() - start_time, 2),
        })


@app.get("/api/pipeline/run/{scenario_id}")
async def run_scenario(scenario_id: str):
    """SSE endpoint — streams pipeline execution results in real-time."""
    return StreamingResponse(
        run_pipeline_stream(scenario_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ═══════════════════════════════════════════════════════════════════
# SERVE FRONTEND
# ═══════════════════════════════════════════════════════════════════

@app.get("/")
def serve_frontend():
    """Serve the dashboard HTML."""
    frontend_path = os.path.join(os.path.dirname(__file__), "frontend", "index.html")
    if os.path.exists(frontend_path):
        return FileResponse(frontend_path)
    return HTMLResponse("<h1>AIOps API Running</h1><p>Frontend not found. Place index.html in ./frontend/</p>")


# ═══════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    uvicorn.run(
        "server:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="info",
    )
