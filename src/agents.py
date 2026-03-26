"""Agent implementations — LLM-backed functions for each pipeline stage."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import structlog
from langchain_core.messages import HumanMessage
from tenacity import retry, stop_after_attempt, wait_exponential

from src.models import (
    PipelineState, TriageResult, SpecialistFinding, RootCauseAnalysis,
    RemediationPlan, RemediationRisk, IncidentDomain,
)

log = structlog.get_logger()

# ── Module-level references (set by graph.py at init time) ─────────
_llm = None
_fast_llm = None
_rag = None
_graph_db = None


def init_agents(llm, fast_llm, rag, graph_db):
    """Inject dependencies into module scope."""
    global _llm, _fast_llm, _rag, _graph_db
    _llm, _fast_llm, _rag, _graph_db = llm, fast_llm, rag, graph_db


# ── Helpers ────────────────────────────────────────────────────────
def _safe_parse_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        cleaned = "\n".join(lines[1:])
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    start = cleaned.find("{")
    end = cleaned.rfind("}") + 1
    if start >= 0 and end > start:
        cleaned = cleaned[start:end]
    return json.loads(cleaned)


def _log_exec(state: PipelineState, agent: str, action: str, details: str = ""):
    state.execution_log.append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "agent": agent, "action": action, "details": details,
        "run_id": state.run_id,
    })


# ── Prompts ────────────────────────────────────────────────────────
TRIAGE_PROMPT = """You are an expert AIOps Triage Agent. Analyze the alert and classify it.

Respond ONLY with valid JSON:
{{
  "severity": "critical|high|medium|low",
  "domain": "infrastructure|application|network|database|unknown",
  "blast_radius": "description of affected services/users",
  "summary": "concise incident summary",
  "confidence": 0.0-1.0,
  "escalation_required": true/false,
  "routing_reasoning": "why this domain/severity"
}}

Severity guide:
- critical: Revenue impact, data loss, full outage
- high: Degraded experience, SLA at risk
- medium: Partial degradation, workaround exists
- low: Cosmetic, informational

## Context
{context}

## Alert
{alert}"""


SPECIALIST_PROMPT = """You are an expert {domain} specialist for AIOps root cause analysis.

Respond ONLY with valid JSON:
{{
  "agent_name": "{domain}_specialist",
  "domain": "{domain}",
  "findings": ["finding1", "finding2"],
  "suspected_components": ["component1"],
  "evidence": {{"key": "value"}},
  "confidence": 0.0-1.0,
  "recommended_next_steps": ["step1"]
}}

Think like an experienced {domain} SRE. Consider recent changes, resource exhaustion, cascading failures, known failure modes.

## Alert
{alert}

## Context
{context}"""


RCA_PROMPT = """You are a Root Cause Analysis expert. Synthesize specialist findings into a causal chain.

Respond ONLY with valid JSON:
{{
  "root_cause": "description",
  "causal_chain": [
    {{"source_event": "symptom", "target_event": "cause", "relationship": "caused_by", "confidence": 0.9, "evidence": "..."}}
  ],
  "contributing_factors": ["factor1"],
  "similar_past_incidents": [],
  "confidence": 0.0-1.0,
  "runbook_references": ["RB-001"]
}}

Build: symptom → intermediate causes → root cause. Reference past incidents if similar.

## Findings & Context
{context}

## Alert
{alert}"""


REMEDIATION_PROMPT = """You are an automated remediation engine. Propose concrete fix actions.

Rules:
- LOW risk (restart pod, clear cache, scale up) → auto-execute
- MEDIUM risk (config change, failover) → auto with monitoring
- HIGH risk (rollback deploy, schema change) → human approval required
- Every action MUST have a rollback command

Respond ONLY with valid JSON:
{{
  "actions": [
    {{
      "description": "...",
      "action_type": "restart_pod|scale_up|failover|config_change|rollback_deploy|clear_cache|kill_sessions",
      "risk_level": "low|medium|high",
      "target_system": "service-name",
      "command": "kubectl ...",
      "rollback_command": "kubectl ...",
      "estimated_impact": "...",
      "requires_approval": false
    }}
  ],
  "auto_executable": [],
  "requires_human_approval": [],
  "estimated_resolution_time": "15 minutes",
  "notification_channels": ["slack", "pagerduty"]
}}

## Root Cause Analysis
{rca}

## Alert
{alert}

