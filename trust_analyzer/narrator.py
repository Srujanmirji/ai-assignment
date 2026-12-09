"""Conversational layer over a scan report. No LLM and no API key needed."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .scanner import Report

STATUS_GLYPH = {"pass": "PASS", "partial": "PARTIAL", "fail": "FAIL", "unavailable": "N/A"}

INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("redirects", ("redirect", "redirection", "bounce", "hop")),
    ("reputation", ("reputation", "blocklist", "blacklist", "malware", "phishing", "spam", "domain age", "how old")),
    ("headers", ("header", "hsts", "csp", "content-security", "x-frame")),
    ("trackers", ("tracker", "tracking", "cookie", "third-party", "privacy risk")),
    ("policies", ("privacy", "terms", "policy", "policies", "legal")),
    ("contact", ("contact", "email", "phone", "address", "reach them", "who runs")),
    ("pages", ("crawl", "crawled", "sub-page", "subpage", "which pages", "about page")),
    ("evidence", ("evidence", "proof", "how do you know", "based on", "source")),
    ("identity", ("title", "description", "identity", "brand", "impersonat", "whois", "owner")),
    ("issues", ("issue", "problem", "wrong", "fix", "improve", "recommend")),
    ("explain", ("why", "explain", "score", "grade", "how did", "breakdown")),
    ("verdict", ("safe", "trust", "legit", "scam", "buy", "shop", "use it", "sign up", "worried")),
)


@dataclass
class Reply:
    text: str
    intent: str = "chat"


def _fmt(finding) -> str:
    return f"{finding.label} ({STATUS_GLYPH[finding.status]}) — {finding.evidence}"


class ChatSession:
    def __init__(self) -> None:
        self.report: Report | None = None

    # -- entry point -------------------------------------------------------
    def handle(self, message: str) -> Reply | None:
        """Answer from the last scan, or return None when the text is a URL to scan."""
        text = (message or "").strip()
        if not text:
            return Reply("Send a domain such as `example.com` and I will scan it.")
        lower = text.lower()

        if lower in {"help", "?", "what can you do", "commands"}:
            return Reply(
                "I scan a website and explain its trust signals.\n"
                "Send a domain to scan it, then ask: `why the score`, `issues`, `headers`, "
                "`trackers`, `redirects`, `reputation`, `contact`, `policies`, or `is it safe?`"
            )
        if self.report is None:
            if _looks_like_url(text):
                return None
            return Reply("I have not scanned anything yet. Send a domain like `example.com` and I will start.")

        intent = next((name for name, keys in INTENTS if any(k in lower for k in keys)), None)
        if intent is None and _looks_like_url(text):
            return None
        if intent is None:
            if any(k in lower for k in ("hi", "hello", "hey", "thanks", "thank you")):
                return Reply(f"Ready. Current report: {self.report.domain} scored {self.report.score}/100. Ask me anything about it.")
            return Reply(
                f"I can explain the scan of {self.report.domain}. Try `why the score`, `issues`, "
                "`redirects`, `reputation`, or `is it safe?`"
            )
        return Reply(getattr(self, f"_answer_{intent}")(), intent)

    # -- formatting --------------------------------------------------------
    def format_scan(self, report: Report) -> str:
        self.report = report
        headline = {
            "A": "Strong trust signals across the board.",
            "B": "Solid, with a few gaps worth knowing about.",
            "C": "Mixed signals. Verify who is behind it before sharing anything sensitive.",
            "D": "Weak trust signals. Treat with caution.",
            "F": "Little to no verifiable trust. Be cautious.",
        }[report.grade]
        unavailable = sum(1 for f in report.findings if f.status == "unavailable")
        lines = [
            f"Scan of {report.final_url} — {report.score}/100 (grade {report.grade}). {headline}",
            f"Confidence: {report.confidence}; {len(report.findings) - unavailable}/{len(report.findings)} checks produced a verified result.",
        ]
        strongest = sorted((f for f in report.findings if f.status == "pass"), key=lambda f: -f.max_points)[:3]
        weakest = sorted((f for f in report.findings if f.status in {"fail", "partial"}),
                         key=lambda f: -(f.max_points - f.points))[:4]
        if strongest:
            lines.append("Working in its favour: " + "; ".join(f.label for f in strongest) + ".")
        if weakest:
            lines.append("Counting against it: " + "; ".join(f.label for f in weakest) + ".")
        if unavailable:
            lines.append(f"{unavailable} check(s) could not run; they are excluded from the score.")
        lines.append("Ask `why the score`, `issues`, `redirects`, `reputation`, or `is it safe?`")
        return "\n".join(lines)

    # -- answers -----------------------------------------------------------
    def _answer_explain(self) -> str:
        report = self.report
        assert report is not None
        earned = sum(f.points for f in report.findings)
        available = sum(f.max_points for f in report.findings if f.status != "unavailable")
        scored = sum(f.points for f in report.findings if f.status != "unavailable")
        lines = [
            (
                f"{report.score}/100 comes from {scored:g} of {available:g} available points "
                f"(unavailable checks are excluded)."
            )
        ]
        losses = sorted((f for f in report.findings if f.status in {"fail", "partial"}),
                        key=lambda f: -(f.max_points - f.points))[:5]
        for f in losses:
            lines.append(f"- {f.label}: {f.points:g}/{f.max_points:g} — {f.evidence}")
        if not losses:
            lines.append(f"Every check that could run passed ({earned:g} points).")
        return "\n".join(lines)

    def _answer_issues(self) -> str:
        report = self.report
        assert report is not None
        bad = [f for f in report.findings if f.status in {"fail", "partial"}]
        if not bad:
            return "No failed or partial checks in this scan."
        lines = [f"{len(bad)} finding(s) to look at:"]
        for f in sorted(bad, key=lambda f: -(f.max_points - f.points)):
            line = f"- {_fmt(f)}"
            if f.recommendation:
                line += f" Fix: {f.recommendation}"
            lines.append(line)
        return "\n".join(lines)

    def _answer_headers(self) -> str:
        rows = [f for f in self.report.findings if f.category == "headers"]  # type: ignore[union-attr]
        return "Security headers (12 of 100 points):\n" + "\n".join(f"- {_fmt(f)}" for f in rows)

    def _answer_trackers(self) -> str:
        report = self.report
        assert report is not None
        rows = [f for f in report.findings if f.category == "privacy"]
        vendors = report.meta.get("trackers", [])
        extra = f"\nVendors seen: {', '.join(vendors)}." if vendors else ""
        return "\n".join(f"- {_fmt(f)}" for f in rows) + extra

    def _answer_redirects(self) -> str:
        report = self.report
        assert report is not None
        if not report.redirects:
            chain = f"No redirects: {report.final_url} answered directly."
        else:
            chain = " -> ".join(f"{h['url']} [{h['status']}]" for h in report.redirects) + f" -> {report.final_url}"
        rows = [f for f in report.findings if f.category == "redirects"]
        return chain + "\n" + "\n".join(f"- {_fmt(f)}" for f in rows)

    def _answer_reputation(self) -> str:
        report = self.report
        assert report is not None
        rows = [f for f in report.findings if f.category == "reputation"]
        lines = [f"Reputation sources for {report.domain} (DNS and RDAP only, no API keys):"]
        lines += [f"- {_fmt(f)}" for f in rows]
        unavailable = [k for k, v in report.meta.get("reputation", {}).items() if not v.get("available")]
        if unavailable:
            lines.append(f"Unavailable this run: {', '.join(unavailable)} — a source problem, not a verdict on the site.")
        return "\n".join(lines)

    def _answer_policies(self) -> str:
        report = self.report
        assert report is not None
        rows = [f for f in report.findings if f.id in {"privacy-page", "terms-page"}]
        lines = ["Legal pages:"]
        lines += [f"- {_fmt(f)}" for f in rows]
        lines.append(f"Pages crawled beyond the homepage: {len(report.pages)}")
        return "\n".join(lines)

    def _answer_pages(self) -> str:
        report = self.report
        assert report is not None
        if not report.pages:
            return "No sub-page was crawled: the scan could not read the homepage HTML."
        lines = [f"Crawled {len(report.pages)} page(s) beyond the homepage:"]
        for page in report.pages:
            state = page.get("error") or f"HTTP {page.get('status')}"
            via = "linked" if page.get("discovered_via") == "link" else "probed"
            lines.append(f"- {page['kind']}: {page['url']} ({state}, {page.get('chars', 0):,} chars, {via})")
        return "\n".join(lines)

    def _answer_evidence(self) -> str:
        report = self.report
        assert report is not None
        rows = sorted(report.findings, key=lambda f: -(f.max_points - f.points))[:6]
        lines = [f"Evidence behind {report.domain}'s {report.score}/100:"]
        for f in rows:
            lines.append(f"- {f.label} ({STATUS_GLYPH[f.status]}, {f.points:g}/{f.max_points:g}): {f.evidence}")
        return "\n".join(lines)

    def _answer_contact(self) -> str:
        report = self.report
        assert report is not None
        contact = report.meta.get("contact", {})
        rows = [f for f in report.findings if f.id in {"contact-details", "email-domain", "about-page"}]
        lines = ["Who is behind the site:"]
        if contact.get("emails"):
            lines.append(f"- Emails: {', '.join(contact['emails'])}")
        if contact.get("phones"):
            lines.append(f"- Phones: {', '.join(contact['phones'])}")
        if contact.get("addresses"):
            lines.append(f"- Address: {contact['addresses'][0]}")
        if not any(contact.get(k) for k in ("emails", "phones", "addresses")):
            lines.append("- No contact details were found on the pages scanned.")
        lines += [f"- {_fmt(f)}" for f in rows]
        return "\n".join(lines)

    def _answer_identity(self) -> str:
        report = self.report
        assert report is not None
        rows = [f for f in report.findings if f.category == "identity"]
        flagged = [f for f in report.findings if f.id == "impersonation"]
        return "\n".join(["Identity:"] + [f"- {_fmt(f)}" for f in rows + flagged])

    def _answer_verdict(self) -> str:
        report = self.report
        assert report is not None
        listed = [f.label for f in report.findings if f.id.startswith("blocklist") and f.status == "fail"]
        if listed:
            return (f"Do not use {report.domain}. It is currently listed by {', '.join(listed)}. "
                    f"Score {report.score}/100, grade {report.grade}.")
        if report.score >= 80:
            take = "Transport, policy and reputation checks mostly pass; normal caution still applies to payments."
        elif report.score >= 65:
            take = "It looks legitimate but leaves gaps. Check the contact page and privacy policy before entering personal data."
        elif report.score >= 50:
            take = "Several important signals are missing or failing. Avoid entering credentials or payment details."
        else:
            take = "Too little could be verified. Treat the site as unsafe until you confirm the operator independently."
        concerns = sorted((f for f in report.findings if f.status in {"fail", "partial"}),
                          key=lambda f: -(f.max_points - f.points))[:4]
        return (f"{report.domain}: {report.score}/100 (grade {report.grade}, {report.confidence} confidence). {take}\n"
                + ("Biggest concerns: " + ", ".join(f.label for f in concerns) + "." if concerns else ""))


def _looks_like_url(text: str) -> bool:
    if re.search(r"https?://", text, re.IGNORECASE):
        return True
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}(/\S*)?", text.strip().lower()))
