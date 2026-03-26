"""Health check — verify OpenSearch and Neo4j are ready."""

import sys
import time

from rich.console import Console

console = Console()


def check_opensearch() -> bool:
    try:
        from src.opensearch_store import OpenSearchVectorStore
        store = OpenSearchVectorStore()
        store.wait_for_ready(timeout=90)
        console.print("  [green]✓[/] OpenSearch is ready")
        return True
    except Exception as e:
        console.print(f"  [red]✗[/] OpenSearch: {e}")
        return False


def check_neo4j() -> bool:
    try:
        from src.neo4j_store import Neo4jCausalGraph
        graph = Neo4jCausalGraph()
        graph.wait_for_ready(timeout=90)
        graph.close()
        console.print("  [green]✓[/] Neo4j is ready")
        return True
    except Exception as e:
        console.print(f"  [red]✗[/] Neo4j: {e}")
        return False


def check_bedrock() -> bool:
    try:
        from src.bedrock_client import bedrock
        llm = bedrock.get_fast_llm()
        from langchain_core.messages import HumanMessage
        resp = llm.invoke([HumanMessage(content="Reply with exactly: READY")])
        if "READY" in resp.content.upper():
            console.print("  [green]✓[/] AWS Bedrock is ready")
            return True
        console.print(f"  [yellow]⚠[/] Bedrock responded but unexpected: {resp.content[:50]}")
        return True
    except Exception as e:
        console.print(f"  [red]✗[/] Bedrock: {e}")
        return False


def main():
    console.rule("[bold]AIOps Pipeline — Health Check[/]")
    console.print()

    results = []
    results.append(("OpenSearch", check_opensearch()))
    results.append(("Neo4j", check_neo4j()))
    results.append(("Bedrock", check_bedrock()))

    console.print()
    all_ok = all(r[1] for r in results)
    if all_ok:
        console.print("[bold green]All services healthy. Ready to run demo.[/]")
    else:
        failed = [r[0] for r in results if not r[1]]
        console.print(f"[bold red]Failed: {', '.join(failed)}[/]")
        sys.exit(1)


if __name__ == "__main__":
    main()
