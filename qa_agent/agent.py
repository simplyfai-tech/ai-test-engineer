"""AI Test Engineer: an LLM test engineer that runs a release-candidate check on a web app.

Loop: plan -> act (call a deterministic tool) -> observe (tool evidence) -> judge (intended change or
defect?) -> report_finding ... -> finish. Bounded by a step budget and a cost budget; every step is
written to a JSONL trace.

Model calls go through OpenRouter (OpenAI-compatible tool calling). Needs OPENROUTER_API_KEY.

  python -m qa_agent.agent --candidate https://simplyfai-tech.github.io/ai-test-engineer/rc/ \
                           --baseline  https://simplyfai-tech.github.io/ai-test-engineer/stable/
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from pathlib import Path

from qa_agent.report import write_report
from qa_agent.tools import Site

MODEL = os.environ.get("QA_AGENT_MODEL", "anthropic/claude-haiku-5.5")
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"

# Observability: OpenRouter Broadcast forwards these request fields to Langfuse (or any connected tool).
# One run = one session and one trace; each model call is a generation named after its step.
_TRACE: dict = {}


def trace_fields(session_id: str, step: int, candidate: str) -> dict:
    return {"session_id": session_id, "user": "portfolio-evals",
            "trace": {"trace_id": session_id, "trace_name": "ai-test-engineer release gate",
                      "generation_name": f"step {step}", "environment": "eval", "candidate": candidate,
                      "model": MODEL}}

SYSTEM = """You are a senior QA engineer running the release gate for a web shop. A release candidate (RC) is
compared with the stable build already in production. Your job: find every defect the RC introduces, and do NOT
report changes the release notes say are intended.

METHOD
1. read_text("RELEASE_NOTES.md") first. Those changes are intended: never report them as defects.
2. crawl("index.html") to list the pages. Note any page that does not return 200.
3. For every page: compare_with_baseline (what changed?), check_links (broken links and images),
   check_accessibility. Check api/products.json with fetch_json.
4. Verify business logic yourself: prices must agree across catalog, product pages and the API; cart line
   totals, subtotal, shipping and total must add up; checkout must still let a customer place an order and
   validate input as before; page source must not expose internal URLs or keys.
5. For each difference, decide: intended (in the release notes), harmless, or a defect. Report only defects.

REPORTING
- One report_finding per root cause (a broken nav link on every page is ONE finding).
- Evidence must quote tool output (status codes, values, the exact element). Never guess.
- severity: critical = a customer cannot buy, or is charged/shown a wrong amount; major = wrong data, broken
  navigation, security or validation regression, broken API; minor = cosmetic, content or accessibility issues
  that do not block a purchase.
