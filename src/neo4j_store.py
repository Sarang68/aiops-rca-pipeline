"""Neo4j graph store for service dependencies & causal chains."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import structlog
from neo4j import GraphDatabase

from src.config import config
from src.models import CausalLink

log = structlog.get_logger()


class Neo4jCausalGraph:
    """Neo4j-backed graph for dependency mapping, blast radius, and causal analysis."""

    def __init__(self):
        self.driver = GraphDatabase.driver(
            config.neo4j_uri,
            auth=(config.neo4j_user, config.neo4j_password),
        )
        log.info("neo4j_init", uri=config.neo4j_uri)

    def wait_for_ready(self, timeout: int = 120):
        start = time.time()
        while time.time() - start < timeout:
            try:
                self.driver.verify_connectivity()
                log.info("neo4j_ready")
                return True
            except Exception:
                time.sleep(3)
        raise TimeoutError("Neo4j not ready")

    def seed_graph(self, data_path: str = "data/service_graph.json"):
        """Seed the service dependency graph from JSON."""
        data = json.loads(Path(data_path).read_text())

        with self.driver.session() as session:
            # Clear existing
            session.run("MATCH (n) DETACH DELETE n")

            # Create service nodes
            for svc in data["services"]:
                session.run(
                    "CREATE (s:Service {name: $name, type: $type, team: $team, tier: $tier, az: $az})",
                    **svc,
                )

            # Create dependency edges
            for dep in data["dependencies"]:
                session.run(
                    f"MATCH (a:Service {{name: $source}}), (b:Service {{name: $target}}) "
                    f"CREATE (a)-[:{dep['type']} {{protocol: $protocol, criticality: $criticality}}]->(b)",
                    source=dep["source"], target=dep["target"],
                    protocol=dep["protocol"], criticality=dep["criticality"],
                )

        log.info("neo4j_graph_seeded",
                 services=len(data["services"]),
                 dependencies=len(data["dependencies"]))

    def get_blast_radius(self, service_name: str, depth: int = 3) -> dict[str, Any]:
        """BFS traverse to find all affected services."""
        with self.driver.session() as session:
            # Downstream: what depends on this service (will break if it goes down)
            downstream = session.run(
                f"MATCH (s:Service {{name: $name}})<-[*1..{depth}]-(d:Service) "
                "RETURN DISTINCT d.name AS name, d.tier AS tier, d.team AS team",
                name=service_name,
            ).data()

            # Upstream: what this service depends on
            upstream = session.run(
                f"MATCH (s:Service {{name: $name}})-[*1..{depth}]->(u:Service) "
                "RETURN DISTINCT u.name AS name, u.tier AS tier, u.team AS team",
                name=service_name,
            ).data()

            return {
                "service": service_name,
                "downstream_affected": downstream,
                "upstream_dependencies": upstream,
                "total_blast_radius": len(downstream) + 1,
            }

    def get_service_info(self, service_name: str) -> dict | None:
        with self.driver.session() as session:
            result = session.run(
                "MATCH (s:Service {name: $name}) RETURN s",
                name=service_name,
            ).data()
            return dict(result[0]["s"]) if result else None

    def get_dependency_path(self, from_svc: str, to_svc: str) -> list[dict]:
        with self.driver.session() as session:
            return session.run(
                "MATCH p=shortestPath((a:Service {name: $from_s})-[*]-(b:Service {name: $to_s})) "
                "RETURN [n IN nodes(p) | n.name] AS path, length(p) AS hops",
                from_s=from_svc, to_s=to_svc,
            ).data()

    def store_causal_chain(self, incident_id: str, causal_links: list[CausalLink]):
        with self.driver.session() as session:
            for link in causal_links:
                session.run(
                    "MERGE (a:Event {name: $src}) "
                    "MERGE (b:Event {name: $tgt}) "
                    "CREATE (a)-[:CAUSED_BY {incident: $inc, confidence: $conf, evidence: $ev}]->(b)",
                    src=link.source_event, tgt=link.target_event,
                    inc=incident_id, conf=link.confidence, ev=link.evidence,
                )
        log.info("causal_chain_stored", incident=incident_id, links=len(causal_links))

    def get_graph_stats(self) -> dict:
        with self.driver.session() as session:
            nodes = session.run("MATCH (n) RETURN count(n) AS count").single()["count"]
            rels = session.run("MATCH ()-[r]->() RETURN count(r) AS count").single()["count"]
            return {"nodes": nodes, "relationships": rels}

    def close(self):
        self.driver.close()
