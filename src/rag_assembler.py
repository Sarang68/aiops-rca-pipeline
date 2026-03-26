"""RAG Context Assembler — builds rich context for each agent from OpenSearch + Neo4j."""

from __future__ import annotations

import json
from typing import Any

import structlog

from src.models import AlertContext, IncidentDomain, SpecialistFinding
from src.opensearch_store import OpenSearchVectorStore
from src.neo4j_store import Neo4jCausalGraph
from src.config import config

log = structlog.get_logger()


class RAGContextAssembler:

    def __init__(self, vector_store: OpenSearchVectorStore, graph_store: Neo4jCausalGraph):
        self.vs = vector_store
        self.gs = graph_store

    def assemble_triage_context(self, alert: AlertContext) -> dict[str, Any]:
        query = f"{alert.alert_name} {alert.description}"
        runbooks = self.vs.search_similar(query, config.runbook_index, k=3)
        incidents = self.vs.search_similar(query, config.incident_index, k=3)
        service = alert.labels.get("service", "")
        blast = self.gs.get_blast_radius(service) if service else {}
        return {
            "relevant_runbooks": runbooks,
            "similar_past_incidents": incidents,
            "blast_radius": blast,
            "raw_metrics": alert.raw_metrics,
            "related_logs": alert.related_logs[:20],
        }

    def assemble_specialist_context(self, alert: AlertContext, domain: IncidentDomain) -> dict[str, Any]:
        query = f"{domain.value} {alert.alert_name} {alert.description}"
        runbooks = self.vs.search_similar(query, config.runbook_index, k=3)
        service = alert.labels.get("service", "")
        deps = self.gs.get_blast_radius(service, depth=2) if service else {}
        return {
            "domain": domain.value,
            "relevant_runbooks": runbooks,
            "service_dependencies": deps,
            "metrics": alert.raw_metrics,
            "logs": alert.related_logs[:30],
        }

    def assemble_rca_context(self, alert: AlertContext, findings: list[SpecialistFinding]) -> dict[str, Any]:
        suspects = []
        for f in findings:
            suspects.extend(f.suspected_components)
        combined = " ".join(suspects) + " " + alert.description
        incidents = self.vs.search_similar(combined, config.incident_index, k=5)
        runbooks = self.vs.search_similar(combined, config.runbook_index, k=5)
        dep_info = {}
        for comp in suspects[:5]:
            br = self.gs.get_blast_radius(comp, depth=2)
            if br.get("downstream_affected"):
                dep_info[comp] = br
        return {
            "specialist_findings": [f.model_dump() for f in findings],
            "similar_past_incidents": incidents,
            "relevant_runbooks": runbooks,
            "dependency_analysis": dep_info,
        }
