# Deploy Trust Analyzer

Use Python 3.13 and Node 22. The Python lock has exact versions and hashes, and npm uses the committed lockfile.

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.lock
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
.venv/bin/python -m pytest -q
```

## Single-worker production process

Deploy behind HTTPS ingress that preserves the public Host and scheme. Bind a bare process to loopback when the ingress runs on the same host. Restrict forwarded headers to the real proxy addresses. A browser POST with an Origin header must match the public origin.

```bash
.venv/bin/python -m uvicorn app:app \
  --host 127.0.0.1 --port 8000 --workers 1 \
  --limit-concurrency 32 --timeout-keep-alive 5 \
  --timeout-graceful-shutdown 50 --no-access-log
```

The Dockerfile builds the dashboard, installs the hashed Python lock, and runs a non-root worker with the same concurrency and shutdown settings. Setting a read-only filesystem at deployment is compatible with the application. Docker was unavailable on the audit host, so verify the image build, runtime health and TLS ingress in CI or staging before rollout.

| Endpoint | Use |
| --- | --- |
| `GET /api/health` | Process liveness. |
| `GET /api/ready` | Returns 200 when the built frontend and asset directory are present, or 503 when they are missing. External site availability is independent. |
| `GET /docs` | Interactive API documentation with a separate CSP for its documented CDN assets. |
| `GET /openapi.json` | Same-origin machine-readable contract. |

Run ingress checks for request body limits, authenticated audience where appropriate, upstream timeouts and trusted forwarded headers. Apply public egress policy independently of application URL validation. The scanner requires outbound public HTTPS and HTTP plus configured DNS resolvers. Deny platform control plane, metadata and private destinations at the network layer.

## Configuration, logging and data

- Leave `GROQ_API_KEY` unset for keyless deterministic operation. Supply it through the platform's secret manager only when approved; with it set, eligible questions and their scan evidence are sent to Groq. `GROQ_MODEL` overrides the default `openai/gpt-oss-120b`. Review [assistant controls](CHATBOT_AUDIT.md).
- Run Uvicorn without raw access logging or configure equivalent redaction at ingress. Capture application JSON request records containing the request ID, matched route, status and duration. Alert on 429, 503, 504 and unexpected 500s. Keep input URLs, report payloads and session tokens out of access logs.
- A worker admits four distinct scans and eight auxiliary operations at once. Request deadlines and per-peer admission are documented in [SECURITY_AUDIT.md](SECURITY_AUDIT.md). Add gateway limits for distributed traffic or shared NATs. Multi-worker chat needs shared state or a routing strategy.
- Browser history stores up to 50 reports for 30 days and prunes on access. The Settings clear action removes local reports. Server chat context is memory-only, expires after one hour, and can disappear earlier on capacity eviction or restart. Clients should use a random 128-bit session token only when they need context continuity. Downloaded reports remain under the user's control.
- Use rollback to a known application image and matching static assets. Preserve no browser history server-side during deployment.

## Vercel

The app deploys to Vercel as a FastAPI project. Dependencies are read from `pyproject.toml`; keep them in step with `requirements.txt`. Rebuild `static/dist` first if the frontend changed, then run:

```bash
vercel deploy --prod
```

### Shared state and limits

On Vercel, consecutive requests can reach different instances. Connect Upstash for Redis from the Vercel Marketplace so chat sessions, shared reports and usage limits are shared between them. The app reads `KV_REST_API_URL` and `KV_REST_API_TOKEN` (or `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN`) and falls back to per-process memory without them.

| Data or limit | Value |
| --- | --- |
| Chat session | 1 hour |
| Shared report | 30 days |
| AI answers per visitor | 8 per 10 minutes |
| AI answers overall | 120 per hour |
| Share links per visitor | 20 per hour |
