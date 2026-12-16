# AI Website Trust Analyzer Chatbot

**Live demo:** https://trust-analyzer.vercel.app

An evidence-first trust scanner for public websites, with a React dashboard and a rule-based assistant. The scanner and default assistant need no API keys.

Enter a domain and it inspects transport and TLS, security headers, crawled policy and contact pages, keyless reputation sources, the redirect chain, and URL-level impersonation signals. Every finding carries the evidence it was based on, and checks that could not run are reported as unavailable and excluded from the score instead of being counted against the site.

## Features

- Scan a website and read the evidence behind its score
- Paste a text or email and scan every link in it (up to five)
- Compare two websites side by side
- Share a report with a link that works for 30 days
- Ask the assistant about a scan, or tell it to rescan, compare or share

## Run

```bash
python3 -m pip install --require-hashes -r requirements.lock
python3 -m uvicorn app:app --reload --port 8000
```

Open http://localhost:8000

The AI chat analyst runs on Groq and is optional. To turn it on, create a key at https://console.groq.com/keys and set it before starting the server:

```bash
export GROQ_API_KEY=your-key
```

Or put `GROQ_API_KEY=your-key` in a `.env` file (git ignores it) and start the server with `python3 -m uvicorn app:app --env-file .env --port 8000`.

Without the key nothing leaves your machine and chat answers come from the built-in rules. With it, eligible questions and their scan evidence are sent to Groq. `GROQ_MODEL` picks a different Groq model (default `openai/gpt-oss-120b`). See [deployment guidance](DEPLOYMENT.md).

The React dashboard is prebuilt into `static/dist`. To rebuild it:

```bash
cd frontend && npm ci && npm run build
```

For frontend hot reload, run `npm run dev` in `frontend`. It proxies API requests and documentation to port 8000.

The dashboard keeps up to 50 completed scans for 30 days in the current browser and prunes expired records when history is read. Open or rescan them from Scan History, download the full JSON evidence from Reports, or clear saved scans in Settings. The assistant uses an in-memory scan session, which expires after one hour. If that session expires, rescan to restore the assistant context.

The decorative globe uses Natural Earth land geometry distributed by World Atlas. It falls back to a static view when reduced motion is requested or WebGL is unavailable.

## Architecture

| File | Role |
|---|---|
| `safety.py` | URL validation, public-address resolution, DNS pinning, hand-rolled redirects |
| `scanner.py` | Findings, the 100-point model, TLS probe, scoring |
| `crawler.py` | Bounded same-site crawl for privacy, terms, about and contact pages |
| `reputation.py` | RDAP domain age, Cloudflare, Quad9, Spamhaus DBL, SURBL |
| `narrator.py` | Deterministic chat answers over the last scan |
| `app.py` | FastAPI endpoints and static hosting |
| `analyst.py` | Groq-written chat answers grounded in the scan report |
| `actions.py`, `links.py`, `compare.py`, `share.py` | Chat actions, message link check, comparison, shareable reports |
| `persistence.py` | Optional Upstash Redis storage and per-visitor usage limits |
| `pages.py` | About, privacy, terms and contact pages |
| `frontend/` | React and TypeScript dashboard (Vite), built into `static/dist` |
| `tests/` | pytest suite for safety, scoring, crawling, narration and the API |

## Scoring (100 points)

| Category | Points | Checks |
|---|---|---|
| Transport & TLS | 16 | HTTPS in use, certificate valid and not expiring (a certificate browsers would reject is a fail, not unavailable) |
| Policies & contact | 20 | Privacy 7, terms 5, about 3, contact page 3, contact details 2. A page only counts if its text is about its kind |
| Reputation | 18 | Domain age 8, Cloudflare 4, Quad9 2, Spamhaus 2, SURBL 2 |
| Redirects & URL | 16 | Chain depth 6, redirect safety 4, URL hygiene 6 (IP/punycode hosts, brand labels, lookalike and typosquat names, bait words) |
| Security headers | 12 | HSTS 4, CSP 3, nosniff 2, frame options 2, referrer 1 |
| Identity | 10 | Title 3, description 2, organisation markup 3, email domain 2 |
| Trackers | 8 | Third-party tracker vendors |

