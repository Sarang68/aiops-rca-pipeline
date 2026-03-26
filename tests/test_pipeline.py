"""Integration tests for the AIOps pipeline components."""

from __future__ import annotations

import json
import pytest
from pathlib import Path

from src.models import (
    AlertContext, TriageResult, SpecialistFinding, RootCauseAnalysis,
    RemediationPlan, RemediationAction, CausalLink, PipelineState,
    Severity, IncidentDomain, RemediationRisk,
)


# ═══════════════════════════════════════════════════════════════════════
# MODEL TESTS — Ensure Pydantic validation works
# ═══════════════════════════════════════════════════════════════════════

class TestModels:

    def test_alert_context_defaults(self):
        alert = AlertContext(
            source="prometheus",
            alert_name="TestAlert",
            description="Test description",
        )
        assert alert.alert_id.startswith("ALT-")
        assert alert.source == "prometheus"
        assert alert.labels == {}

    def test_triage_result_validation(self):
        triage = TriageResult(
            severity=Severity.CRITICAL,
            domain=IncidentDomain.DATABASE,
            blast_radius="payment-api, checkout-ui",
            summary="DB connection pool exhausted",
            confidence=0.92,
        )
        assert triage.incident_id.startswith("INC-")
        assert triage.severity == Severity.CRITICAL

    def test_confidence_bounds(self):
        with pytest.raises(Exception):
            TriageResult(
                severity=Severity.HIGH,
                domain=IncidentDomain.APPLICATION,
                blast_radius="test",
                summary="test",
                confidence=1.5,  # Out of bounds
            )

    def test_causal_chain(self):
        link = CausalLink(
            source_event="deployment v2.4.0",
            target_event="connection leak",
            relationship="caused_by",
            confidence=0.9,
            evidence="deployment log correlation",
        )
        assert link.relationship == "caused_by"

    def test_pipeline_state_roundtrip(self):
        alert = AlertContext(
            source="prometheus",
            alert_name="Test",
            description="Test",
        )
        state = PipelineState(alert=alert)
        dumped = state.model_dump()
        restored = PipelineState(**dumped)
        assert restored.run_id == state.run_id
        assert restored.alert.alert_name == "Test"

    def test_remediation_risk_gating(self):
        action_low = RemediationAction(
            description="Restart pod",
            action_type="restart_pod",
            risk_level=RemediationRisk.LOW,
            target_system="payment-api",
            command="kubectl delete pod payment-api-xyz",
            rollback_command="kubectl rollout undo deployment/payment-api",
        )
        assert not action_low.requires_approval

        action_high = RemediationAction(
            description="Rollback deployment",
            action_type="rollback_deploy",
            risk_level=RemediationRisk.HIGH,
            target_system="payment-api",
            requires_approval=True,
        )
        assert action_high.requires_approval


# ═══════════════════════════════════════════════════════════════════════
# DATA FILE TESTS — Ensure test data is valid
# ═══════════════════════════════════════════════════════════════════════

class TestDataFiles:

    def test_runbooks_valid(self):
        data = json.loads(Path("data/runbooks.json").read_text())
        assert len(data) == 10
        for rb in data:
            assert "id" in rb
            assert "title" in rb
            assert "content" in rb
            assert "category" in rb
            assert len(rb["content"]) > 50  # Substantive content

    def test_incidents_valid(self):
        data = json.loads(Path("data/incidents.json").read_text())
        assert len(data) == 8
        for inc in data:
            assert "id" in inc
            assert "root_cause" in inc
            assert "resolution" in inc
            assert "severity" in inc
            assert inc["severity"] in ("critical", "high", "medium", "low")

    def test_service_graph_valid(self):
        data = json.loads(Path("data/service_graph.json").read_text())
        assert len(data["services"]) == 13
        assert len(data["dependencies"]) == 19

        service_names = {s["name"] for s in data["services"]}
        for dep in data["dependencies"]:
            assert dep["source"] in service_names, f"Unknown source: {dep['source']}"
            assert dep["target"] in service_names, f"Unknown target: {dep['target']}"


# ═══════════════════════════════════════════════════════════════════════
# SCENARIO TESTS — Verify test scenarios are well-formed
# ═══════════════════════════════════════════════════════════════════════

class TestScenarios:

    def _load_scenarios(self):
        from scripts.run_demo import SCENARIOS
        return SCENARIOS

    def test_all_scenarios_have_required_fields(self):
        for s in self._load_scenarios():
            assert "name" in s
            assert "description" in s
            assert "alert" in s
            assert isinstance(s["alert"], AlertContext)
            assert s["alert"].related_logs, f"Scenario {s['name']} has no logs"
            assert s["alert"].raw_metrics, f"Scenario {s['name']} has no metrics"
            assert s["alert"].labels.get("service"), f"Scenario {s['name']} has no service label"

    def test_scenario_count(self):
        assert len(self._load_scenarios()) == 3


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
