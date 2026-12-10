# Security Assistant audit

December 10, 2026. Reviewed the deterministic narrator, report selection and reset flow, optional Groq integration, and answer rendering contract. Tests exercised local report fixtures and a stubbed provider. The default assistant uses the stored scan and works without credentials or a remote model.

## Findings and remediation

| Severity | Finding | Resolution |
| --- | --- | --- |
| High | An external analyst could override the local interpretation of a confirmed malicious listing or suspected brand imitation. An available desktop credential could also enable external processing implicitly. | Confirmed risk findings keep the report's answers on the rule-based path, regardless of grade. The external analyst runs only when `GROQ_API_KEY` is set. |
| Medium | A domain mentioned in unrelated text could trigger a scan. A question about a different subdomain could receive the currently displayed domain's verdict. | A bare address, a clear scan request, or a direct safety question can start a scan. Incidental references and multi-site questions receive clarification. Explicit scheme, path, port and query are matched to an actual scanned address before reusing its result. |
| Medium | Sparse or failed scans could be described as having passed every available check or having answered directly. High scores triggered broad reassurance even with data gaps. | Explain missing evidence, distinguish a failed observation from an unavailable check, and state when a site could not be verified as reachable. Verdicts give cautious guidance and identify the evidence behind a serious warning. |
| Medium | Optional generated answers could contradict a displayed score or grade or imply a safety guarantee. Report text was inserted verbatim between delimiters. | Reject recognizable conflicting score or grade claims and common unconditional guarantees, then use the local reply. Escape angle brackets in the serialized report so site-controlled text cannot terminate its delimiter. |
| Low | Short follow-ups and misspelled topics frequently fell through to generic help. Technical answers lacked a plain-language entry point. | Track the most recent resolved topic, reset it with conversation history, and normalize common topic typos. Explain headers, HTTPS, certificates and confidence in terms of the findings the scan recorded. |

## Verification

- The natural-language cases covered explicit and incidental website references, contextual follow-ups, common typos, confidence, TLS, unknown questions, identity and reputation.
- High-score fixtures with a confirmed listing still returned the deterministic warning. Fixtures with unavailable evidence produced an explicit gap, skipped unsupported arithmetic, and avoided a direct-response claim.
- Stubbed service checks verified that external processing requires opt-in, external answers retain attribution, conflicting claims fall back, and new scans and conversation resets release the prior topic.
- The narrator, analyst and API suite passed **118 tests** at the assistant integration checkpoint. The test run made no external model requests.

The optional service receives the scan report and recent conversation when enabled. Its response checks recognize a limited set of claims, so qualitative wording remains generated and separately attributed. Disable the external analyst for exclusively deterministic answers.

[Deterministic narrator](narrator.py) · [Optional analyst](analyst.py) · [Narrator tests](tests/test_narrator.py) · [Analyst tests](tests/test_analyst.py) · [API tests](tests/test_api.py)