Headers deliberately carry 12 of 100 points: a missing header is a hardening gap, not evidence of a scam. Points are earned over the checks that actually ran, so a source outage never lowers a site's score. Grades: A ≥ 90, B ≥ 80, C ≥ 65, D ≥ 50, otherwise F.

Points cannot express "this site is dangerous", so hard caps apply after normalisation; the lowest one wins:

| Cap | Applied when |
|---|---|
| 20 | Any blocklist (Cloudflare, Quad9, Spamhaus, SURBL) lists the domain |
| 30 | The site could not be reached |
| 35 | A page whose title names a brand (as a whole word) with a password field on a foreign domain; a registrable name that disguises a brand (`paypa1.com`, `securepaypal.com`); or a brand label on someone else's domain (`paypal.evil.com`) together with a bait word in the hostname, a password field or a domain under 180 days old |
| 70 | Fewer than 55 points of checks could run |

Caps that lowered the score are listed with their reason in `caps` on the report (also `meta.caps`). A brand label alone on someone else's domain (`apple.stackexchange.com`) fails URL hygiene but is not capped. A domain whose registrable name is the brand under a listed country suffix (`amazon.in`, `google.co.in`) is not treated as impersonation; the same name under any other suffix (`paypal.xyz`) or as a tenant of a shared host (`paypal.vercel.app`) is. A name one edit away from a brand (`netfliix.com`) only loses URL-hygiene points, because real words sit that close too (`stream`/`steam`).

Every finding is one of four states: `pass`, `partial`, `fail` or `unavailable`. Unavailable checks keep the reason they could not run and are excluded from the denominator.

When a site answers with an anti-bot challenge page (Akamai, Cloudflare, PerimeterX, DataDome, Imperva, AWS WAF, Sucuri) instead of its content, the header, policy, identity and tracker checks are marked unavailable rather than failed, and `meta.bot_challenge` names the vendor. The thin-evidence cap then holds the score at 70 with low confidence, since the page itself could not be judged.

## Safety

- Only `http` or `https` on ports 80 and 443; embedded credentials, `.local`/`.internal` hosts and private IP literals are refused.
- Every DNS answer must be public; loopback, RFC1918, link-local (169.254.0.0/16) and cloud metadata addresses are rejected.
- Each request connects straight to an address that was validated for that hop, with TLS SNI and certificate checks still bound to the hostname, so a second DNS answer cannot redirect the connection (DNS rebinding).
- Redirects are followed by hand, one hop at a time, revalidating every host. Bodies are streamed under a byte cap (also after decompression) and every hop has a deadline.

## Reputation sources (no API keys)

RDAP via `rdap.org` for registration age and registrar; Cloudflare `1.1.1.2` and Quad9 `9.9.9.9` for malware and phishing blocking; Spamhaus DBL and SURBL over DNS for abuse listings. A source that fails is reported as unavailable, never as a clean verdict.

## Chat

Send a domain to scan, then ask: `why the score`, `issues`, `headers`, `trackers`, `redirects`, `reputation`, `contact`, `policies`, `which pages`, `evidence` or `is it safe?`. Scans started from the dashboard seed the chat session, so follow-up questions answer from the report on screen.

With `GROQ_API_KEY` set, eligible questions go to Groq (`openai/gpt-oss-120b`, low reasoning effort) along with the scan report as JSON. The model explains the report but does not score: the score, grade and caps always come from the deterministic scanner, the prompt tells it to treat text taken from the scanned site as untrusted data, and an answer that states a different score or grade, or promises the site is safe, is discarded. Answers written by the model are marked `AI analyst` in the chat. If the call fails, times out, is filtered or is cut off, that question gets the rule-based answer. Help text and the scan summary are always rule-based.

## Tests

```bash
python3 -m pytest -q
```

## Limitations

These are heuristics, not a verdict: one homepage plus up to twelve same-site requests for policy, about and contact pages (the link in the homepage, then common paths). Policies hosted on another registrable domain (Wikimedia-style foundation links) or rendered only by JavaScript are not found and score as missing. Brand checks cover a fixed list of about thirty brands; a brand name registered under one of about thirty-five major country suffixes is assumed to belong to the brand, and the list of other brand-owned domains (`live.com`, `googleblog.com`) is hand-maintained. There is no crawl beyond policy and contact pages, no screenshot analysis and no paid feed. A dishonest site can still look clean, and an honest site can lose points for missing headers or organisation markup.