## Runbooks
{runbooks}"""


# ── Agent Functions ────────────────────────────────────────────────

@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
def triage_agent(state: dict) -> dict:
    ps = PipelineState(**state)
    log.info("triage_start", alert_id=ps.alert.alert_id)
    _log_exec(ps, "triage", "start", f"Processing {ps.alert.alert_id}")

    context = _rag.assemble_triage_context(ps.alert)
    ps.rag_context["triage"] = context

    prompt = TRIAGE_PROMPT.format(
        context=json.dumps(context, indent=2, default=str),
        alert=ps.alert.model_dump_json(indent=2),
    )
    response = _fast_llm.invoke([HumanMessage(content=prompt)])
    result = _safe_parse_json(response.content)
    triage = TriageResult(**result)
    ps.triage = triage

    _log_exec(ps, "triage", "complete",
              f"severity={triage.severity} domain={triage.domain} conf={triage.confidence}")
    log.info("triage_complete", severity=triage.severity.value,
             domain=triage.domain.value, confidence=triage.confidence)
    return ps.model_dump()


def _run_specialist(state: dict, domain: IncidentDomain) -> dict:
    ps = PipelineState(**state)
    log.info("specialist_start", domain=domain.value)
    _log_exec(ps, f"specialist_{domain.value}", "start")

    context = _rag.assemble_specialist_context(ps.alert, domain)
    prompt = SPECIALIST_PROMPT.format(
        domain=domain.value,
        alert=ps.alert.model_dump_json(indent=2),
        context=json.dumps(context, indent=2, default=str),
    )
    response = _llm.invoke([HumanMessage(content=prompt)])
    result = _safe_parse_json(response.content)
    finding = SpecialistFinding(**result)
    ps.specialist_findings.append(finding)

    _log_exec(ps, f"specialist_{domain.value}", "complete",
              f"conf={finding.confidence} suspects={finding.suspected_components}")
    log.info("specialist_complete", domain=domain.value, confidence=finding.confidence)
    return ps.model_dump()


def infra_agent(state: dict) -> dict:
    return _run_specialist(state, IncidentDomain.INFRASTRUCTURE)

def app_agent(state: dict) -> dict:
    return _run_specialist(state, IncidentDomain.APPLICATION)

def network_agent(state: dict) -> dict:
    return _run_specialist(state, IncidentDomain.NETWORK)

def db_agent(state: dict) -> dict:
    return _run_specialist(state, IncidentDomain.DATABASE)


@retry(stop=stop_after_attempt(2), wait=wait_exponential(min=2, max=15))
def rca_agent(state: dict) -> dict:
    ps = PipelineState(**state)
    log.info("rca_start", findings=len(ps.specialist_findings))
    _log_exec(ps, "rca", "start", f"{len(ps.specialist_findings)} findings")

    context = _rag.assemble_rca_context(ps.alert, ps.specialist_findings)
    prompt = RCA_PROMPT.format(
        context=json.dumps(context, indent=2, default=str),
        alert=ps.alert.model_dump_json(indent=2),
    )
    response = _llm.invoke([HumanMessage(content=prompt)])
    result = _safe_parse_json(response.content)
    rca = RootCauseAnalysis(**result)
    ps.root_cause_analysis = rca

    if ps.triage:
        _graph_db.store_causal_chain(ps.triage.incident_id, rca.causal_chain)

    _log_exec(ps, "rca", "complete", f"root_cause={rca.root_cause[:80]} conf={rca.confidence}")
    log.info("rca_complete", root_cause=rca.root_cause[:60], confidence=rca.confidence)
    return ps.model_dump()


@retry(stop=stop_after_attempt(2), wait=wait_exponential(min=1, max=10))
def remediation_agent(state: dict) -> dict:
    ps = PipelineState(**state)
    log.info("remediation_start")
    _log_exec(ps, "remediation", "start")

    runbooks = ps.rag_context.get("rca", {}).get("relevant_runbooks", [])
    prompt = REMEDIATION_PROMPT.format(
        rca=ps.root_cause_analysis.model_dump_json(indent=2) if ps.root_cause_analysis else "N/A",
        alert=ps.alert.model_dump_json(indent=2),
        runbooks=json.dumps(runbooks, indent=2, default=str),
    )
    response = _llm.invoke([HumanMessage(content=prompt)])
    result = _safe_parse_json(response.content)
    plan = RemediationPlan(**result)

    for action in plan.actions:
        if action.risk_level == RemediationRisk.HIGH:
            action.requires_approval = True
            if action.action_id not in plan.requires_human_approval:
                plan.requires_human_approval.append(action.action_id)
        else:
            if action.action_id not in plan.auto_executable:
                plan.auto_executable.append(action.action_id)

    ps.remediation_plan = plan
    _log_exec(ps, "remediation", "complete",
              f"actions={len(plan.actions)} auto={len(plan.auto_executable)} approval={len(plan.requires_human_approval)}")
    log.info("remediation_complete", actions=len(plan.actions))
    return ps.model_dump()
