"""Static About, Privacy, Terms and Contact pages.

The app judges other sites by whether they publish these, so it publishes them too. They are
plain server-rendered HTML (the dashboard is a client-side app a crawler cannot read) and must
describe what the code really does: keep PRIVACY in step with app.py, persistence.py and analyst.py.
"""
from __future__ import annotations

from html import escape

REPO = "https://github.com/Srujanmirji/ai-assignment"
ISSUES = f"{REPO}/issues"
UPDATED = "15 December 2026"
NAV = (("about", "About"), ("privacy", "Privacy"), ("terms", "Terms"), ("contact", "Contact"))

STYLE = """
:root{color-scheme:dark;--bg:#0a0a0a;--ink:#f2f2f0;--muted:#a8aaa8;--line:#2a2c2e;--accent:#ff8a4c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:1rem/1.65 system-ui,sans-serif}
header,main,footer{max-width:46rem;margin:0 auto;padding:1.25rem 1.25rem}
header{display:flex;flex-wrap:wrap;gap:.25rem 1.5rem;align-items:center;border-bottom:1px solid var(--line)}
header a:first-child{font-weight:700;margin-right:auto}
a{color:var(--accent);text-underline-offset:3px}a:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
h1{font-size:2rem;line-height:1.2;margin:1.5rem 0 .25rem}h2{font-size:1.25rem;margin:2rem 0 .25rem}
p,li{max-width:62ch}.meta{color:var(--muted);margin:0 0 1.5rem}footer{color:var(--muted);border-top:1px solid var(--line)}
nav a{display:inline-block;padding:.6rem .25rem;min-height:44px}
"""

