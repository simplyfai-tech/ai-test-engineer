"""Deterministic QA tools. The agent decides what to check; these functions do the checking and
return compact, JSON-serialisable evidence. Stdlib only.

Every tool takes paths relative to a site root (e.g. "cart.html"), resolved against the candidate
build, and the baseline build for compare_with_baseline.
"""
from __future__ import annotations

import difflib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

PRICE = re.compile(r"\$\d[\d,]*(?:\.\d{2})?")
UA = {"User-Agent": "ai-test-engineer/1.0"}


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.lang = "", None
        self.headings, self.links, self.images, self.buttons, self.inputs, self.labels, self.comments = [], [], [], [], [], [], []
        self.text, self._tag, self._a, self._btn, self._h = [], None, None, None, None
        self.cells = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self._tag = tag
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "a":
            self._a = {"href": a.get("href", ""), "text": ""}
        elif tag == "img":
            self.images.append({"src": a.get("src", ""), "alt": a.get("alt")})
        elif tag == "button":
            self._btn = ""
        elif tag == "input":
            self.inputs.append({"id": a.get("id"), "name": a.get("name"), "type": a.get("type", "text"),
                                "required": "required" in a})
        elif tag == "label":
            self.labels.append(a.get("for"))
        elif tag in ("h1", "h2", "h3"):
            self._h = ""

    def handle_endtag(self, tag):
        if tag == "a" and self._a is not None:
            self._a["text"] = self._a["text"].strip()
            self.links.append(self._a)
            self._a = None
        elif tag == "button" and self._btn is not None:
            self.buttons.append(self._btn.strip())
            self._btn = None
        elif tag in ("h1", "h2", "h3") and self._h is not None:
            self.headings.append(self._h.strip())
            self._h = None
        self._tag = None

    def handle_data(self, data):
        if self._tag in ("style", "script"):
            return
        if self._tag == "title":
            self.title += data
            return
        if self._a is not None:
            self._a["text"] += data
        if self._btn is not None:
            self._btn += data
        if self._h is not None:
            self._h += data
        if data.strip():
            self.text.append(data.strip())

    def handle_comment(self, data):
        self.comments.append(data.strip())


