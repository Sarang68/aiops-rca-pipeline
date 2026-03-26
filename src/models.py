"""Pydantic data models for the AIOps pipeline."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# ── Enums ──────────────────────────────────────────────────────────────
class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class IncidentDomain(str, Enum):
    INFRASTRUCTURE = "infrastructure"
    APPLICATION = "application"
    NETWORK = "network"
    DATABASE = "database"
    UNKNOWN = "unknown"


class RemediationRisk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


# ── Alert ──────────────────────────────────────────────────────────────
class AlertContext(BaseModel):
    alert_id: str = Field(default_factory=lambda: f"ALT-{uuid.uuid4().hex[:8]}")
    source: str
    alert_name: str
    description: str
    severity_hint: str = "unknown"
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    firing_since: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    raw_metrics: dict[str, Any] = Field(default_factory=dict)
    related_logs: list[str] = Field(default_factory=list)


# ── Triage ─────────────────────────────────────────────────────────────
class TriageResult(BaseModel):
    incident_id: str = Field(default_factory=lambda: f"INC-{uuid.uuid4().hex[:8]}")
    severity: Severity
    domain: IncidentDomain
    blast_radius: str
    summary: str
    confidence: float = Field(ge=0.0, le=1.0)
    escalation_required: bool = False
    routing_reasoning: str = ""


# ── Specialist ─────────────────────────────────────────────────────────
class SpecialistFinding(BaseModel):
    agent_name: str
    domain: IncidentDomain
    findings: list[str]
    suspected_components: list[str]
    evidence: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(ge=0.0, le=1.0)
    recommended_next_steps: list[str] = Field(default_factory=list)


# ── RCA ────────────────────────────────────────────────────────────────
class CausalLink(BaseModel):
    source_event: str
    target_event: str
    relationship: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: str = ""


class RootCauseAnalysis(BaseModel):
    root_cause: str
    causal_chain: list[CausalLink]
    contributing_factors: list[str]
    similar_past_incidents: list[dict[str, Any]] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    runbook_references: list[str] = Field(default_factory=list)


# ── Remediation ────────────────────────────────────────────────────────
class RemediationAction(BaseModel):
    action_id: str = Field(default_factory=lambda: f"REM-{uuid.uuid4().hex[:8]}")
    description: str
    action_type: str
    risk_level: RemediationRisk
    target_system: str
    command: str = ""
    rollback_command: str = ""
    estimated_impact: str = ""
    requires_approval: bool = False


class RemediationPlan(BaseModel):
    actions: list[RemediationAction]
    auto_executable: list[str] = Field(default_factory=list)
    requires_human_approval: list[str] = Field(default_factory=list)
    estimated_resolution_time: str = ""
    notification_channels: list[str] = Field(default_factory=lambda: ["slack", "pagerduty"])


# ── Pipeline State ─────────────────────────────────────────────────────
class PipelineState(BaseModel):
    alert: AlertContext
    run_id: str = Field(default_factory=lambda: f"RUN-{uuid.uuid4().hex[:12]}")
    started_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    triage: Optional[TriageResult] = None
    specialist_findings: list[SpecialistFinding] = Field(default_factory=list)
    root_cause_analysis: Optional[RootCauseAnalysis] = None
    remediation_plan: Optional[RemediationPlan] = None
    rag_context: dict[str, Any] = Field(default_factory=dict)
    dependency_graph_context: dict[str, Any] = Field(default_factory=dict)
    execution_log: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    class Config:
        arbitrary_types_allowed = True
