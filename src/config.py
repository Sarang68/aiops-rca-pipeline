"""Centralized configuration loaded from environment variables."""

from __future__ import annotations
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Config:
    # AWS
    aws_region: str = field(default_factory=lambda: os.getenv("AWS_DEFAULT_REGION", "us-east-1"))
    bedrock_model_id: str = field(default_factory=lambda: os.getenv("BEDROCK_MODEL_ID", "anthropic.claude-3-5-sonnet-20241022-v2:0"))
    bedrock_haiku_model_id: str = field(default_factory=lambda: os.getenv("BEDROCK_HAIKU_MODEL_ID", "anthropic.claude-3-haiku-20240307-v1:0"))
    embedding_model_id: str = field(default_factory=lambda: os.getenv("EMBEDDING_MODEL_ID", "amazon.titan-embed-text-v2:0"))

    # OpenSearch
    opensearch_endpoint: str = field(default_factory=lambda: os.getenv("OPENSEARCH_ENDPOINT", "https://localhost:9200"))
    opensearch_user: str = field(default_factory=lambda: os.getenv("OPENSEARCH_USER", "admin"))
    opensearch_password: str = field(default_factory=lambda: os.getenv("OPENSEARCH_PASSWORD", "MyStr0ng!Pass#2025"))

    # Neo4j
    neo4j_uri: str = field(default_factory=lambda: os.getenv("NEO4J_URI", "bolt://localhost:7687"))
    neo4j_user: str = field(default_factory=lambda: os.getenv("NEO4J_USER", "neo4j"))
    neo4j_password: str = field(default_factory=lambda: os.getenv("NEO4J_PASSWORD", "aiops-demo-2025"))

    # Pipeline
    use_mock_llm: bool = field(default_factory=lambda: os.getenv("USE_MOCK_LLM", "false").lower() == "true")
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    output_dir: str = field(default_factory=lambda: os.getenv("OUTPUT_DIR", "./output"))
    data_dir: str = field(default_factory=lambda: os.getenv("DATA_DIR", "./data"))

    # Vector dimensions
    vector_dim: int = 1024  # Titan Embed V2

    # Index names
    runbook_index: str = "aiops-runbooks"
    incident_index: str = "aiops-incidents"


config = Config()
