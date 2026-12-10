# Trust Analyzer security audit

Reviewed December 10, 2026. The application downloads untrusted public web content, performs reputation lookups, and converts observations into a report. The browser renders report strings and stores recent reports locally. The optional external analyst represents a separate data disclosure boundary.

| Severity | Finding | Remediation and verification |
| --- | --- | --- |
| High | Full scans, chat-triggered scans and ancillary requests could accumulate in a worker without application-level admission. | Four distinct scans per worker, eight auxiliary operations, a 45-second scan deadline, a four-second favicon deadline and a 20-second optional analyst deadline. The same in-progress target shares one scan. Direct-peer API rate limits and bounded bucket storage add a second admission layer. HTTP integration tests verify excess work returns 503 with Retry-After, and rate limits return 429. |
| High | Browser input could consume resources before reaching field validation. | Public API POST requests accept at most 16 KiB, including streamed requests without a declared length. The body-read deadline is five seconds. Tests verify the application never receives oversized bodies. The launch configuration bounds server concurrency. |
| Medium | An omitted session identifier reused shared chat state. Session and exception data also had weak retention and logging controls. | Anonymous requests are stateless. Explicit contexts expire after one hour and are purged periodically. Public errors and operational logs omit raw input and exception text. Browser history keeps up to 50 reports for 30 days and prunes on history access. |
| Medium | URL and address policy needed explicit treatment of scoped IPs, tunnel and translation address ranges, embedded controls and empty userinfo. | The final outbound address must pass the public-IP predicate. URL validation rejects those ambiguous and non-public cases before a connection, and redirect hops still repeat validation and address pinning. |
| Medium | Public responses lacked a consistent content and framing policy, and the legacy static mount encompassed development build artifacts. | The dashboard, APIs and documentation have separate CSP needs. The legacy routes now serve only their three expected files. Same-origin browser POSTs are required, and CORS grants no cross-origin access. Retained scan evidence is rendered as text. Favicon bytes are type-checked by signature and sent with nosniff and a sandbox policy. |
| Medium | An installed Anthropic login could activate external processing of report evidence implicitly. | Rule-based responses are the default. External analysis (Groq) runs only when `GROQ_API_KEY` is set. High-impact warnings stay deterministic. |
| Low | External evidence could retain unusually large title strings after parsing. | Stored page titles and display evidence are bounded. The title check still evaluates its full input length. |
| Low | Deployment dependencies were floating. | Python dependency versions and artifact hashes are locked, npm uses its lockfile, and CI runs advisory checks. |

## Defensive validation

- **SSRF, rebinding, IPv4 and IPv6.** Reviewing the outbound path confirmed that the resolver rejects mixed public/private results, the transport uses a validated IP for the connection while retaining the original Host and TLS identity, and every redirect is independently resolved and pinned. Existing and new tests cover IPv4 and IPv6 classification, redirect handling, and bounds using loopback or instrumented dependencies. Public compatibility scans used ordinary application requests.
- **Timeouts and size.** Hop, DNS and cancellation tests cover timing. The download limit applies to incoming and inflated bytes. The scanner caps independent work before starting it, and staged deployment should also enforce connection and body limits at ingress.
- **Inputs and UI.** Pydantic fields and the ASGI boundary constrain API input. The React dashboard and legacy UI present evidence as text. Chromium completed the dashboard and Swagger smoke checks under the final policies without console errors.
- **Libraries.** The locked Python advisory scan and app npm audit returned zero known advisories at the time of the audit. This is a point-in-time check against published advisory data.

The test suite ran with an empty environment, scratch-only writes and a macOS sandbox that restricted network I/O to loopback. Public representative scans were a separate compatibility check. No production target, genuine phishing page or credential collection was used.

## Remaining deployment conditions

Ingress enforcement and network egress policy must be verified in the target deployment. Application limits, deduplication and chat state are per worker. Public multi-instance deployments need shared admission or gateway enforcement and an explicit routing/storage strategy for chat sessions. Opaque session IDs use the browser's random generator. API clients must choose fresh high-entropy tokens per context and treat them as secrets.

[Deployment and operational limits](DEPLOYMENT.md) · [Production readiness verdict](PRODUCTION_READINESS.md)