class Site:
    """Fetches pages from a candidate build and (optionally) a baseline build, with a per-run cache."""

    def __init__(self, candidate_url: str, baseline_url: str | None = None, timeout: int = 15):
        self.candidate = candidate_url.rstrip("/") + "/"
        self.baseline = baseline_url.rstrip("/") + "/" if baseline_url else None
        self.timeout = timeout
        self._cache: dict[str, tuple[int, str]] = {}
        self.requests = 0

    # ---------- plumbing ----------
    def _get(self, url: str) -> tuple[int, str]:
        if url not in self._cache:
            self.requests += 1
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=self.timeout) as r:
                    self._cache[url] = (r.status, r.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as e:
                self._cache[url] = (e.code, "")
            except Exception as e:  # network error
                self._cache[url] = (0, f"ERROR: {e}")
        return self._cache[url]

    def url(self, path: str, base: str | None = None) -> str:
        return urllib.parse.urljoin(base or self.candidate, path.lstrip("/"))

    def rel(self, url: str, base: str | None = None) -> str:
        base = base or self.candidate
        return url[len(base):] if url.startswith(base) else url

    def _parse(self, url: str) -> tuple[int, _Page]:
        status, body = self._get(url)
        p = _Page()
        p.feed(body)
        return status, p

    # ---------- tools ----------
    def fetch_page(self, path: str) -> dict:
        """Structured view of one page: status, title, headings, prices, buttons, inputs, links, images, comments, text."""
        url = self.url(path)
        status, p = self._parse(url)
        text = " ".join(p.text)
        return {
            "path": path, "status": status, "title": p.title.strip(), "lang": p.lang,
            "headings": p.headings,
            "prices": PRICE.findall(text),
            "buttons": p.buttons,
            "inputs": p.inputs,
            "links": [{"text": l["text"], "href": self.rel(urllib.parse.urljoin(url, l["href"]))} for l in p.links],
            "images": [{"src": self.rel(urllib.parse.urljoin(url, i["src"])), "alt": i["alt"]} for i in p.images],
            "html_comments": p.comments,
            "text": text[:1500],
        }

    def crawl(self, start: str = "index.html", max_pages: int = 30) -> dict:
        """Breadth-first crawl of same-site HTML pages from start. Returns each page's status."""
        seen, queue, pages = set(), [start], []
        while queue and len(pages) < max_pages:
            path = queue.pop(0)
            if path in seen:
                continue
            seen.add(path)
            url = self.url(path)
            status, p = self._parse(url)
            pages.append({"path": path, "status": status, "title": p.title.strip()})
            for l in p.links:
                target = urllib.parse.urljoin(url, l["href"]).split("#")[0]
                if target.startswith(self.candidate) and target.endswith(".html"):
                    queue.append(self.rel(target))
        return {"pages": pages, "count": len(pages)}

    def check_links(self, path: str) -> dict:
        """Request every link and image on a page (same site only). Returns the broken ones with status codes."""
        url = self.url(path)
        _, p = self._parse(url)
        targets = [("link", l["text"], l["href"]) for l in p.links] + [("image", i.get("alt") or "", i["src"]) for i in p.images]
        broken, checked = [], 0
        for kind, label, href in targets:
            t = urllib.parse.urljoin(url, href).split("#")[0]
            if not t.startswith(self.candidate):
                continue
            checked += 1
            status, _ = self._get(t)
            if status != 200:
                broken.append({"kind": kind, "label": label, "target": self.rel(t), "status": status})
        return {"path": path, "checked": checked, "broken": broken}

    def check_accessibility(self, path: str) -> dict:
        """Basic WCAG checks: images without alt, inputs without a label, missing lang or title."""
        _, p = self._parse(self.url(path))
        labelled = set(p.labels)
        return {
            "path": path,
            "images_missing_alt": [self.rel(urllib.parse.urljoin(self.url(path), i["src"])) for i in p.images if not i["alt"]],
            "inputs_without_label": [i["id"] or i["name"] for i in p.inputs if i["id"] not in labelled],
            "missing_lang": not p.lang,
            "missing_title": not p.title.strip(),
        }

    def fetch_json(self, path: str) -> dict:
        """Fetch a JSON endpoint and report whether it parses, with the parse error if not."""
        status, body = self._get(self.url(path))
        out = {"path": path, "status": status, "valid_json": False, "preview": body[:600]}
        try:
            out["data"] = json.loads(body)
            out["valid_json"] = True
            out.pop("preview")
        except json.JSONDecodeError as e:
            out["error"] = f"{e.msg} at line {e.lineno} column {e.colno}"
        return out

    def compare_with_baseline(self, path: str) -> dict:
        """Diff one page between the baseline (released) build and the candidate. Lists what changed, field by field."""
        if not self.baseline:
            return {"error": "no baseline configured"}
        old, new = self.fetch_page_at(path, self.baseline), self.fetch_page(path)
        if old["status"] != 200:
            return {"path": path, "new_page": True, "candidate_status": new["status"]}
        changes = {}
        for key in ("status", "title", "lang", "headings", "prices", "buttons", "inputs", "html_comments"):
            if old[key] != new[key]:
                changes[key] = {"baseline": old[key], "candidate": new[key]}
        for key in ("links", "images"):
            o, n = old[key], new[key]
            if o != n:
                changes[key] = {"removed": [x for x in o if x not in n], "added": [x for x in n if x not in o]}
        text_diff = [d for d in difflib.ndiff(old["text"].split(". "), new["text"].split(". ")) if d[:1] in "+-"]
        if text_diff:
            changes["text"] = text_diff[:12]
        return {"path": path, "changed": bool(changes), "changes": changes}

    def fetch_page_at(self, path: str, base: str) -> dict:
        saved = self.candidate
        self.candidate = base
        try:
            return self.fetch_page(path)
        finally:
            self.candidate = saved

    def read_text(self, path: str) -> dict:
        """Read a plain-text or markdown file from the candidate (e.g. RELEASE_NOTES.md)."""
        status, body = self._get(self.url(path))
        return {"path": path, "status": status, "text": body[:4000]}
