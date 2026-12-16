"""Run the scanner and/or the agent against the demo shop and score both on the golden set.

  python -m evals.run_eval                       # serves docs/ locally; scanner only (no key needed)
  OPENROUTER_API_KEY=... python -m evals.run_eval --agent
  python -m evals.run_eval --base https://simplyfai-tech.github.io/ai-test-engineer   # against GitHub Pages
  python -m evals.run_eval --gate                # CI: fail if the scanner baseline regresses

Writes evals/results/<runner>.json with the score and the findings.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import threading
from pathlib import Path

from golden.score import score
from qa_agent.scanner import scan

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "results"


def serve_docs() -> str:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "docs")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def save(name: str, run: dict) -> dict:
    s = score(run["findings"])
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps({"score": s, "run": run}, indent=2))
    head = {k: s[k] for k in ("findings", "bug_recall", "critical_recall", "severity_accuracy", "false_alarms", "unmatched", "precision", "missed")}
    print(f"{name}: {json.dumps(head)}  steps={run.get('steps')} cost=${run.get('cost_usd')}")
    return s


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", help="site root serving stable/ and rc/ (default: serve docs/ locally)")
    ap.add_argument("--agent", action="store_true", help="also run the LLM agent (needs OPENROUTER_API_KEY)")
    ap.add_argument("--gate", action="store_true")
    a = ap.parse_args()
    base = (a.base or serve_docs()).rstrip("/")
    cand, stable = f"{base}/rc/", f"{base}/stable/"
    sc = save("scanner", scan(cand, stable))
    if a.agent:
        from qa_agent.agent import run
        save("agent", run(cand, stable, ROOT / "runs" / "eval-agent"))
    if a.gate:
        th = json.loads((ROOT / "evals" / "thresholds.json").read_text())["scanner"]
        bad = {k: (sc[k], v) for k, v in th.items() if (sc[k] < v if k != "false_alarms" else sc[k] > v)}
        if bad:
            raise SystemExit(f"GATE FAILED: {bad}")
        print("GATE PASSED (scanner baseline unchanged)")
