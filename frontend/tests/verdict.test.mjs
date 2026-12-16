import { deepEqual, equal, match, ok } from "node:assert/strict";
import test from "node:test";
import { byUrgency, categoryTone, findingTone, friendlyError, followUps, groupByDomain, shareUrl, sortLinkResults, topIssues, verdict } from "../src/reports.ts";

const finding = (id, status, category = "transport") => ({ id, status, category, label: id, points: 0, max_points: 3, evidence: "", recommendation: "" });
const report = (findings, issues = [], extra = {}) => ({ reachable: true, findings, issues, ...extra });

test("a minor failure is not coloured like a serious one", () => {
  const markup = finding("org-markup", "fail", "identity");
  const tls = finding("tls", "fail");
  const r = report([markup, tls], [{ id: "org-markup", severity: "low" }, { id: "tls", severity: "high" }]);
  equal(findingTone(r, markup), "minor");
  equal(findingTone(r, tls), "fail");
  equal(categoryTone(r, "identity"), "minor");
  deepEqual(byUrgency(r, [markup, finding("x", "pass"), tls]).map(({ id }) => id), ["tls", "org-markup", "x"]);
});

test("the verdict leads with the worst signal", () => {
  equal(verdict(report([finding("blocklist-cf", "fail")])).startsWith("This domain is on a malware"), true);
  match(verdict(report([finding("https", "pass"), finding("tls", "pass"), finding("domain-age", "pass")])), /encrypted.*address bar/);
  match(verdict(report([finding("https", "fail"), finding("tls", "pass")])), /don't enter passwords/);
  match(verdict(report([], [], { reachable: false })), /couldn't load/);
});

test("DNS failures read as a problem and a next step", () => {
  match(friendlyError("DNS lookup for typo.example failed", "typo.example"), /couldn't find typo\.example\. Check the spelling/);
  equal(friendlyError("Something else", "x.com"), "Something else");
});

test("history keeps the newest scan per domain and the one before it", () => {
  const scan = (session, domain) => ({ session, report: { domain } });
  const groups = groupByDomain([scan("3", "a.com"), scan("2", "b.com"), scan("1", "a.com")]);
  deepEqual(groups.map(({ latest, previous, count }) => [latest.session, previous?.session, count]), [["3", "1", 2], ["2", undefined, 1]]);
});

test("followUps suggest next questions that fit the result and skip ones already asked", () => {
  const withIssues = { findings: [{ status: "fail" }, { status: "pass" }] };
  const clean = { findings: [{ status: "pass" }] };
  const withGaps = { findings: [{ status: "pass" }, { status: "unavailable" }] };

  deepEqual(followUps(withIssues, []).slice(0, 2), ["Which problem matters most?", "How would the site owner fix it?"]);
  ok(followUps(clean, []).includes("What can this scan not check?"));
  ok(!followUps(clean, []).includes("Which problem matters most?"));
  ok(followUps(withGaps, []).includes("Why couldn't some checks run?"));
  ok(!followUps(withIssues, ["which problem matters most?"]).includes("Which problem matters most?"));
  ok(followUps(withIssues, []).length <= 3);
});

test("link results list the riskiest site first and failures last", () => {
  const ok = (url, score) => ({ url, ok: true, report: { score } });
  const failed = { url: "bad", ok: false, error: "x" };
  deepEqual(sortLinkResults([ok("a", 90), failed, ok("b", 40), ok("c", 70)]).map((r) => r.url), ["b", "c", "a", "bad"]);
});

test("topIssues names the most serious problems first", () => {
  const issues = [{ label: "Terms", severity: "low" }, { label: "TLS", severity: "high" }, { label: "CSP", severity: "medium" }];
  deepEqual(topIssues({ issues }, 2), ["TLS", "CSP"]);
  deepEqual(topIssues({ issues: [] }, 2), []);
});

test("a shared link is the page origin plus the path the server gave", () => {
  equal(shareUrl("/r/abc123", "https://trust-analyzer.vercel.app"), "https://trust-analyzer.vercel.app/r/abc123");
});

test("sortLinkResults does not reorder the array it is given", () => {
  const input = [{ url: "a", ok: true, report: { score: 90 } }, { url: "b", ok: true, report: { score: 10 } }];
  sortLinkResults(input);
  deepEqual(input.map((r) => r.url), ["a", "b"]);
});

test("topIssues does not reorder the report's issues", () => {
  const issues = [{ label: "Terms", severity: "low" }, { label: "TLS", severity: "high" }];
  topIssues({ issues }, 2);
  deepEqual(issues.map((i) => i.label), ["Terms", "TLS"]);
});

test("followUps treats a partial check as a problem worth asking about", () => {
  ok(followUps({ findings: [{ status: "partial" }] }, []).includes("Which problem matters most?"));
});
