"""Markdown release-gate report from a run summary (agent or scanner)."""
from __future__ import annotations

from pathlib import Path

ORDER = {"critical": 0, "major": 1, "minor": 2}


def write_report(s: dict, path: Path) -> None:
    f = sorted(s["findings"], key=lambda x: ORDER.get(x.get("severity"), 3))
    counts = {k: sum(1 for x in f if x.get("severity") == k) for k in ORDER}
    lines = [f"# Release gate: {s['recommendation']}", "",
             f"- Candidate: {s['candidate']}", f"- Baseline: {s['baseline']}",
             f"- Findings: {len(f)} ({counts['critical']} critical, {counts['major']} major, {counts['minor']} minor)",
             f"- Steps: {s.get('steps', '-')} | cost: ${s.get('cost_usd', 0)} | HTTP requests: {s.get('http_requests', '-')}",
             "", s.get("summary", ""), "", "| # | Severity | Page | Finding | Expected | Actual |", "|---|---|---|---|---|---|"]
    for i, x in enumerate(f, 1):
        cell = lambda v: str(v or "").replace("|", "\\|").replace("\n", " ")[:160]
        lines.append(f"| {i} | {x.get('severity')} | {cell(x.get('page'))} | {cell(x.get('title'))} | "
                     f"{cell(x.get('expected'))} | {cell(x.get('actual'))} |")
    path.write_text("\n".join(lines) + "\n")
