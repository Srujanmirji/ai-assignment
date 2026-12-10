# Trust Analyzer scoring audit

## Why GitHub showed 89 and 97

The saved 89 report contained **89 earned of 100 available points**, with **25 of 25 checks** producing a result. The separate TLS probe reported a certificate-chain verification failure and deducted eight points. Organization markup accounted for the other three-point loss. The HTTP client had successfully reached the same IP over HTTPS.

Commit `5b7d2fd` changed certificate rejection from unavailable to failed. Reclassifying that same historical evidence as unavailable reproduces **round(89 ÷ 92 × 100) = 97**. A comparable historical report for the original 97 reference was unavailable. The reclassification is a rule replay, so it cannot establish the source of that original number.

The scanner now uses the verified pinned HTTP connection's certificate details when available. Its dedicated fallback uses the same explicit CA trust policy. The fresh baseline-to-final comparison returned **97/100, grade A, 25/25 checks**, with valid TLS and the same missing Organization markup. The fresh score comes from **97 of 100 available points**. An independent expired-certificate diagnostic recorded both TLS and HTTPS as failures.

## The 25 weighted checks

The table shows the final live HTTPS GitHub observation. The deterministic base-ledger regression verifies the same 25 unique check IDs and category maxima when sources are unavailable.

| Category | Check | Weight | GitHub |
| --- | --- | ---: | --- |
| Transport & TLS | HTTPS | 8 | pass (8) |
| Transport & TLS | TLS certificate | 8 | pass (8) |
| Security headers | Strict-Transport-Security | 4 | pass (4) |
| Security headers | Content-Security-Policy | 3 | pass (3) |
| Security headers | X-Content-Type-Options | 2 | pass (2) |
| Security headers | Referrer-Policy | 1 | pass (1) |
| Security headers | X-Frame-Options | 2 | pass (2) |
| Policies & contact | Privacy policy | 7 | pass (7) |
| Policies & contact | Terms of service | 5 | pass (5) |
| Policies & contact | About page | 3 | pass (3) |
| Policies & contact | Contact page | 3 | pass (3) |
| Policies & contact | Contact details | 2 | pass (2) |
| Identity | Page title | 3 | pass (3) |
| Identity | Meta description | 2 | pass (2) |
| Identity | Organisation markup | 3 | fail (0) |
| Identity | Email domain | 2 | pass (2) |
| Trackers | Third-party trackers | 8 | pass (8) |
| Reputation | Domain age | 8 | pass (8) |
| Reputation | Cloudflare malware/phishing list | 4 | pass (4) |
| Reputation | Quad9 malware/phishing list | 2 | pass (2) |
| Reputation | Spamhaus DBL | 2 | pass (2) |
| Reputation | SURBL | 2 | pass (2) |
| Redirects & URL | URL hygiene | 6 | pass (6) |
| Redirects & URL | Redirect depth | 6 | pass (6) |
| Redirects & URL | Redirect safety | 4 | pass (4) |

The seven category maxima are 16, 12, 20, 10, 8, 18 and 16, totaling 100. The score is rounded earned points divided by available points. Unavailable checks leave the denominator and still count against evidence coverage. Below 55 available points the score is capped at 70 with low confidence. High confidence requires at least 80 available points, a TLS result and at least one available blocklist result when the base ledger includes those checks.

| Severity | Accuracy issue | Verification and disposition |
| --- | --- | --- |
| High | HTTP retrieval and the separate probe could disagree on certificate trust. | Use the verified peer and common CA context. Live GitHub and expired-certificate results confirm both sides of the decision. |
| High | A normal-looking resolver response or missing corroboration could be misclassified as definite reputation evidence. | Distinguish documented listing, clean and inconclusive DNS states, with provider-specific handling. Exercise responses with controlled fixtures. Each confirmed listing independently caps even otherwise healthy evidence at 20. |
| Medium | Header presence alone or an HTTP error page could look like real protection or content. | Score usable values and effective policy signals. Non-success content and bot challenges keep dependent checks unavailable. |
| Medium | Overall available weight could conceal missing TLS or reputation observations. | Confidence is limited when TLS is unknown or all four blocklists are unavailable. No numeric score bypasses the post-normalization caps. |
| Medium | Brand or URL signals can have legitimate explanations. | Controlled fixtures exercise combined impersonation indicators and the cap of 35. A brand term alone remains a heuristic. Domain ownership and policy text detection are bounded observations. |

The scan does not execute site JavaScript, certify ownership or guarantee future behavior. Bot challenges, changing content, resolver availability, registrable-domain heuristics and the chosen crawl budget all affect evidence coverage. The dashboard separates risk grade, confidence and check status.

[Compatibility records and timings](PERFORMANCE_REPORT.md) · [Assistant behavior](CHATBOT_AUDIT.md)
