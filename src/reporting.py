"""Incident report formatter using Rich for beautiful console output."""

from __future__ import annotations

import json
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree
from rich import box

from src.models import PipelineState

console = Console(width=100)

SEV_STYLE = {
    "critical": "[bold white on red]",
    "high": "[bold white on dark_orange]",
    "medium": "[bold black on yellow]",
    "low": "[bold black on green]",
}

SEV_EMOJI = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}
RISK_EMOJI = {"low": "🟢", "medium": "🟡", "high": "🔴"}


def print_banner():
    console.print(Panel.fit(
        "[bold cyan]LLM-Powered AIOps Pipeline[/]\n"
        "[dim]Multi-Agent Root Cause Analysis Demo[/]\n"
        "[dim]LangGraph · AWS Bedrock · OpenSearch · Neo4j[/]",
        border_style="cyan",
        padding=(1, 4),
    ))


def print_scenario_header(name: str, description: str):
    console.print()
    console.rule(f"[bold cyan]SCENARIO: {name}[/]", style="cyan")
    console.print(f"  [dim]{description}[/]")
    console.print()


def print_step(node: str, elapsed: float, state: PipelineState):
    """Print a pipeline step result."""
    console.print(f"  [bold green]✓[/] [bold]{node}[/] [dim]({elapsed:.1f}s)[/]")

    if node == "triage" and state.triage:
        t = state.triage
        sev = t.severity.value
        console.print(f"    Severity:    {SEV_EMOJI.get(sev, '⚪')} {sev.upper()}")
        console.print(f"    Domain:      {t.domain.value}")
        console.print(f"    Blast:       {t.blast_radius[:80]}")
        console.print(f"    Confidence:  {t.confidence:.0%}")
        console.print(f"    Summary:     [dim]{t.summary[:90]}...[/]")

    elif "agent" in node and state.specialist_findings:
        f = state.specialist_findings[-1]
        console.print(f"    Findings:    {len(f.findings)} items")
        console.print(f"    Suspects:    {', '.join(f.suspected_components)}")
        console.print(f"    Confidence:  {f.confidence:.0%}")

    elif node == "rca" and state.root_cause_analysis:
        r = state.root_cause_analysis
        console.print(f"    Root Cause:  [bold]{r.root_cause[:90]}[/]")
        console.print(f"    Chain:       {len(r.causal_chain)} links")
        console.print(f"    Confidence:  {r.confidence:.0%}")

    elif node == "remediation" and state.remediation_plan:
        p = state.remediation_plan
        console.print(f"    Actions:     {len(p.actions)}")
        console.print(f"    Auto-exec:   {len(p.auto_executable)}")
        console.print(f"    Approval:    {len(p.requires_human_approval)}")
        console.print(f"    Est. Time:   {p.estimated_resolution_time}")


