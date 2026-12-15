"""Conversational layer over a scan report. No LLM and no API key needed."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

from scanner import CATEGORIES, IMPERSONATION_FINDINGS, Finding, Report

STATUS_GLYPH = {"pass": "PASS", "partial": "PARTIAL", "fail": "FAIL", "unavailable": "N/A"}

# Keys are regex fragments matched on word boundaries, with simple inflections
# (redirect/redirects/redirected, tracker/trackers) allowed by _INFLECTION.
# Order is deliberate, most specific first: a named topic beats the general
# "what is wrong" (issues), which beats "why this score" (explain), which beats
# the overall verdict. So "why did the headers check fail" answers about headers.
INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("redirects", ("redirect", "redirection", "bounce", "hop")),
    ("reputation", ("reputation", "blocklist", "blacklist", "malware", "phishing", "spam", "domain age", "how old")),
    ("headers", ("header", "hsts", "csp", "content-security", "x-frame")),
    ("transport", ("https", "tls", "ssl", "certificate", "encrypt", "encrypted", "secure connection", "padlock")),
    ("trackers", ("tracker", "tracking", "cookie", "third-party", "privacy risk")),
    ("policies", ("privacy", "terms", "policy", "policies", "legal")),
    ("contact", ("contact", "email", "phone", "address", "reach them", "who runs")),
    ("pages", ("crawl", "sub-page", "subpage", "which pages", "about page")),
    ("evidence", ("evidence", "proof", "how do you know", "based on", "source")),
    ("identity", ("title", "description", "identity", "brand", r"impersonat\w*", "whois", "owner")),
    ("issues", ("issue", "problem", "security risk", "wrong", "fix", "improve", r"recommend\w*", r"fail\w*")),
    ("coverage", ("confidence", "coverage", "unavailable", "couldn't check", "could not check", "how many checks", "missing data")),
    ("explain", ("explain", "explanation", "score", "grade", "how did", "breakdown", "calculated")),
    ("verdict", ("safe", "unsafe", "trust", "trustworthy", "legit", "legitimate", "scam", "buy", "shop", "use it", "sign up", "worried")),
)
_INFLECTION = r"(?:s|es|d|ed|ing)?"
_INTENT_RES = tuple(
    (name, re.compile(rf"\b(?:{'|'.join(keys)}){_INFLECTION}\b")) for name, keys in INTENTS
)
_GREETING_RE = re.compile(r"\b(?:hi|hello|hey|thanks|thank you)\b")
_HELP = {"help", "commands", "what can you do", "what do you check"}
_URL_RE = re.compile(
    r"https?://\S+|(?<![\w@.-])[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?::\d+)?(?:/\S*)?",
    re.IGNORECASE,
)
_SCAN_REQUEST_RE = re.compile(
    r"(?:(?:please\s+)?(?:(?:can|could|would) you\s+)?(?:re-?scan|scan|check|analy[sz]e|try)"
    r"(?:\s+(?:for me|please))?)?"
)
_SITE_QUESTION_RE = re.compile(
    r"(?:is\s+(?:it|this site\s+)?\s*(?:safe|trustworthy|legit(?:imate)?|a scam)(?:\s+to\s+(?:use|buy from|shop on))?"
    r"|can i trust|should i trust)"
)
_FOLLOW_UP = re.compile(
    r"(?:why|how so|what does (?:that|this|it) mean|is (?:that|this|it) (?:bad|dangerous|a problem)"
    r"|(?:can you )?explain (?:that|this|it)(?: more| simply| in plain english)?"
    r"|(?:how (?:do|can) i )?fix (?:that|this|it)|(?:tell me )?more(?: about (?:that|this|it))?)"
)
_TYPOS = {
    "certifcate": "certificate", "cerificate": "certificate", "confidance": "confidence",
    "heder": "header", "heders": "headers", "haeders": "headers", "phising": "phishing",
    "privcy": "privacy", "rediect": "redirect", "rediects": "redirects", "redirets": "redirects",
    "repurtation": "reputation", "reputaion": "reputation", "scroe": "score",
    "trakers": "trackers", "trustworthly": "trustworthy",
    "unavalable": "unavailable",
}
_TRAILING_PUNCT = "?!.,;:)\"'"
_EMAIL_RE = re.compile(r"\S+@\S+")


@dataclass
class Reply:
    text: str
    intent: str = "chat"
    allow_analysis: bool = False


def _fmt(finding: Finding) -> str:
    return f"{finding.label} ({STATUS_GLYPH[finding.status]}) — {finding.evidence}"


def _address(address: str) -> SplitResult | None:
    try:
        return urlsplit(address if "://" in address else f"//{address}")
    except ValueError:
        return None


def _confirmed_risks(report: Report) -> tuple[list[Finding], list[Finding]]:
    failed = [finding for finding in report.findings if finding.status == "fail"]
    return (
        [finding for finding in failed if finding.id.startswith("blocklist-")],
        [finding for finding in failed if finding.id in IMPERSONATION_FINDINGS],
    )


HISTORY_LIMIT = 12  # turns kept per session; the analyst sends only the most recent ones


class ChatSession:
    def __init__(self) -> None:
        self.report: Report | None = None
        self.history: list[tuple[str, str]] = []
        self._last_topic: str | None = None

    def to_dict(self) -> dict:
        return {"report": self.report.as_dict() if self.report else None,
                "history": [list(turn) for turn in self.history], "topic": self._last_topic}

    @classmethod
    def from_dict(cls, data: dict) -> "ChatSession":
        session = cls()
        session.report = Report.from_dict(data["report"]) if data.get("report") else None
        session.history = [(question, answer) for question, answer in data.get("history", [])]
        session._last_topic = data.get("topic")
        return session

    def set_report(self, report: Report) -> None:
        """A new scan starts a new conversation about it."""
        self.report = report
        self.clear_history()

    def clear_history(self) -> None:
        """Keep the current report and forget conversation context."""
        self.history.clear()
        self._last_topic = None

    def remember(self, question: str, answer: str) -> None:
        self.history = [*self.history, (question, answer)][-HISTORY_LIMIT:]

    # -- entry point -------------------------------------------------------
    def handle(self, message: str) -> Reply | None:
        """Answer from the last scan, or return None when the text is a URL to scan."""
        text = (message or "").strip()
        if not text:
            return Reply("Send a domain such as `example.com` and I will scan it.", "help")
        lower = text.lower()

        if lower.rstrip("?!. ") in _HELP | {""}:
            return Reply(
                "I scan a website and explain its trust signals.\n"
                "Send a domain to scan it, then ask: `why the score`, `issues`, `headers`, "
                "`trackers`, `redirects`, `reputation`, `contact`, `policies`, or `is it safe?`",
                "help",
            )
        addresses = list(_URL_RE.finditer(text))
        if len(addresses) > 1:
            return Reply("I can explain one website at a time. Send one URL to start a scan.", "help")
        if addresses:
            match = addresses[0]
            url = match.group(0).rstrip(_TRAILING_PUNCT)
            # Evaluate the words outside the address, without treating words in paths or hostnames as intents.
            other_words = text[:match.start()] + " " + text[match.end():]
            lower = " ".join(other_words.lower().strip(_TRAILING_PUNCT + " ").split())
            if _SCAN_REQUEST_RE.fullmatch(lower) or (
                _SITE_QUESTION_RE.fullmatch(lower) and not self._is_current_target(url)
            ):
                return None
            if self.report is not None and not self._is_current_target(url):
                return Reply(
                    f"This conversation covers `{self.report.domain}`. Send the other website's URL on its own "
                    "to start a separate scan.", "help",
                )
        if self.report is None:
            return Reply("I have not scanned anything yet. Send a domain like `example.com` and I will start.",
                         allow_analysis=True)

        # An address is a question about contact; "legal@" or "privacy@" inside it is not a topic.
        lower = _EMAIL_RE.sub(" email ", lower)
        normalized = " ".join(lower.replace("’", "'").strip(_TRAILING_PUNCT + " ").split())
        normalized = re.sub(r"\b[a-z]+\b", lambda word: _TYPOS.get(word[0], word[0]), normalized)
        if self._last_topic and _FOLLOW_UP.fullmatch(normalized):
            intent = self._last_topic
        else:
            intent = next((name for name, pattern in _INTENT_RES if pattern.search(normalized)), None)
            if intent is None and normalized == "why":
                intent = "explain"
        if intent is None:
            if _GREETING_RE.search(lower):
                return Reply(
                    f"Ready. Current report: {self.report.domain} scored {self.report.score}/100. "
                    "Ask about the evidence or what affected its score.",
                    allow_analysis=True,
                )
            # No keyword topic: still a question about this scan, so the analyst may answer from the report.
            # The text below is what the user sees when the analyst is unavailable.
            return Reply(
                f"I can explain the scan of {self.report.domain}. Try `why the score`, `issues`, "
                "`redirects`, `reputation`, or `is it safe?`",
                allow_analysis=True,
            )
        self._last_topic = intent
        return Reply(
            getattr(self, f"_answer_{intent}")(),
            intent,
            allow_analysis=self.report.reachable and not any(_confirmed_risks(self.report)),
        )

    def _is_current_target(self, url: str) -> bool:
        target = _address(url)
        if self.report is None or target is None or not target.hostname:
            return False
        host = target.hostname.rstrip(".")
        for address in (self.report.url, self.report.final_url):
            scanned = _address(address)
            if not scanned or not scanned.hostname or scanned.hostname.rstrip(".") != host:
                continue
            if not target.scheme and not target.path and not target.query and target.netloc.lower().rstrip(".") == host:
                return True
            scheme = target.scheme or "https"
            scanned_scheme = scanned.scheme or "https"
            try:
                port = target.port or (443 if scheme == "https" else 80)
                scanned_port = scanned.port or (443 if scanned_scheme == "https" else 80)
            except ValueError:
                return False
            if (
                scheme == scanned_scheme and port == scanned_port
                and (target.path or "/") == (scanned.path or "/")
                and target.query == scanned.query
            ):
                return True
        return False

    # -- formatting --------------------------------------------------------
    def format_scan(self, report: Report) -> str:
        self.set_report(report)
        listed, imitating = _confirmed_risks(report)
        if listed:
            headline = "A reputation source flagged this site. Avoid entering credentials or payment details."
        elif imitating:
            headline = "The scan found signs of brand imitation. Avoid entering credentials."
        elif not report.reachable:
            headline = "The scan could not verify that the site was reachable."
        elif report.confidence == "low":
            headline = "Too few checks returned evidence for a confident assessment."
        else:
            headline = "The score summarizes the checks that ran. It cannot establish that the site is safe."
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
        available = sum(f.max_points for f in report.findings if f.status != "unavailable")
        scored = sum(f.points for f in report.findings if f.status != "unavailable")
        caps = report.meta.get("caps") or []
        if caps:  # lowest first: the first one is the ceiling that set the score
            raw = round(100 * scored / available) if available else 0
            lines = [
                (f"The points give {raw}/100 ({scored:g} of {available:g} available; unavailable checks are "
                 f"excluded), but the score is capped at {caps[0]['limit']}. {caps[0]['reason']}.")
            ]
        else:
            lines = [
                (f"{report.score}/100 comes from {scored:g} of {available:g} available points "
                 f"(unavailable checks are excluded).")
            ]
        losses = sorted((f for f in report.findings if f.status in {"fail", "partial"}),
                        key=lambda f: -(f.max_points - f.points))[:5]
        for f in losses:
            lines.append(f"- {f.label}: {f.points:g}/{f.max_points:g} — {f.evidence}")
        if not available:
            lines.append("No scored checks returned evidence. The report cannot establish whether the site is safe.")
        elif not losses:
            lines.append(f"Every scored check that returned evidence passed ({scored:g} points).")
        return "\n".join(lines)

    def _answer_issues(self) -> str:
        report = self.report
        assert report is not None
        bad = [f for f in report.findings if f.status in {"fail", "partial"}]
        unavailable = sum(f.status == "unavailable" for f in report.findings)
        gap = f" {unavailable} check(s) could not be verified." if unavailable else ""
        if not bad:
            return "No check returned a failed or partial result in this scan." + gap
        lines = [f"{len(bad)} finding(s) to look at:"]
        for f in sorted(bad, key=lambda f: -(f.max_points - f.points)):
            line = f"- {_fmt(f)}"
            if f.recommendation:
                line += f" Fix: {f.recommendation}"
            lines.append(line)
        return "\n".join(lines + ([gap.strip()] if gap else []))

    def _answer_headers(self) -> str:
        report = self.report
        assert report is not None
        rows = [f for f in report.findings if f.category == "headers"]
        heading = (
            f"Security headers (up to {CATEGORIES['headers'][1]} points) tell browsers how to handle the page. "
            "Missing headers weaken specific protections. The scan uses separate checks for malware and phishing."
        )
        return "\n".join([heading, *(f"- {_fmt(f)}" for f in rows)]) if rows else heading + " No header checks were recorded."

    def _answer_transport(self) -> str:
        report = self.report
        assert report is not None
        rows = [f for f in report.findings if f.category == "transport"]
        heading = (
            "HTTPS encrypts the connection. The certificate helps your browser verify which server it reached. "
            "These checks cover the connection and certificate."
        )
        return "\n".join([heading, *(f"- {_fmt(f)}" for f in rows)]) if rows else heading + " No connection checks were recorded."

    def _answer_coverage(self) -> str:
        report = self.report
        assert report is not None
        gaps = [f for f in report.findings if f.status == "unavailable"]
        lines = [
            (f"This scan has {report.confidence} confidence. {len(report.findings) - len(gaps)} of "
             f"{len(report.findings)} checks returned evidence."),
            "Confidence describes evidence coverage. Unavailable checks are excluded from the score calculation.",
        ]
        lines += [f"- {_fmt(f)}" for f in gaps]
        return "\n".join(lines)

    def _answer_trackers(self) -> str:
        report = self.report
        assert report is not None
        rows = [f for f in report.findings if f.category == "privacy"]
        vendors = report.meta.get("trackers", [])
        extra = f"\nVendors seen: {', '.join(vendors)}." if vendors else ""
        return ("\n".join(f"- {_fmt(f)}" for f in rows) + extra) if rows else "No tracker checks were recorded in this report."

    def _answer_redirects(self) -> str:
        report = self.report
        assert report is not None
        if not report.redirects and report.reachable:
            chain = f"No redirects: {report.final_url} answered directly."
        elif not report.redirects:
            chain = "No redirect hops were recorded. The scan could not verify that the site was reachable."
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
            return "No sub-pages were crawled in this scan."
        lines = [f"Crawled {len(report.pages)} page(s) beyond the homepage:"]
        for page in report.pages:
            state = page.get("error") or f"HTTP {page.get('status')}"
            via = "linked" if page.get("discovered_via") == "link" else "probed"
            lines.append(f"- {page['kind']}: {page['url']} ({state}, {page.get('chars', 0):,} chars, {via})")
        return "\n".join(lines)

    def _answer_evidence(self) -> str:
        report = self.report
        assert report is not None
        priority = {"fail": 0, "partial": 1, "unavailable": 2, "pass": 3}
        rows = sorted(report.findings, key=lambda f: (priority[f.status], -(f.max_points - f.points)))[:6]
        lines = [f"Evidence behind {report.domain}'s {report.score}/100:"]
        for f in rows:
            points = f", {f.points:g}/{f.max_points:g}" if f.status != "unavailable" else ""
            lines.append(f"- {f.label} ({STATUS_GLYPH[f.status]}{points}): {f.evidence}")
        return "\n".join(lines)

    def _answer_contact(self) -> str:
        report = self.report
        assert report is not None
        contact = report.meta.get("contact", {})
        rows = [f for f in report.findings if f.id in {"contact-details", "email-domain", "about-page"}]
        lines = ["Contact details published on the scanned pages:"]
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
        flagged = [f for f in report.findings if f.id in IMPERSONATION_FINDINGS]
        return "\n".join(["Identity:"] + [f"- {_fmt(f)}" for f in rows + flagged])

    def _answer_verdict(self) -> str:
        report = self.report
        assert report is not None
        listed, imitating = _confirmed_risks(report)
        if listed:
            return (f"Do not use {report.domain}. At scan time it was flagged by {', '.join(f.label for f in listed)}. "
                    f"Score {report.score}/100, grade {report.grade}.")
        if imitating:
            return (f"Do not enter credentials on {report.domain}: it appears to imitate a brand. "
                    f"{imitating[0].evidence}. Score {report.score}/100, grade {report.grade}.")
        if not report.reachable:
            take = "The scan could not verify that the site was reachable. It cannot assess the site reliably."
        elif report.confidence == "low":
            take = "Too few checks returned evidence for a confident assessment. Verify the operator independently before sharing information."
        elif report.score >= 80:
            take = "The checks that returned evidence mostly passed. A score cannot establish that a site is safe."
        elif report.score >= 65:
            take = "The scan found gaps. Verify who runs the site before entering personal data."
        elif report.score >= 50:
            take = "Several important signals are missing or failing. Avoid entering credentials or payment details."
        else:
            take = "Too little could be verified. Treat the site as unsafe until you confirm the operator independently."
        for cap in (report.meta.get("caps") or [])[:1]:
            take += f" The score is capped at {cap['limit']}: {cap['reason']}."
        concerns = sorted((f for f in report.findings if f.status in {"fail", "partial"}),
                          key=lambda f: -(f.max_points - f.points))[:4]
        return (f"{report.domain}: {report.score}/100 (grade {report.grade}, {report.confidence} confidence). {take}\n"
                + ("Biggest concerns: " + ", ".join(f.label for f in concerns) + "." if concerns else ""))


def extract_url(text: str) -> str | None:
    """Return the first URL or domain mentioned in the text, without trailing punctuation."""
    # ponytail: any dotted token with a letter TLD counts ("node.js" would too); tighten with a TLD list if it misfires.
    match = _URL_RE.search(text or "")
    return match.group(0).rstrip(_TRAILING_PUNCT) if match else None


def find_urls(text: str) -> list[str]:
    """Every URL or domain mentioned in the text, in order, without trailing punctuation."""
    return [match.group(0).rstrip(_TRAILING_PUNCT) for match in _URL_RE.finditer(text or "")]


def _looks_like_url(text: str) -> bool:
    """True when the whole text is a URL or domain."""
    return bool(_URL_RE.fullmatch((text or "").strip()))
