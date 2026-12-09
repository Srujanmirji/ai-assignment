# AI Website Trust Analyzer

An evidence-first trust scanner for public websites, with a React dashboard and a chat analyst that needs no LLM and no API keys.

Enter a domain and it inspects transport and TLS, security headers, crawled policy and contact pages, keyless reputation sources, the redirect chain, and URL-level impersonation signals. Every finding carries the evidence it was based on, and checks that could not run are reported as unavailable and excluded from the score instead of being counted against the site.

## Quick start

```bash
pip install -r trust_analyzer/requirements.txt
python3 -m uvicorn trust_analyzer.app:app --reload --port 8000
```

Open http://localhost:8000. The dashboard is prebuilt into `trust_analyzer/static/dist`; to rebuild it:

```bash
cd trust_analyzer/frontend && npm install && npm run build
```

## Tests

```bash
python3 -m pytest trust_analyzer/tests -q
```

## Layout

| Path | Contents |
|---|---|
| `trust_analyzer/safety.py` | URL validation, public-address checks, DNS pinning, manual redirects |
| `trust_analyzer/scanner.py` | Findings, 100-point model, TLS probe |
| `trust_analyzer/crawler.py` | Bounded same-site crawl for privacy, terms, about and contact |
| `trust_analyzer/reputation.py` | RDAP domain age, Cloudflare, Quad9, Spamhaus DBL, SURBL |
| `trust_analyzer/narrator.py` | Deterministic chat answers over the last scan |
| `trust_analyzer/frontend/` | React and TypeScript dashboard (Vite) |
| `trust_analyzer/tests/` | pytest suite for safety, scoring, crawling, narration and the API |

See [trust_analyzer/README.md](trust_analyzer/README.md) for the scoring table and the safety model.

## Notes

Everything runs free: reputation data comes from RDAP and public DNS blocklists, none of which need a key. The scanner refuses private, loopback, link-local and cloud-metadata addresses, and pins resolved IPs per request to block DNS rebinding.
