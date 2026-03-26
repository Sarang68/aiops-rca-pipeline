"""LangGraph pipeline definition — hub-and-spoke multi-agent orchestration."""

from __future__ import annotations

import structlog
from langgraph.graph import StateGraph, END

from src.models import PipelineState, IncidentDomain
from src.agents import (
    init_agents, triage_agent, infra_agent, app_agent,
    network_agent, db_agent, rca_agent, remediation_agent,
)
from src.bedrock_client import bedrock
from src.opensearch_store import OpenSearchVectorStore
from src.neo4j_store import Neo4jCausalGraph
from src.rag_assembler import RAGContextAssembler

log = structlog.get_logger()


def route_to_specialists(state: dict) -> str:
    """Conditional edge: triage domain → specialist agent."""
    ps = PipelineState(**state)
    if not ps.triage:
        return "infra_agent"

    mapping = {
        IncidentDomain.INFRASTRUCTURE: "infra_agent",
        IncidentDomain.APPLICATION: "app_agent",
        IncidentDomain.NETWORK: "network_agent",
        IncidentDomain.DATABASE: "db_agent",
        IncidentDomain.UNKNOWN: "infra_agent",
    }
    route = mapping.get(ps.triage.domain, "infra_agent")
    log.info("routing", domain=ps.triage.domain.value, route=route)
    return route


def build_pipeline(
    opensearch: OpenSearchVectorStore,
    neo4j: Neo4jCausalGraph,
):
    """Build and compile the full LangGraph pipeline."""

    # Initialize LLM clients
    llm = bedrock.get_llm()
    fast_llm = bedrock.get_fast_llm()

    # Initialize RAG assembler
    rag = RAGContextAssembler(vector_store=opensearch, graph_store=neo4j)

    # Inject dependencies into agents module
    init_agents(llm=llm, fast_llm=fast_llm, rag=rag, graph_db=neo4j)

    # Build state graph
    workflow = StateGraph(dict)

    workflow.add_node("triage", triage_agent)
    workflow.add_node("infra_agent", infra_agent)
    workflow.add_node("app_agent", app_agent)
    workflow.add_node("network_agent", network_agent)
    workflow.add_node("db_agent", db_agent)
    workflow.add_node("rca", rca_agent)
    workflow.add_node("remediation", remediation_agent)

    workflow.set_entry_point("triage")

    workflow.add_conditional_edges(
        "triage",
        route_to_specialists,
        {
            "infra_agent": "infra_agent",
            "app_agent": "app_agent",
            "network_agent": "network_agent",
            "db_agent": "db_agent",
        },
    )

    for agent in ["infra_agent", "app_agent", "network_agent", "db_agent"]:
        workflow.add_edge(agent, "rca")

    workflow.add_edge("rca", "remediation")
    workflow.add_edge("remediation", END)

    compiled = workflow.compile()
    log.info("pipeline_compiled", flow="triage → specialist → rca → remediation → END")
    return compiled
