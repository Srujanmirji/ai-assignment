# Trust Analyzer performance and compatibility

Measurements were collected on December 10, 2026 on the same Mac with the local FastAPI app. Public timings are individual HTTP client wall times with at most two ordinary scans in flight. Changes in remote services, network conditions and source cache state can influence every row. These samples are useful comparisons for this run. They are too small for a service-level latency claim.

## Public compatibility

| Site or fixture | Before, ms | After, ms | Final evidence |
| --- | ---: | ---: | --- |
| GitHub | 1,656 | 1,395 | 97, high confidence, 25/25 |
| Google | 3,754 | 3,323 | 85, high confidence, 25/25 |
| Apple | 4,123 | 1,992 | 96, high confidence, 24/25 |
| Wikipedia | 959 | 891 | 70, low confidence, 10/25 |
| Etsy | 1,315 | 923 | 70, low confidence, 10/25. DataDome challenge. |
| USA.gov | 4,309 | 3,044 | 87, high confidence, 24/25 |
| Miette, small business | 4,422 | 2,699 | 65, high confidence, 24/25 |
| Expired certificate diagnostic | — | 9,091 | TLS failed, unreachable, 30, low confidence. |
| Three-redirect diagnostic | — | 4,634 | Three hops, 79, medium confidence. |
| Reserved invalid domain | 28 | 2 | DNS failure surfaced as HTTP 400. |

Median wall time for the seven matched representative sites was **3,754 ms before** and **1,992 ms after**. GitHub also completed through a real HTTP-to-HTTPS redirect in the final browser run. Phishing and confirmed malicious reputation were verified with isolated scoring fixtures. They are excluded from the public timing sample.

Independent TLS fallback, bounded crawling and reputation lookups now overlap after the homepage returns. Verified HTTPS commonly reuses TLS metadata from that actual connection. Successful RDAP registration results use the existing bounded, one-hour in-memory cache. Completed trust reports are fresh on rescan. Simultaneous requests for the same canonical target share in-progress work.

## Admission and memory

The benchmark sent 12 in-process ASGI requests against a controlled 60 ms scanner function holding 256 KiB of temporary memory per active call. This measures admission and resource behavior with no target network traffic.

| Workload | Before | After |
| --- | --- | --- |
| 12 identical requests | 12 calls, peak 12, 12 HTTP 200 | 1 call, peak 1, 12 HTTP 200 |
| 12 distinct requests | 12 calls, peak 12, 12 HTTP 200 | 4 calls, peak 4, 4 HTTP 200 and 8 HTTP 503 with retry guidance |
| Duplicate workload peak traced allocations | 3.51 MB | 0.68 MB |
| Distinct workload peak traced allocations | 3.43 MB | 1.23 MB |
| Measured process peak RSS | 112.25 MB | 111.30 MB |

The duplicate burst completed in 67.1 ms before and 72.3 ms after. The improvement was lower work and peak allocations under burst load. The small wall-time difference includes middleware and measurement overhead.

## Browser and bundle

| Metric | Before | After |
| --- | ---: | ---: |
| Main JS, minified | 389.41 kB | 273.63 kB |
| Main JS, gzip | 129.25 kB | 85.64 kB |
| Median JS heap, three Chrome trials | 5.45 MB | 4.70 MB |
| Median globe callbacks per sampled second, visible | 60 | 60 |
| Median globe callbacks per sampled second, off-screen | 60 | 0 |
| Median globe callbacks per sampled second, paused | 0 | 0 |

Score and meter animations use native browser primitives. The globe still lazy-loads its rendering modules and now stops scheduling frames off-screen. The browser checks covered visible rendering, resuming, pause, reduced-motion fallback, eight viewport widths and a credential-free chat response. No new console errors appeared in the final browser sample. These measurements do not estimate GPU memory or frame rates on physical mobile devices.

[Measured sample records](../.codex/visualizations/2026/12/10/01a2600f-7012-75d0-a4e4-f3571f8e1839/production-audit)
