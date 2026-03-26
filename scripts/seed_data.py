"""Seed OpenSearch and Neo4j with test data."""

import sys
from rich.console import Console

console = Console()


def seed_all():
    console.rule("[bold]Seeding Test Data[/]")
    console.print()

    # ── OpenSearch ──
    console.print("[bold]OpenSearch indices...[/]")
    from src.opensearch_store import OpenSearchVectorStore

    try:
        from src.bedrock_client import bedrock
        emb_client = bedrock.get_embeddings()
        embed_fn = emb_client.embed_query
        console.print("  [green]✓[/] Using Bedrock Titan embeddings")
    except Exception as e:
        embed_fn = None
        console.print(f"  [yellow]⚠[/] Bedrock embeddings unavailable ({e}), using BM25 keyword search fallback")

    store = OpenSearchVectorStore(embeddings_fn=embed_fn)
    store.wait_for_ready()
    store.create_indices()
    console.print("  [green]✓[/] Indices created")

    store.seed_runbooks()
    console.print("  [green]✓[/] 10 runbooks ingested")

    store.seed_incidents()
    console.print("  [green]✓[/] 8 past incidents ingested")

    # ── Neo4j ──
    console.print()
    console.print("[bold]Neo4j graph...[/]")
    from src.neo4j_store import Neo4jCausalGraph

    graph = Neo4jCausalGraph()
    graph.wait_for_ready()
    graph.seed_graph()
    stats = graph.get_graph_stats()
    console.print(f"  [green]✓[/] Graph seeded: {stats['nodes']} nodes, {stats['relationships']} relationships")

    # Quick validation
    blast = graph.get_blast_radius("postgres-primary")
    console.print(f"  [green]✓[/] Blast radius test: postgres-primary → {blast['total_blast_radius']} services affected")
    console.print(f"    Downstream: {[s['name'] for s in blast['downstream_affected']]}")

    graph.close()

    console.print()
    console.print("[bold green]All test data seeded successfully.[/]")


if __name__ == "__main__":
    seed_all()
