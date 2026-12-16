# AI Test Engineer

**An AI that checks a website update for bugs before it goes live, graded against bugs we hid on purpose.**

Python (stdlib only) · Claude via OpenRouter (tool calling) · Langfuse · n8n · GitHub Actions · GitHub Pages

![tests](https://github.com/simplyfai-tech/ai-test-engineer/actions/workflows/test.yml/badge.svg)

## In plain English

Before a website update goes live, someone has to check that nothing broke. This project gives that job to an AI.

**Think of it like** a spot-the-difference puzzle with an answer key. We built a small online shop twice: the version that is live now, and a new version where we hid 10 bugs on purpose (a wrong cart total, a missing "Place order" button, a broken link...) plus 3 changes that are *supposed* to be there.

**What happens when you run it**
1. The AI opens both versions of the shop and reads the release notes.
2. It clicks around: compares pages, checks prices, links, images and the product data.
3. It writes a report: each bug, where it is and how serious it is, then says whether the update should ship.

**What we measured:** in all 3 scored runs the AI found all 10 bugs and never flagged the 3 intended changes. A plain rule-based checker also found the 10 bugs, but buried them in 36 alerts. One AI run costs 1 to 2 cents.

**Words we use**
- **Release candidate:** the new version waiting to go live.
- **False alarm:** reporting something that was meant to change.
- **Severity:** how bad a bug is (critical, major, minor).

---

**For engineers:** An LLM test engineer that runs the release gate on a web app: it compares a release candidate with the stable build, reads the release notes, decides which differences are defects, and files each one with evidence and severity. It is scored against faults injected on purpose, the way a hardware-in-the-loop bench is.

## Try it in one command

Needs only [Docker](https://docs.docker.com/get-docker/).

```bash
git clone https://github.com/simplyfai-tech/ai-test-engineer && cd ai-test-engineer
docker build -t ai-test-engineer .
docker run --rm -p 8080:8080 ai-test-engineer
```

Open **http://localhost:8080/results/**. The container serves the demo shop, runs the release gate and shows the scorecard: what was found, what was missed, what was flagged by mistake, plus the answer key.

That run uses the rule-based scanner only. To watch the AI agent run the same gate next to it, pass an [OpenRouter](https://openrouter.ai) key at run time (one run costs 1 to 2 cents):

```bash
docker run --rm -p 8080:8080 -e OPENROUTER_API_KEY=sk-or-... ai-test-engineer
```

The key exists only in the running container's environment: it is not baked into the image, not written to disk, and not shown on the results page. The image is 145 MB, stdlib Python only, and runs as a non-root user.

**Live demo shop:** [stable build](https://simplyfai-tech.github.io/ai-test-engineer/stable/) · [release candidate](https://simplyfai-tech.github.io/ai-test-engineer/rc/) · [release notes](https://simplyfai-tech.github.io/ai-test-engineer/rc/RELEASE_NOTES.md)

---

## Why

On a vehicle HIL bench you prove a test system works by **injecting faults** (an open circuit, a dropped CAN frame, an out-of-range signal) and checking it catches every one, without flagging normal behaviour. This project applies that discipline to an AI agent.

The hard part of release testing isn't spotting differences. A diff tool finds those instantly. It's **judgement**: which differences were intended, which are defects, and which defect should stop the release. That judgement is what the agent is for, so that's what the eval measures.

## The test bench

[`site_builder/build_site.py`](site_builder/build_site.py) builds a fictional shop twice from one template:

- **`stable`**: the released, known-good build.
- **`rc`**: the release candidate, with **3 intended changes** documented in its release notes and **10 injected faults** (every one marked `FAULT B0x` in the source).

| ID | Injected fault | Severity |
|---|---|---|
| B01 | Nav "Returns" link → 404 on every page | major |
| B02 | Trail Pack product page says $54, catalog and API say $49 | major |
| B03 | "Place order" button missing from checkout | **critical** |
| B04 | Cart total $112, items add up to $122 | **critical** |
| B05 | Headlamp image 404 | minor |
| B06 | Bottle image has no alt text | minor |
| B07 | Email field lost `type=email required` | major |
| B08 | `api/products.json` is invalid JSON | major |
| B09 | Checkout `<title>` is "TODO" | minor |
| B10 | HTML comment leaks an internal staging payments URL with a key | major |

**Intended changes (must NOT be flagged):** a new product (Camp Mug), free-shipping threshold lowered from $75 to $60, and an About page heading rename.

The golden set with match rules is in [`golden/seeded_bugs.json`](golden/seeded_bugs.json).

## How the agent works

```mermaid
flowchart TB
  C(["Release candidate URL + stable URL"]) --> RN["read_text: RELEASE_NOTES.md<br/>(what is SUPPOSED to change)"]
  RN --> P["Plan: crawl pages, list checks"]
  P --> ACT["Act: call a deterministic tool"]
  ACT --> OBS["Observe: evidence<br/>status codes, diffs, prices, inputs"]
  OBS --> J{"Judge: intended,<br/>harmless or defect?"}
  J -->|defect| RF["report_finding<br/>severity + quoted evidence"]
  J -->|next check| ACT
  RF --> ACT
  OBS --> B{"Budget left?<br/>40 steps · $1.50"}
  B -->|no| STOP["Stop: INCOMPLETE"]
  J -->|all checked| FIN["finish: GO / NO-GO"]
  FIN --> OUT["findings.json · report.md · trace.jsonl"]
  OUT --> N8N["n8n escalation:<br/>GitHub issue per finding,<br/>phone call if critical"]
```

- **The LLM decides, the tools measure.** Seven deterministic tools ([`qa_agent/tools.py`](qa_agent/tools.py)): `crawl`, `fetch_page`, `compare_with_baseline`, `check_links`, `check_accessibility`, `fetch_json`, `read_text`. The model never fetches or parses anything itself, so every finding traces to real tool output.
- **Evidence or it didn't happen.** `report_finding` requires quoted evidence, expected and actual values, and a severity from a fixed rubric.
- **Observable.** Every model call carries an OpenRouter `session_id` and `trace` (step name, model, candidate URL). With OpenRouter Broadcast connected to Langfuse, each run shows up as one session you can replay step by step.
- **Bounded.** A step budget and a cost budget (OpenRouter returns per-call cost); a run that hits a limit ends as `INCOMPLETE`, never a silent GO.
- **Auditable.** Every model thought, tool call and tool result goes to `trace.jsonl`.

## Results

Same golden set, same scorer, run side by side (`python -m evals.run_eval --agent`). The agent ran three times to check it is consistent, not lucky.

| Runner | Bug recall | Critical recall | Severity accuracy | False alarms on intended changes | Noise | Total findings | Cost per run |
|---|---|---|---|---|---|---|---|
| Rule-based scanner (no AI, runs in CI) | 10/10 | 2/2 | n/a (cannot rank) | **7** | **11** | 36 | $0 |
| **Agent, run 1** (Claude Haiku 5.5) | **10/10** | **2/2** | 0.9 | **0** | **0** | 9 | $0.009 |
| **Agent, run 2** | **10/10** | **2/2** | 0.9 | **0** | **0** | 10 | $0.008 |
| **Agent, run 3** | **10/10** | **2/2** | 0.8 | **0** | **0** | 10 | $0.007 |

A diff tool **catches everything and buries it**: 36 findings, half of them noise or intended changes, with no way to tell a cosmetic title from a checkout that can't take an order. The agent finds the same 10 bugs in 9 or 10 findings, leaves all three intended changes alone, and recommends **NO-GO** every time, in 5 to 6 reasoning steps for under a cent on a small model.

Where it slips is severity, and it errs high: runs 2 and 3 rated the product-page price mismatch critical (golden: major), run 3 rated a broken product image major (golden: minor), and run 1 folded the minor "page title is TODO" defect into the critical "checkout can't place an order" finding. Over-ranking is the safer failure for a release gate, but it is still a miss, and the scorer counts it. Per-run findings and scores: [`evals/results/`](evals/results/).

## Observability (Langfuse)

Every model call goes through OpenRouter. With [OpenRouter Broadcast](https://openrouter.ai/docs/guides/features/broadcast) connected to [Langfuse](https://langfuse.com), calls are traced with no tracing SDK in the code: each request carries `session_id`, `user` and a `trace` object, and OpenRouter forwards them. Traces hold full prompts and outputs; everything sent here is public or fictional data.

| Langfuse | Here |
|---|---|
| Session | one release-gate run, `qa-agent-<timestamp>` (also saved as `session_id` in the run summary) |
| Trace | the same run, named `ai-test-engineer release gate` |
| Generation | each reasoning step, `step 1` … `step N`: the tool calls it chose, tokens and cost |
| Metadata | model, candidate URL, `environment=eval` |

Replaying a session shows the agent's plan → act → observe → judge loop step by step, which is the quickest way to see *why* it rated a finding critical. Implementation: `trace_fields()` in [`qa_agent/agent.py`](qa_agent/agent.py); a unit test checks every call is tagged.

## Run it

```bash
python -m unittest discover tests -v            # tools, scorer, agent loop (scripted model), no key needed
python -m evals.run_eval --gate                 # scanner baseline on the golden set
export OPENROUTER_API_KEY=...                   # one key: Claude Haiku 5.5 via OpenRouter (QA_AGENT_MODEL to change)
python -m evals.run_eval --agent                # agent + scanner, scored side by side
python -m qa_agent.agent \
  --candidate https://simplyfai-tech.github.io/ai-test-engineer/rc/ \
  --baseline  https://simplyfai-tech.github.io/ai-test-engineer/stable/ \
  --webhook   https://<your-n8n>/webhook/qa-release-gate   # optional escalation
```

Each run writes `findings.json`, a `report.md` release-gate report, and `trace.jsonl`. Point `--candidate` and `--baseline` at any two builds of your own site.

**n8n escalation** ([`n8n/escalation.workflow.json`](n8n/escalation.workflow.json)): a token-protected webhook receives the agent's findings, opens a labelled GitHub issue per finding, and if anything is critical, phones the release owner once via Twilio. The code node is in [`n8n/split_findings.js`](n8n/split_findings.js); the SDK source was checked with n8n's validator.

## Scoring

[`golden/score.py`](golden/score.py) matches each finding to a seeded bug when its text hits every keyword group of that bug's rule:

- **bug recall / critical recall:** injected faults found
- **severity accuracy:** found bugs reported at the golden severity
- **false alarms:** findings that flag an *intended* change
- **noise:** findings matching nothing, reviewed by hand, since a real defect outside the golden set would land here too

## Repo map

```
site_builder/build_site.py   one template → docs/stable + docs/rc (faults marked FAULT B0x)
docs/                        the built shop, served by GitHub Pages
golden/                      seeded_bugs.json (golden set) + score.py
qa_agent/tools.py            deterministic tools (stdlib HTML parser + urllib)
qa_agent/agent.py            LLM loop: OpenRouter tool calling, budgets, trace, report
qa_agent/scanner.py          rule-based baseline
evals/run_eval.py            serve docs locally, run scanner/agent, score, gate
n8n/                         escalation workflow (JSON + SDK + code)
tests/                       12 tests incl. the agent loop with a scripted model
```

## Roadmap

- Browser tools (Playwright) for JavaScript behaviour: add to cart, submit the form
- Run the agent N times per model and report variance; a release gate must be repeatable
- A second fault set the prompt has never seen, to check the agent isn't tuned to these ten
- The agent's own release gate: fail CI if bug recall drops or false alarms rise after a prompt or model change

## Author

**Sasidhar Hari:** test and validation engineering leader moving agentic AI from proof of concept to production. Ten years building HIL/SIL benches and the release gate every vehicle software release passed through, at Ford, Scout Motors and GM. [LinkedIn](https://www.linkedin.com/in/sasidharhari)

MIT licensed. The shop, its products and its domain are fictional.

## Legal

Independent personal project, not affiliated with or endorsed by OpenRouter, Anthropic or Langfuse; their names are trademarks of their owners. The demo shop, its brand, products and prices are fictional. The `api_key=DEMO-NOT-A-REAL-KEY` string in the release candidate is a deliberately planted fake for the agent to catch.
