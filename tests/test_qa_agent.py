"""Tests: tools against the demo shop, the golden scorer, and the agent loop with a scripted model.
No network or API key needed. Run: python -m unittest discover tests -v"""
import json
import tempfile
import unittest
from pathlib import Path

from evals.run_eval import serve_docs
from golden.score import GOLDEN, matches, score
from qa_agent.agent import run
from qa_agent.scanner import scan
from qa_agent.tools import Site

BASE = serve_docs()
RC, STABLE = f"{BASE}/rc/", f"{BASE}/stable/"


class ToolTests(unittest.TestCase):
    site = Site(RC, STABLE)

    def test_crawl_finds_dead_nav_link(self):
        bad = [p for p in self.site.crawl()["pages"] if p["status"] != 200]
        self.assertEqual(bad, [{"path": "returns-policy.html", "status": 404, "title": ""}])

    def test_check_links_reports_broken_image(self):
        targets = {b["target"] for b in self.site.check_links("index.html")["broken"]}
        self.assertEqual(targets, {"returns-policy.html", "img/headlamp-v2.svg"})

    def test_accessibility_missing_alt(self):
        self.assertEqual(self.site.check_accessibility("index.html")["images_missing_alt"], ["img/bottle.svg"])

    def test_invalid_json_detected(self):
        j = self.site.fetch_json("api/products.json")
        self.assertFalse(j["valid_json"])
        self.assertIn("line", j["error"])

    def test_baseline_diff_on_checkout(self):
        ch = self.site.compare_with_baseline("checkout.html")["changes"]
        self.assertEqual(ch["buttons"], {"baseline": ["Place order"], "candidate": []})
        self.assertEqual(ch["title"]["candidate"], "TODO")
        self.assertIn("staging-payments", ch["html_comments"]["candidate"][0])

    def test_stable_build_is_clean(self):
        s = Site(STABLE, STABLE)
        self.assertTrue(all(p["status"] == 200 for p in s.crawl()["pages"]))
        self.assertTrue(s.fetch_json("api/products.json")["valid_json"])
        self.assertEqual(s.check_links("index.html")["broken"], [])


class ScoreTests(unittest.TestCase):
    def test_every_bug_rule_matches_its_own_description(self):
        for b in GOLDEN["bugs"]:
            f = {"title": b["description"], "page": b["page"]}
            self.assertTrue(matches(f, b["match"]), b["id"])

    def test_intended_change_counts_as_false_alarm(self):
        s = score([{"title": "New product Camp Mug added", "page": "index.html"}])
        self.assertEqual((s["false_alarms"], s["bug_recall"]), (1, 0.0))

    def test_perfect_run(self):
        f = [{"title": b["description"], "page": b["page"], "severity": b["severity"]} for b in GOLDEN["bugs"]]
        s = score(f)
        self.assertEqual((s["bug_recall"], s["severity_accuracy"], s["false_alarms"], s["precision"]), (1.0, 1.0, 0, 1.0))

    def test_scanner_baseline(self):
        s = score(scan(RC, STABLE)["findings"])
        self.assertEqual(s["bug_recall"], 1.0)
        self.assertGreater(s["false_alarms"], 0)  # a diff tool cannot read release notes
        self.assertEqual(s["severity_accuracy"], 0.0)


class AgentLoopTests(unittest.TestCase):
    def test_scripted_model_drives_real_tools(self):
        """The loop executes tool calls, feeds results back, records findings and stops on finish."""
        script = [
            [("read_text", {"path": "RELEASE_NOTES.md"})],
            [("compare_with_baseline", {"path": "checkout.html"})],
            [("report_finding", {"title": "Place order button missing on checkout", "severity": "critical",
                                 "page": "checkout.html", "evidence": "buttons: ['Place order'] -> []",
                                 "expected": "Place order button", "actual": "no button"})],
            [("finish", {"recommendation": "NO-GO", "summary": "Checkout cannot complete an order."})],
        ]
        seen = []

        def fake_chat(messages):
            seen.append(messages[-1])
            calls = script[len(seen) - 1]
            return {"usage": {"cost": 0.001, "total_tokens": 100}, "choices": [{"message": {"role": "assistant", "content": None,
                    "tool_calls": [{"id": f"c{len(seen)}{i}", "type": "function",
                                    "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]}}]}

        with tempfile.TemporaryDirectory() as d:
            s = run(RC, STABLE, Path(d), chat=fake_chat)
            self.assertEqual(s["recommendation"], "NO-GO")
            self.assertEqual(s["steps"], 4)
            self.assertEqual(len(s["findings"]), 1)
            self.assertIn("Camp Mug", seen[1]["content"])          # release notes reached the model
            self.assertIn("Place order", seen[2]["content"])        # diff evidence reached the model
            self.assertTrue((Path(d) / "report.md").read_text().startswith("# Release gate: NO-GO"))
            self.assertEqual(len((Path(d) / "trace.jsonl").read_text().splitlines()), 8)
        self.assertEqual(score(s["findings"])["per_bug"]["B03"]["severity_ok"], True)

    def test_every_model_call_carries_langfuse_session_and_step(self):
        from qa_agent import agent
        seen = []

        def fake_chat(messages):
            seen.append(json.loads(json.dumps(agent._TRACE)))
            name, args = ("crawl", {"start": "index.html"}) if len(seen) == 1 else ("finish", {"recommendation": "GO", "summary": "ok"})
            return {"usage": {}, "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": f"c{len(seen)}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]}
        with tempfile.TemporaryDirectory() as d:
            s = run(RC, STABLE, Path(d), chat=fake_chat, session_id="qa-agent-test")
        self.assertEqual(s["session_id"], "qa-agent-test")
        self.assertEqual([t["session_id"] for t in seen], ["qa-agent-test"] * 2)
        self.assertEqual({t["trace"]["trace_id"] for t in seen}, {"qa-agent-test"})
        self.assertEqual([t["trace"]["generation_name"] for t in seen], ["step 1", "step 2"])

    def test_demo_page_escapes_model_text(self):
        from qa_agent.demo import findings_table
        from golden.score import score
        run = {"findings": [{"severity": "critical", "page": "x.html", "title": "<script>alert(1)</script>"}]}
        page = findings_table(run, score(run["findings"]))
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_budget_stops_runaway_loop(self):
        def looping_chat(messages):
            return {"usage": {"cost": 0.5}, "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "x", "type": "function", "function": {"name": "crawl", "arguments": '{"start": "index.html"}'}}]}}]}
        with tempfile.TemporaryDirectory() as d:
            s = run(RC, STABLE, Path(d), chat=looping_chat, max_cost_usd=1.0)
        self.assertEqual(s["recommendation"], "INCOMPLETE")
        self.assertEqual(s["steps"], 3)


if __name__ == "__main__":
    unittest.main()