- When every page and the API are checked, call finish with a short release recommendation (GO / NO-GO).
"""

TOOLS = [
    {"name": "read_text", "description": "Read a text/markdown file from the RC, e.g. RELEASE_NOTES.md.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "crawl", "description": "Crawl same-site HTML pages from a start page; returns each page's HTTP status.",
     "parameters": {"type": "object", "properties": {"start": {"type": "string"}}, "required": ["start"]}},
    {"name": "fetch_page", "description": "Structured view of one RC page: title, headings, prices, buttons, inputs, links, images, HTML comments, text.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "compare_with_baseline", "description": "Diff one page between the stable build and the RC, field by field.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "check_links", "description": "Request every link and image on a page; returns broken ones with status codes.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "check_accessibility", "description": "Images without alt, inputs without labels, missing lang/title.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "fetch_json", "description": "Fetch a JSON endpoint; reports whether it parses and the error if not.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "report_finding", "description": "Record one defect with evidence.",
     "parameters": {"type": "object", "properties": {
         "title": {"type": "string"}, "severity": {"type": "string", "enum": ["critical", "major", "minor"]},
         "page": {"type": "string"}, "evidence": {"type": "string", "description": "Quoted tool output"},
         "expected": {"type": "string"}, "actual": {"type": "string"}},
         "required": ["title", "severity", "page", "evidence", "expected", "actual"]}},
    {"name": "finish", "description": "End the run with a release recommendation.",
     "parameters": {"type": "object", "properties": {"recommendation": {"type": "string", "enum": ["GO", "NO-GO"]},
                                                     "summary": {"type": "string"}},
                    "required": ["recommendation", "summary"]}},
]


def _chat(messages: list[dict]) -> dict:
    body = {"model": MODEL, "messages": messages, "temperature": 0, "usage": {"include": True},
            "tools": [{"type": "function", "function": t} for t in TOOLS], **_TRACE}
    req = urllib.request.Request(OPENROUTER, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}", "Content-Type": "application/json",
        "X-Title": "ai-test-engineer"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))
    raise RuntimeError("unreachable")


def run(candidate: str, baseline: str, out_dir: Path, max_steps: int = 40, max_cost_usd: float = 0.50,
        chat=_chat, session_id: str | None = None) -> dict:
    session_id = session_id or f"qa-agent-{time.strftime('%Y%m%d-%H%M%S')}"
    site = Site(candidate, baseline)
    out_dir.mkdir(parents=True, exist_ok=True)
    trace = open(out_dir / "trace.jsonl", "w")
    findings, result, cost, tokens = [], None, 0.0, 0
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Run the release gate. RC: {candidate}  Stable baseline: {baseline}"}]
    dispatch = {"read_text": site.read_text, "crawl": site.crawl, "fetch_page": site.fetch_page,
                "compare_with_baseline": site.compare_with_baseline, "check_links": site.check_links,
                "check_accessibility": site.check_accessibility, "fetch_json": site.fetch_json}
    step = 0
    for step in range(1, max_steps + 1):
        _TRACE.clear()
        _TRACE.update(trace_fields(session_id, step, candidate))
        resp = chat(messages)
        usage = resp.get("usage") or {}
        cost += float(usage.get("cost") or 0)
        tokens += int(usage.get("total_tokens") or 0)
        msg = resp["choices"][0]["message"]
        messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        calls = msg.get("tool_calls") or []
        trace.write(json.dumps({"step": step, "thought": msg.get("content"), "calls": [
            {"name": c["function"]["name"], "args": c["function"]["arguments"]} for c in calls],
            "cost_usd": round(cost, 4)}) + "\n")
        if not calls:
            messages.append({"role": "user", "content": "Continue with tool calls, or call finish if done."})
            continue
        for c in calls:
            name, args = c["function"]["name"], json.loads(c["function"]["arguments"] or "{}")
            if name == "report_finding":
                findings.append({**args, "step": step})
                out = {"recorded": len(findings)}
            elif name == "finish":
                result = args
                out = {"ok": True}
            elif name in dispatch:
                try:
                    out = dispatch[name](**args)
                except Exception as e:  # tool error goes back to the model, run continues
                    out = {"error": str(e)}
            else:
                out = {"error": f"unknown tool {name}"}
            content = json.dumps(out)[:8000]
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": content})
            trace.write(json.dumps({"step": step, "tool": name, "result": json.loads(content) if len(content) < 8000 else content[:2000]}) + "\n")
        if result or cost > max_cost_usd:
            break
    trace.close()
    summary = {
        "candidate": candidate, "baseline": baseline, "model": MODEL,
        "recommendation": (result or {}).get("recommendation", "INCOMPLETE"),
        "summary": (result or {}).get("summary", f"Stopped at step {step} (budget)."),
        "steps": step, "cost_usd": round(cost, 4), "tokens": tokens, "http_requests": site.requests, "session_id": session_id,
        "findings": findings,
    }
    (out_dir / "findings.json").write_text(json.dumps(summary, indent=2))
    write_report(summary, out_dir / "report.md")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--out", default=f"runs/agent-{time.strftime('%Y%m%d-%H%M%S')}")
    ap.add_argument("--webhook", help="n8n escalation webhook URL: POSTs findings.json when done")
    a = ap.parse_args()
    s = run(a.candidate, a.baseline, Path(a.out))
    print(f"{s['recommendation']}: {len(s['findings'])} findings, {s['steps']} steps, ${s['cost_usd']}")
    if a.webhook:
        urllib.request.urlopen(urllib.request.Request(a.webhook, data=json.dumps(s).encode(),
                                                      headers={"Content-Type": "application/json"}), timeout=30)
        print("posted to escalation webhook")
