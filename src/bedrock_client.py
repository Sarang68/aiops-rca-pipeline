"""AWS Bedrock LLM & Embedding client factory."""

from __future__ import annotations

from typing import Any

import boto3
import structlog
from langchain_aws import ChatBedrockConverse, BedrockEmbeddings

from src.config import config

log = structlog.get_logger()


class BedrockClientFactory:
    """Factory for Bedrock clients with caching and two-tier model support."""

    def __init__(self):
        self._session = boto3.Session(region_name=config.aws_region)
        self._clients: dict[str, Any] = {}
        log.info("bedrock_factory_init", region=config.aws_region)

    def get_llm(
        self,
        model_id: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
    ) -> ChatBedrockConverse:
        model_id = model_id or config.bedrock_model_id
        key = f"llm-{model_id}-{temperature}"
        if key not in self._clients:
            self._clients[key] = ChatBedrockConverse(
                model=model_id,
                region_name=config.aws_region,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            log.info("bedrock_llm_created", model=model_id)
        return self._clients[key]

    def get_fast_llm(self) -> ChatBedrockConverse:
        return self.get_llm(model_id=config.bedrock_haiku_model_id, max_tokens=2048)

    def get_embeddings(self) -> BedrockEmbeddings:
        key = f"emb-{config.embedding_model_id}"
        if key not in self._clients:
            self._clients[key] = BedrockEmbeddings(
                model_id=config.embedding_model_id,
                region_name=config.aws_region,
            )
            log.info("bedrock_embeddings_created", model=config.embedding_model_id)
        return self._clients[key]


# Singleton
bedrock = BedrockClientFactory()
