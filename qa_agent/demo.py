"""One-command demo: serve the demo shop, run the release gate, show the result in a browser.

  python -m qa_agent.demo                      # scanner only, no key needed
  OPENROUTER_API_KEY=... python -m qa_agent.demo   # scanner + AI agent, side by side

Docker:
  docker run --rm -p 8080:8080 ai-test-engineer
  docker run --rm -p 8080:8080 -e OPENROUTER_API_KEY=sk-or-... ai-test-engineer

Then open http://localhost:8080/results/
"""
from __future__ import annotations

import argparse
import functools
import html
import http.server
import json
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

from golden.score import GOLDEN, score
from qa_agent.scanner import scan

ROOT = Path(__file__).resolve().parent.parent


def serve(site_dir: Path, host: str, port: int) -> http.server.ThreadingHTTPServer:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    srv = http.server.ThreadingHTTPServer((host, port), functools.partial(Quiet, directory=str(site_dir)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def scorecard_row(name: str, run: dict, s: dict) -> str:
    n_bugs, n_crit = len(GOLDEN["bugs"]), sum(b["severity"] == "critical" for b in GOLDEN["bugs"])
    found = round(s["bug_recall"] * n_bugs)
    crit = round(s["critical_recall"] * n_crit)
    sev = "n/a (cannot rank)" if all(f.get("severity") == "unranked" for f in run["findings"]) else _pct(s["severity_accuracy"])
    rec = run.get("recommendation", "n/a")
    cls = {"NO-GO": "bad", "GO": "ok"}.get(rec, "")
    return (f"<tr><td><b>{_e(name)}</b></td><td class='{cls}'>{_e(rec)}</td><td>{found}/{n_bugs}</td><td>{crit}/{n_crit}</td>"
            f"<td>{sev}</td><td class='{'bad' if s['false_alarms'] else 'ok'}'>{s['false_alarms']}</td>"
            f"<td>{s['unmatched']}</td><td>{s['findings']}</td><td>${run.get('cost_usd', 0)}</td></tr>")


def findings_table(run: dict, s: dict) -> str:
    bug_of = {}
    for bid, b in s["per_bug"].items():
        for i in b["findings"]:
            bug_of.setdefault(i, []).append(bid)
    rows = []
    for i, f in enumerate(run["findings"]):
        tag = ", ".join(bug_of.get(i, [])) or ("intended change!" if f.get("title") in s["false_alarm_detail"] else "noise")
        rows.append(f"<tr><td class='sev {_e(f.get('severity'))}'>{_e(f.get('severity'))}</td><td>{_e(f.get('page'))}</td>"
                    f"<td>{_e(f.get('title'))}</td><td class='tag'>{_e(tag)}</td></tr>")
    return ("<table><tr><th>Severity</th><th>Page</th><th>Finding</th><th>Matches</th></tr>" + "".join(rows) + "</table>")


def golden_table(scores: dict[str, dict]) -> str:
    head = "".join(f"<th>{_e(n)}</th>" for n in scores)
    rows = []
    for b in GOLDEN["bugs"]:
        cells = "".join(f"<td class='{'ok' if s['per_bug'][b['id']]['found'] else 'bad'}'>"
                        f"{'found' if s['per_bug'][b['id']]['found'] else 'missed'}</td>" for s in scores.values())
        rows.append(f"<tr><td>{b['id']}</td><td class='sev {b['severity']}'>{b['severity']}</td>"
                    f"<td>{_e(b['description'])}</td>{cells}</tr>")
    return f"<table><tr><th>Bug</th><th>Severity</th><th>What was injected</th>{head}</tr>{''.join(rows)}</table>"


CSS = """body{font-family:system-ui,-apple-system,sans-serif;margin:0;background:#f6f7f4;color:#1d2a24}
header{background:#1f4d3a;color:#fff;padding:18px 28px}header h1{margin:0;font-size:22px}header p{margin:6px 0 0;opacity:.85}
main{max-width:1100px;margin:auto;padding:24px 28px 60px}h2{margin-top:36px}a{color:#1f6f4f}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}th,td{border-bottom:1px solid #e1e5df;padding:8px 10px;text-align:left;vertical-align:top}
th{background:#eef2ec}.ok{color:#1f7a45;font-weight:600}.bad{color:#b3261e;font-weight:600}.tag{color:#55625b;font-size:13px}
.sev{font-weight:600;text-transform:uppercase;font-size:12px}.critical{color:#b3261e}.major{color:#c25e00}.minor{color:#55625b}
.note{background:#fff8e1;border:1px solid #f0dc9a;padding:12px 16px;border-radius:8px}code{background:#eef2ec;padding:1px 5px;border-radius:4px}
.links a{margin-right:18px}details{margin-top:12px}summary{cursor:pointer;font-weight:600}"""


def results_page(runs: dict[str, dict], scores: dict[str, dict], agent_note: str) -> str:
    card = "".join(scorecard_row(n, runs[n], scores[n]) for n in runs)
    sections = ""
    for n in runs:
        open_attr = " open" if n.startswith("AI agent") else ""
        sections += (f"<details{open_attr}><summary>{_e(n)}: {len(runs[n]['findings'])} findings</summary>"
                     f"{findings_table(runs[n], scores[n])}</details>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI Test Engineer: release gate result</title><style>{CSS}</style></head><body>
<header><h1>Release gate: should this release candidate ship?</h1>
<p>An AI test engineer and a rule-based scanner check the same release candidate against the stable build.</p></header>
<main>
<p class="links"><a href="/stable/">Stable shop (in production)</a><a href="/rc/">Release candidate</a>
<a href="/rc/RELEASE_NOTES.md">Release notes (3 intended changes)</a></p>
<p>The release candidate has <b>10 injected bugs</b> and <b>3 intended changes</b>. A good gate finds every bug,
leaves the intended changes alone, and ranks how bad each bug is.</p>
<h2>Scorecard</h2>
<table><tr><th>Runner</th><th>Recommendation</th><th>Bugs found</th><th>Critical found</th><th>Severity correct</th>
<th>False alarms</th><th>Noise</th><th>Total findings</th><th>Cost</th></tr>{card}</table>
{agent_note}
<h2>Findings</h2>{sections}
<h2>The answer key</h2>
<details><summary>Show the 10 injected bugs (spoilers)</summary>{golden_table(scores)}</details>
<p class="tag">Golden set and scorer: <code>golden/</code> in
<a href="https://github.com/simplyfai-tech/ai-test-engineer">github.com/simplyfai-tech/ai-test-engineer</a>.</p>
</main></body></html>"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1", help="bind address (the Docker image uses 0.0.0.0)")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--public-url", default=None, help="URL to print for the browser (default http://localhost:PORT)")
    ap.add_argument("--no-agent", action="store_true", help="scanner only, even if a key is set")
    ap.add_argument("--exit", action="store_true", help="exit after writing the results instead of serving them")
    a = ap.parse_args(argv)

    site = Path(tempfile.mkdtemp(prefix="qa-demo-")) / "site"
    shutil.copytree(ROOT / "docs", site)
    (site / "results").mkdir()
    srv = serve(site, a.host, a.port)
    local = f"http://127.0.0.1:{srv.server_address[1]}"
    public = a.public_url or f"http://localhost:{srv.server_address[1]}"
    cand, base = f"{local}/rc/", f"{local}/stable/"
    print(f"Demo shop running: {public}/stable/ (production) and {public}/rc/ (release candidate)", flush=True)

    runs, scores = {}, {}
    print("Running the rule-based scanner...", flush=True)
    sc = scan(cand, base)
    sc["recommendation"] = "n/a (no judgement)"
    runs["Rule-based scanner (no AI)"], scores["Rule-based scanner (no AI)"] = sc, score(sc["findings"])

    key = os.environ.get("OPENROUTER_API_KEY")
    if key and not a.no_agent:
        from qa_agent.agent import MODEL, run
        session = f"qa-agent-demo-{time.strftime('%Y%m%d-%H%M%S')}"
        print(f"Running the AI agent ({MODEL}); about a minute, 1 to 2 cents...", flush=True)
        ag = run(cand, base, Path(tempfile.mkdtemp(prefix="qa-agent-run-")), session_id=session)
        name = f"AI agent ({MODEL.split('/')[-1]})"
        runs[name], scores[name] = ag, score(ag["findings"])
        note = (f"<p class='tag'>Agent run: {ag['steps']} reasoning steps, {ag.get('tokens', 0)} tokens. "
                f"Trace session <code>{_e(session)}</code> (visible in Langfuse if OpenRouter Broadcast is connected).</p>")
    else:
        note = ("<p class='note'><b>Only the scanner ran.</b> To see the AI agent run the same gate, restart with an "
                "OpenRouter key: <code>docker run --rm -p 8080:8080 -e OPENROUTER_API_KEY=sk-or-... ai-test-engineer</code>. "
                "One run costs 1 to 2 cents on Claude Haiku.</p>")

    (site / "results" / "index.html").write_text(results_page(runs, scores, note))
    (site / "results" / "results.json").write_text(json.dumps(
        {n: {"score": {k: v for k, v in scores[n].items() if k != "per_bug"}, "run": runs[n]} for n in runs}, indent=2))
    for n in runs:
        s = scores[n]
        print(f"  {n}: {round(s['bug_recall'] * 10)}/10 bugs, {s['false_alarms']} false alarms, "
              f"{s['unmatched']} noise, {s['findings']} findings", flush=True)
    print(f"\nResults: {public}/results/", flush=True)
    if a.exit:
        srv.shutdown()
        return 0
    print("Serving. Press Ctrl+C to stop.", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
