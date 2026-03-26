"""OpenSearch vector store for RAG — runbooks, incidents, logs."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Optional

import structlog
from opensearchpy import OpenSearch, RequestsHttpConnection
from tenacity import retry, stop_after_attempt, wait_exponential

from src.config import config

log = structlog.get_logger()


class OpenSearchVectorStore:
    """Production-grade OpenSearch kNN vector store."""

    def __init__(self, embeddings_fn=None):
        self.embeddings_fn = embeddings_fn  # callable: str -> list[float]
        self.client = OpenSearch(
            hosts=[self._parse_host(config.opensearch_endpoint)],
            http_auth=(config.opensearch_user, config.opensearch_password),
            use_ssl=config.opensearch_endpoint.startswith("https"),
            verify_certs=False,  # Self-signed in Docker
            connection_class=RequestsHttpConnection,
            timeout=30,
        )
        log.info("opensearch_init", endpoint=config.opensearch_endpoint[:50])

    @staticmethod
    def _parse_host(endpoint: str) -> dict:
        clean = endpoint.replace("https://", "").replace("http://", "")
        parts = clean.split(":")
        host = parts[0]
        port = int(parts[1]) if len(parts) > 1 else (443 if "https" in endpoint else 9200)
        return {"host": host, "port": port}

    def wait_for_ready(self, timeout: int = 120):
        """Wait for OpenSearch to be ready."""
        start = time.time()
        while time.time() - start < timeout:
            try:
                info = self.client.info()
                log.info("opensearch_ready", cluster=info.get("cluster_name"))
                return True
            except Exception:
                time.sleep(3)
        raise TimeoutError("OpenSearch not ready")

    def create_indices(self):
        """Create indices with kNN mappings from config."""
        mapping_file = Path("config/opensearch.yml")
        if mapping_file.exists():
            mappings = json.loads(mapping_file.read_text())
        else:
            mappings = self._default_mappings()

        for index_name, index_body in mappings.items():
            if not self.client.indices.exists(index=index_name):
                self.client.indices.create(index=index_name, body=index_body)
                log.info("index_created", index=index_name)
            else:
                log.info("index_exists", index=index_name)

    def _default_mappings(self) -> dict:
        base = {
            "settings": {"index": {"knn": True, "number_of_shards": 1, "number_of_replicas": 0}},
            "mappings": {
                "properties": {
                    "embedding": {
                        "type": "knn_vector",
                        "dimension": config.vector_dim,
                        "method": {"name": "hnsw", "space_type": "cosinesimil", "engine": "nmslib",
                                   "parameters": {"ef_construction": 256, "m": 48}},
                    },
                    "content": {"type": "text"},
                    "title": {"type": "text"},
                    "category": {"type": "keyword"},
                    "service": {"type": "keyword"},
                }
            }
        }
        return {config.runbook_index: base, config.incident_index: base}

    def seed_runbooks(self, data_path: str = "data/runbooks.json"):
        """Ingest runbooks with embeddings."""
        docs = json.loads(Path(data_path).read_text())
        for doc in docs:
            self._ingest(config.runbook_index, doc["id"], doc, doc["content"])
        # Force refresh so docs are searchable immediately
        self.client.indices.refresh(index=config.runbook_index)
        log.info("runbooks_seeded", count=len(docs))

    def seed_incidents(self, data_path: str = "data/incidents.json"):
        """Ingest past incidents with embeddings."""
        docs = json.loads(Path(data_path).read_text())
        for doc in docs:
            text = f"{doc['title']} {doc['root_cause']} {doc.get('resolution', '')}"
            self._ingest(config.incident_index, doc["id"], doc, text)
        self.client.indices.refresh(index=config.incident_index)
        log.info("incidents_seeded", count=len(docs))

    def _ingest(self, index: str, doc_id: str, document: dict, text: str):
        """Ingest a single document with its embedding."""
        body = {**document}
        if self.embeddings_fn:
            body["embedding"] = self.embeddings_fn(text)
        self.client.index(index=index, id=doc_id, body=body, refresh=False)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
    def search_similar(
        self, query: str, index: str, k: int = 5, filters: Optional[dict] = None,
    ) -> list[dict]:
        """kNN semantic search. Falls back to keyword search if no embeddings."""
        if self.embeddings_fn:
            return self._knn_search(query, index, k, filters)
        return self._keyword_search(query, index, k)

    def _knn_search(self, query: str, index: str, k: int, filters: Optional[dict]) -> list[dict]:
        query_vector = self.embeddings_fn(query)
        body: dict[str, Any] = {"size": k, "query": {"knn": {"embedding": {"vector": query_vector, "k": k}}}}
        if filters:
            body["query"] = {
                "bool": {
                    "must": [{"knn": {"embedding": {"vector": query_vector, "k": k}}}],
                    "filter": [{"term": {fk: fv}} for fk, fv in filters.items()],
                }
            }
        response = self.client.search(index=index, body=body)
        return [{**h["_source"], "_score": h["_score"]} for h in response["hits"]["hits"]]

    def _keyword_search(self, query: str, index: str, k: int) -> list[dict]:
        """BM25 keyword fallback when embeddings are unavailable."""
        body = {
            "size": k,
            "query": {
                "multi_match": {
                    "query": query,
                    "fields": ["title^3", "content^2", "root_cause^2", "description", "tags"],
                    "type": "best_fields",
                }
            },
        }
        response = self.client.search(index=index, body=body)
        return [{**h["_source"], "_score": h["_score"]} for h in response["hits"]["hits"]]