PAGES: dict[str, tuple[str, str]] = {
    "about": ("About Trust Analyzer", f"""
<p>Trust Analyzer is a free tool that scans a website and explains, with evidence, how far it can be trusted. Paste an address,
read the score, then ask the assistant about anything it found.</p>
<h2>What it checks</h2>
<p>Each scan runs about 25 checks in seven groups: transport security and the TLS certificate, security headers, privacy and
terms pages, contact and company details, trackers, domain reputation (age and public blocklists), and redirects and URL tricks.
Every check shows the evidence it saw, so you can verify the result yourself.</p>
<h2>How to read the score</h2>
<p>The score is computed by fixed rules, not by an AI. A score is a summary of what could be checked: it is not a guarantee that a
site is safe, and checks that could not run are shown as not checked rather than counted as passes.</p>
<h2>The assistant</h2>
<p>The chat assistant explains a scan in plain language and answers follow-up questions. When the AI is switched on it is a language
model reading the scan report; it cannot change the score. See the <a href="/privacy">privacy policy</a> for what is shared.</p>
<h2>Who runs it</h2>
<p>Trust Analyzer is an open-source project maintained by Srujanmirji. The source code is on <a href="{REPO}">GitHub</a>.
To ask a question or report a problem, see the <a href="/contact">contact page</a>.</p>
"""),
    "privacy": ("Privacy policy", """
<p>This policy explains what Trust Analyzer does with data when you use the website at trust-analyzer.vercel.app. We collect no
accounts, no email addresses and no payment details, and we set no cookies.</p>
<h2>What you give us</h2>
<p>The website addresses you scan, the questions you type into the assistant, and any message text you paste into "Check a message".
Pasted text is used only to find its links (up to five, which are then scanned) and is not kept. The scanner requests the public pages of the
website you name (its home page, policy pages and security headers) and looks up public records such as DNS and domain registration.</p>
<h2>What we keep, and for how long</h2>
<ul>
<li><strong>Chat sessions.</strong> The latest scan report and recent chat messages are kept on our server for up to one hour, so
the assistant can answer follow-up questions, then deleted automatically. They are stored in Upstash Redis.</li>
<li><strong>Shared reports.</strong> If you choose "Share link", the scan report (public information about the scanned website) is
stored for 30 days under a random address, and anyone with that address can read it. Nothing about you is stored with it.</li>
<li><strong>Your scan history.</strong> Saved scans live only in your own browser storage (up to 50 scans for 30 days). We cannot
see them. You can clear them in Settings.</li>
<li><strong>Usage limits.</strong> To stop one visitor using up the AI allowance, we count AI answers against your IP address for
a short window (10 minutes to 1 hour, or a day for the overall limits). The count expires on its own and is not linked to anything else.</li>
<li><strong>Operational logs.</strong> Server logs record a request ID, the route, the status code and how long the request took.
We do not write the addresses you scan or your messages to our own logs.</li>
</ul>
<h2>Who else handles data</h2>
<ul>
<li><strong>Groq</strong> (AI answers). When AI answers are on, your question, the recent conversation and the scan report are sent
to Groq to write the reply. Do not paste personal information into the chat.</li>
<li><strong>Vercel</strong> hosts the website and may keep standard request logs, including IP addresses, under its own policy.</li>
<li><strong>Upstash</strong> stores the temporary chat sessions and usage counters described above.</li>
</ul>
<p>We do not sell data, use advertising, or run analytics or trackers on this website.</p>
<h2>Your choices</h2>
<p>You can end a conversation at any time with "Clear conversation", clear saved scans in Settings, or ask us to look into a data
question on the <a href="/contact">contact page</a>. Scanned websites are public pages; the scan does not log in to them.</p>
<h2>Changes</h2>
<p>If this policy changes, the date above changes with it. Read how the service works on the <a href="/about">about page</a>
and the rules for using it in the <a href="/terms">terms of service</a>.</p>
"""),
    "terms": ("Terms of service", """
<p>By using Trust Analyzer you agree to these terms. If you do not agree, please do not use the service.</p>
<h2>What the service is</h2>
<p>Trust Analyzer is a free, informational tool. It checks public signals about a website and explains them. Results are provided
as is, without any warranty, and a scan is a snapshot of one moment.</p>
<h2>No guarantee of safety</h2>
<p>A high score does not mean a website is safe, and a low score does not mean it is a scam. Do not rely on the service alone for
decisions about money, personal data or security. Check the address, use your own judgement and, when in doubt, do not proceed.</p>
<h2>Acceptable use</h2>
<ul>
<li>Scan only public websites, and use the service lawfully and for its intended purpose.</li>
<li>Do not use it to attack, overload or probe sites, or to get around its rate limits.</li>
<li>Do not try to extract the service's AI beyond its purpose, or submit unlawful or harmful content.</li>
</ul>
<p>We may limit or block use that breaks these terms, and we limit how many AI answers each visitor receives.</p>
<h2>Liability</h2>
<p>To the fullest extent the law allows, the maintainers are not liable for losses arising from your use of, or reliance on,
the service or its results. The service may change, pause or end at any time.</p>
<h2>Related pages</h2>
<p>See how we handle data in the <a href="/privacy">privacy policy</a>, how the service works on the <a href="/about">about page</a>,
and how to reach us on the <a href="/contact">contact page</a>.</p>
"""),
    "contact": ("Contact", f"""
<p>The best way to contact the Trust Analyzer team for support, a question, feedback or to report a problem is a public issue on
GitHub: <a href="{ISSUES}">{ISSUES.removeprefix("https://")}</a>.</p>
<h2>Before you write</h2>
<ul>
<li>Say which website you scanned and what you expected to see. Do not include passwords or personal information, because issues
are public.</li>
<li>For a wrong or disputed result, quote the check name from the scan so we can reproduce it.</li>
<li>For a security problem, open an issue saying you have one, without technical detail, and we will arrange a private way to share it.</li>
</ul>
<h2>More information</h2>
<p>Read the <a href="/about">about page</a>, the <a href="/privacy">privacy policy</a> or the <a href="/terms">terms of service</a>.
The source code is on <a href="{REPO}">GitHub</a>.</p>
"""),
}


def render(kind: str) -> str:
    title, body = PAGES[kind]
    nav = "".join(f'<a href="/{slug}">{label}</a>' for slug, label in NAV)
    updated = f'<p class="meta">Last updated {UPDATED}</p>' if kind in {"privacy", "terms"} else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="dark">'
        f"<title>{escape(title)} · Trust Analyzer</title>"
        f'<meta name="description" content="{escape(title)} for Trust Analyzer, a tool that explains how far a website can be trusted.">'
        f"<style>{STYLE}</style></head><body>"
        f'<header><a href="/">Trust Analyzer</a><nav aria-label="Site">{nav}</nav></header>'
        f"<main><h1>{escape(title)}</h1>{updated}{body}</main>"
        f'<footer><a href="/">Analyze a website</a> · <a href="{REPO}">Source code</a></footer>'
        "</body></html>"
    )
