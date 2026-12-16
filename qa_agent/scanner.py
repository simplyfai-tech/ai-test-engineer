"""Rule-based scanner: the non-AI baseline the agent is measured against.

Same tools as the agent, no judgement: it crawls the RC, reports every broken link/image, every
accessibility gap, invalid JSON, and every difference from the stable build. It cannot read the release
notes, check arithmetic, or rank severity, which is exactly what the eval measures.

  python -m qa_agent.scanner --candidate URL --baseline URL
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from qa_agent.report import write_report
from qa_agent.tools import Site


def scan(candidate: str, baseline: str) -> dict:
    site = Site(candidate, baseline)
    findings, seen = [], set()

    def add(title, page, evidence, expected="", actual=""):
        key = (title, evidence)
        if key not in seen:
            seen.add(key)
            findings.append({"title": title, "severity": "unranked", "page": page, "evidence": evidence,
                             "expected": expected, "actual": actual})

    pages = site.crawl("index.html")["pages"]
    for p in pages:
        path = p["path"]
        if p["status"] != 200:
            add(f"Page returns HTTP {p['status']}: {path}", path, f"status {p['status']}", "200", str(p["status"]))
            continue
        for b in site.check_links(path)["broken"]:
            add(f"Broken {b['kind']} '{b['label']}' -> {b['target']} ({b['status']})", path, json.dumps(b), "200", str(b["status"]))
        a = site.check_accessibility(path)
        for img in a["images_missing_alt"]:
            add(f"Image missing alt text: {img}", path, img, "alt attribute", "none")
        for field in a["inputs_without_label"]:
            add(f"Input without label: {field}", path, field, "label", "none")
        d = site.compare_with_baseline(path)
        if d.get("new_page"):
            add(f"New page not in baseline: {path}", path, "page absent from stable build")
        for key, ch in (d.get("changes") or {}).items():
            if isinstance(ch, list):  # text diff lines
                before = [x[2:] for x in ch if x.startswith("- ")]
                after = [x[2:] for x in ch if x.startswith("+ ")]
            else:
                before, after = ch.get("baseline", ch.get("removed")), ch.get("candidate", ch.get("added"))
            add(f"{key} changed on {path}", path, json.dumps(ch)[:500], json.dumps(before)[:200], json.dumps(after)[:200])
    j = site.fetch_json("api/products.json")
    if not j["valid_json"]:
        add(f"api/products.json is invalid JSON: {j['error']}", "api/products.json", j["error"], "valid JSON", j["error"])
    return {"candidate": candidate, "baseline": baseline, "model": "rule-based scanner", "recommendation": "NO-GO" if findings else "GO",
            "summary": "Every difference and every rule violation is reported; no triage.", "steps": len(pages),
            "cost_usd": 0, "http_requests": site.requests, "findings": findings}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--out", default="runs/scanner")
    a = ap.parse_args()
    s = scan(a.candidate, a.baseline)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "findings.json").write_text(json.dumps(s, indent=2))
    write_report(s, out / "report.md")
    print(f"{len(s['findings'])} findings")