def print_full_report(state: PipelineState):
    """Print the complete incident report."""
    console.print()
    console.rule("[bold white]INCIDENT REPORT[/]", style="white")

    # ── Triage ──
    if state.triage:
        t = state.triage
        sev = t.severity.value

        triage_table = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
        triage_table.add_column("Field", style="bold", width=16)
        triage_table.add_column("Value")
        triage_table.add_row("Incident ID", t.incident_id)
        triage_table.add_row("Severity", f"{SEV_EMOJI.get(sev)} {sev.upper()}")
        triage_table.add_row("Domain", t.domain.value)
        triage_table.add_row("Blast Radius", t.blast_radius)
        triage_table.add_row("Confidence", f"{t.confidence:.0%}")
        triage_table.add_row("Escalation", "YES ⚠️" if t.escalation_required else "No")
        triage_table.add_row("Summary", t.summary)
        triage_table.add_row("Reasoning", t.routing_reasoning)

        console.print(Panel(triage_table, title="[bold]📋 TRIAGE[/]", border_style="blue"))

    # ── Specialist Findings ──
    if state.specialist_findings:
        for i, f in enumerate(state.specialist_findings, 1):
            tree = Tree(f"[bold]{f.agent_name}[/] (confidence: {f.confidence:.0%})")
            findings_branch = tree.add("[bold]Findings[/]")
            for item in f.findings:
                findings_branch.add(f"[dim]•[/] {item}")
            tree.add(f"[bold]Suspects:[/] {', '.join(f.suspected_components)}")
            if f.recommended_next_steps:
                next_branch = tree.add("[bold]Next Steps[/]")
                for step in f.recommended_next_steps[:3]:
                    next_branch.add(f"[dim]•[/] {step}")
            console.print(Panel(tree, title=f"[bold]🔍 SPECIALIST {i}[/]", border_style="yellow"))

    # ── Root Cause Analysis ──
    if state.root_cause_analysis:
        r = state.root_cause_analysis
        rca_text = Text()
        rca_text.append("Root Cause: ", style="bold")
        rca_text.append(r.root_cause + "\n\n")

        rca_text.append("Causal Chain:\n", style="bold")
        for j, link in enumerate(r.causal_chain):
            prefix = "  " if j == 0 else "    ──▶ "
            rca_text.append(f"{prefix}{link.source_event}\n", style="cyan")
            if j < len(r.causal_chain) - 1 or link.target_event:
                rca_text.append(f"    ──[{link.relationship}]──▶\n", style="dim")
                rca_text.append(f"    {link.target_event}\n", style="cyan")
            rca_text.append(f"    [evidence: {link.evidence[:70]}]\n", style="dim")

        if r.contributing_factors:
            rca_text.append("\nContributing Factors:\n", style="bold")
            for factor in r.contributing_factors:
                rca_text.append(f"  • {factor}\n")

        if r.runbook_references:
            rca_text.append(f"\nRunbook Refs: {', '.join(r.runbook_references)}\n", style="dim")

        rca_text.append(f"\nConfidence: {r.confidence:.0%}", style="bold")

        console.print(Panel(rca_text, title="[bold]🎯 ROOT CAUSE ANALYSIS[/]", border_style="red"))

    # ── Remediation Plan ──
    if state.remediation_plan:
        p = state.remediation_plan
        rem_table = Table(box=box.ROUNDED, show_lines=True)
        rem_table.add_column("Risk", width=6, justify="center")
        rem_table.add_column("Action", width=35)
        rem_table.add_column("Target", width=18)
        rem_table.add_column("Command", width=30)
        rem_table.add_column("Mode", width=12)

        for action in p.actions:
            risk = action.risk_level.value
            mode = "[bold red]APPROVAL[/]" if action.requires_approval else "[green]AUTO[/]"
            rem_table.add_row(
                RISK_EMOJI.get(risk, "⚪"),
                action.description[:35],
                action.target_system,
                action.command[:30] if action.command else "—",
                mode,
            )

        console.print(Panel(rem_table, title="[bold]🔧 REMEDIATION PLAN[/]",
                            subtitle=f"Est: {p.estimated_resolution_time} | Notify: {', '.join(p.notification_channels)}",
                            border_style="green"))

    # ── Audit Trail ──
    audit_table = Table(box=box.SIMPLE, show_header=True)
    audit_table.add_column("Time", width=20, style="dim")
    audit_table.add_column("Agent", width=22)
    audit_table.add_column("Action", width=10)
    audit_table.add_column("Details", width=44)

    for entry in state.execution_log:
        audit_table.add_row(
            entry["timestamp"][:19],
            entry["agent"],
            entry["action"],
            entry["details"][:44],
        )

    console.print(Panel(audit_table, title="[bold]📝 AUDIT TRAIL[/]", border_style="dim"))


def save_json_report(state: PipelineState, filepath: str):
    """Save the full pipeline state as JSON."""
    Path(filepath).parent.mkdir(parents=True, exist_ok=True)
    Path(filepath).write_text(state.model_dump_json(indent=2))
    console.print(f"  [dim]📦 JSON report saved: {filepath}[/]")
