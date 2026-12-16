"""Score a run's findings against the seeded-bug golden set.

A finding matches a bug/intended change when its text contains at least one keyword from every
match group. Metrics:
  bug_recall          seeded bugs found / 10
  critical_recall     critical bugs found / critical bugs
  severity_accuracy   found bugs whose best-matching finding has the golden severity
  false_alarms        findings that flag an intended change (C1-C3) and match no bug
  unmatched           findings matching neither (noise, or a real issue outside the golden set: review)
  precision           findings that match a bug / all findings
"""
from __future__ import annotations

import json
from pathlib import Path

GOLDEN = json.loads((Path(__file__).parent / "seeded_bugs.json").read_text())


def _text(f: dict) -> str:
    return " ".join(str(f.get(k, "")) for k in ("title", "page", "evidence", "expected", "actual")).lower()


def matches(f: dict, rule: list[list[str]]) -> bool:
    t = _text(f)
    return all(any(k in t for k in group) for group in rule)


def score(findings: list[dict]) -> dict:
    bugs, changes = GOLDEN["bugs"], GOLDEN["intended_changes"]
    per_bug, bug_hits = {}, [False] * len(findings)
    for b in bugs:
        hits = [i for i, f in enumerate(findings) if matches(f, b["match"])]
        for i in hits:
            bug_hits[i] = True
        sev = [findings[i].get("severity") for i in hits]
        per_bug[b["id"]] = {"found": bool(hits), "golden_severity": b["severity"], "reported_severity": sev,
                            "severity_ok": b["severity"] in sev, "findings": hits}
    false_alarms = []
    for c in changes:
        for i, f in enumerate(findings):
            if not bug_hits[i] and matches(f, c["match"]):
                false_alarms.append({"change": c["id"], "finding": f.get("title")})
    flagged = {i for i, f in enumerate(findings) for c in changes if not bug_hits[i] and matches(f, c["match"])}
    unmatched = [f.get("title") for i, f in enumerate(findings) if not bug_hits[i] and i not in flagged]
    found = [b for b in bugs if per_bug[b["id"]]["found"]]
    crit = [b for b in bugs if b["severity"] == "critical"]
    n = len(findings)
    return {
        "findings": n,
        "bug_recall": round(len(found) / len(bugs), 3),
        "critical_recall": round(sum(per_bug[b["id"]]["found"] for b in crit) / len(crit), 3),
        "severity_accuracy": round(sum(per_bug[b["id"]]["severity_ok"] for b in found) / len(found), 3) if found else 0.0,
        "false_alarms": len(false_alarms),
        "unmatched": len(unmatched),
        "precision": round(sum(bug_hits) / n, 3) if n else 0.0,
        "missed": [b["id"] for b in bugs if not per_bug[b["id"]]["found"]],
        "false_alarm_detail": false_alarms,
        "unmatched_detail": unmatched,
        "per_bug": per_bug,
    }
