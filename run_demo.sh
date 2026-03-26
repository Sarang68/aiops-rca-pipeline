#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════
# AIOps Demo — One-Command Launcher
# ═══════════════════════════════════════════════════════════════════════
set -euo pipefail

BOLD="\033[1m"
GREEN="\033[32m"
CYAN="\033[36m"
YELLOW="\033[33m"
RED="\033[31m"
RESET="\033[0m"

echo ""
echo -e "${CYAN}${BOLD}╔══════════════════════════════════════════════════════════════╗${RESET}"
echo -e "${CYAN}${BOLD}║  LLM-Powered AIOps — Root Cause Analysis Demo              ║${RESET}"
echo -e "${CYAN}${BOLD}║  LangGraph · AWS Bedrock · OpenSearch · Neo4j               ║${RESET}"
echo -e "${CYAN}${BOLD}╚══════════════════════════════════════════════════════════════╝${RESET}"
echo ""

# ── Check prerequisites ──
echo -e "${BOLD}[1/5] Checking prerequisites...${RESET}"

if ! command -v docker &> /dev/null; then
    echo -e "${RED}ERROR: Docker is not installed.${RESET}"
    exit 1
fi
echo -e "  ${GREEN}✓${RESET} Docker found"

if ! command -v docker compose &> /dev/null && ! docker compose version &> /dev/null; then
    echo -e "${RED}ERROR: Docker Compose is not available.${RESET}"
    exit 1
fi
echo -e "  ${GREEN}✓${RESET} Docker Compose found"

# ── Check .env ──
echo ""
echo -e "${BOLD}[2/5] Checking configuration...${RESET}"

if [ ! -f .env ]; then
    if [ -f .env.example ]; then
        echo -e "  ${YELLOW}⚠${RESET}  No .env file found. Copying from .env.example..."
        cp .env.example .env
        echo -e "  ${YELLOW}⚠${RESET}  Please edit .env with your AWS credentials, then re-run."
        echo ""
        echo -e "     ${BOLD}vi .env${RESET}  (or your preferred editor)"
        echo ""
        exit 1
    else
        echo -e "${RED}ERROR: No .env or .env.example found.${RESET}"
        exit 1
    fi
fi
echo -e "  ${GREEN}✓${RESET} .env file found"

# Validate critical vars
if grep -q "your-access-key-here" .env 2>/dev/null; then
    echo -e "  ${YELLOW}⚠${RESET}  AWS credentials not set in .env"
    echo -e "     Edit .env and add your AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY"
    echo ""
    read -p "  Continue anyway? (pipeline will fail on Bedrock calls) [y/N]: " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 1
    fi
fi

# ── Start infrastructure ──
echo ""
echo -e "${BOLD}[3/5] Starting infrastructure (OpenSearch + Neo4j)...${RESET}"
echo -e "  This may take 1-2 minutes on first run (downloading images)."
echo ""

docker compose up -d opensearch neo4j

echo ""
echo -e "  Waiting for services to be healthy..."

# Wait for OpenSearch
echo -n "  OpenSearch: "
for i in $(seq 1 60); do
    if docker compose exec -T opensearch curl -sk https://localhost:9200 \
        -u "admin:${OPENSEARCH_PASSWORD:-MyStr0ng\!Pass#2025}" 2>/dev/null | grep -q "aiops-cluster"; then
        echo -e "${GREEN}ready${RESET}"
        break
    fi
    if [ $i -eq 60 ]; then
        echo -e "${RED}timeout${RESET}"
        echo -e "  ${RED}OpenSearch did not start in time. Check: docker compose logs opensearch${RESET}"
        exit 1
    fi
    echo -n "."
    sleep 3
done

# Wait for Neo4j
echo -n "  Neo4j:      "
for i in $(seq 1 40); do
    if docker compose exec -T neo4j cypher-shell \
        -u neo4j -p "${NEO4J_PASSWORD:-aiops-demo-2025}" \
        "RETURN 1" 2>/dev/null | grep -q "1"; then
        echo -e "${GREEN}ready${RESET}"
        break
    fi
    if [ $i -eq 40 ]; then
        echo -e "${RED}timeout${RESET}"
        echo -e "  ${RED}Neo4j did not start in time. Check: docker compose logs neo4j${RESET}"
        exit 1
    fi
    echo -n "."
    sleep 3
done

# ── Build pipeline container ──
echo ""
echo -e "${BOLD}[4/5] Building pipeline container...${RESET}"
docker compose build aiops-pipeline

# ── Run the demo ──
echo ""
echo -e "${BOLD}[5/5] Running the full AIOps demo...${RESET}"
echo -e "  Running 3 incident scenarios through the pipeline."
echo -e "  Each scenario: Triage → Specialist → RCA → Remediation"
echo ""

mkdir -p output

docker compose run --rm aiops-pipeline python -m scripts.run_demo

echo ""
echo -e "${GREEN}${BOLD}═══════════════════════════════════════════════════════════${RESET}"
echo -e "${GREEN}${BOLD}  Demo complete! Explore the results:${RESET}"
echo -e "${GREEN}${BOLD}═══════════════════════════════════════════════════════════${RESET}"
echo ""
echo -e "  ${CYAN}Neo4j Browser:${RESET}         http://localhost:7474"
echo -e "  ${CYAN}OpenSearch Dashboards:${RESET} http://localhost:5601"
echo -e "  ${CYAN}JSON Reports:${RESET}          ./output/"
echo ""
echo -e "  ${BOLD}To stop:${RESET}  docker compose down"
echo -e "  ${BOLD}To clean:${RESET} docker compose down -v"
echo ""
