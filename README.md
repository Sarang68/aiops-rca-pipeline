# 🔧 LLM-Powered AIOps: Automated Root Cause Analysis Pipeline

**Production-Grade Multi-Agent Demo with Docker, LangGraph, AWS Bedrock, OpenSearch & Neo4j**

## Quick Start (3 commands)

```bash
# 1. Clone and configure
cp .env.example .env
# Edit .env with your AWS credentials

# 2. Launch all infrastructure
docker compose up -d

# 3. Run the full demo
docker compose run --rm aiops-pipeline python -m scripts.run_demo
```

## What This Demo Does

Runs 3 realistic incident scenarios end-to-end through the pipeline:

| Scenario | Alert | Expected Root Cause |
|---|---|---|
| DB Connection Pool Exhaustion | payment-api 45% error rate | Connection leak in v2.4.0 deployment |
| Network Latency Spike | API Gateway p99 at 3500ms | us-east-1c AZ degradation |
| Application Memory Leak | inventory-service OOMKilled | Unbounded cache in v4.2.0 |

Each scenario flows through: **Triage → Specialist → RCA → Remediation**

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                   Docker Compose                     │
│                                                      │
│  ┌──────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │  Neo4j   │  │  OpenSearch  │  │  AIOps        │  │
│  │  :7474   │  │  :9200       │  │  Pipeline     │  │
│  │  :7687   │  │  :9600       │  │  (Python)     │  │
│  └──────────┘  └──────────────┘  └───────────────┘  │
│                                                      │
│  All connecting to AWS Bedrock (Claude 3.5 Sonnet)   │
└─────────────────────────────────────────────────────┘
```

## Services

| Service | Port | Purpose |
|---|---|---|
| OpenSearch | 9200 | Vector DB — RAG for runbooks & incidents |
| OpenSearch Dashboards | 5601 | UI to explore indices |
| Neo4j | 7474 (HTTP), 7687 (Bolt) | Graph DB — service dependencies & causal chains |
| AIOps Pipeline | — | LangGraph multi-agent pipeline |

## Project Structure

```
aiops-demo/
├── docker-compose.yml       # Full stack: OpenSearch + Neo4j + Pipeline
├── Dockerfile               # Pipeline container
├── .env.example             # Template for credentials
├── requirements.txt         # Python dependencies
├── src/
│   ├── __init__.py
│   ├── models.py            # Pydantic data models
│   ├── config.py            # Configuration management
│   ├── bedrock_client.py    # AWS Bedrock LLM factory
│   ├── opensearch_store.py  # OpenSearch vector store + RAG
│   ├── neo4j_store.py       # Neo4j graph store
│   ├── rag_assembler.py     # Context assembly for agents
│   ├── agents.py            # All agent implementations
│   ├── graph.py             # LangGraph pipeline definition
│   └── reporting.py         # Incident report formatter
├── scripts/
│   ├── run_demo.py          # Full demo runner (3 scenarios)
│   ├── seed_data.py         # Seed OpenSearch + Neo4j with test data
│   └── health_check.py      # Verify all services are up
├── data/
│   ├── runbooks.json        # 10 operational runbooks
│   ├── incidents.json       # 8 past incidents
│   └── service_graph.json   # 13 services, 18 dependencies
├── tests/
│   └── test_pipeline.py     # Integration tests
└── config/
    └── opensearch.yml       # OpenSearch index mappings
```

## After the Demo

- **Neo4j Browser**: http://localhost:7474 — Visualize the service dependency graph
- **OpenSearch Dashboards**: http://localhost:5601 — Explore runbooks and incidents
- **JSON Reports**: Saved to `./output/` after each pipeline run

## Cleanup

```bash
docker compose down -v  # Removes containers and volumes
```
