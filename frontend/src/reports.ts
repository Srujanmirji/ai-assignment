import type { Finding, LinkResult, Report } from "./types";

export interface SavedScan {
  report: Report;
  session: string;
}

export const HISTORY_KEY = "trust-analyzer:scans:v1";
const HISTORY_LIMIT = 50;
const HISTORY_RETENTION_MS = 30 * 24 * 60 * 60 * 1000;
export const MOTION_KEY = "trust-analyzer:motion";

export function retainScans(scans: SavedScan[], now = Date.now()): SavedScan[] {
  return scans.filter((item) => {
    if (typeof item?.session !== "string" || typeof item.report?.scanned_at !== "string") return false;
    const scannedAt = Date.parse(item.report.scanned_at);
    return scannedAt > now - HISTORY_RETENTION_MS && scannedAt <= now;
  }).slice(0, HISTORY_LIMIT);
}

export function readScans(): SavedScan[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    if (!raw) return [];
    let value: unknown;
    try { value = JSON.parse(raw); }
    catch { value = null; }
    if (!Array.isArray(value)) {
      localStorage.removeItem(HISTORY_KEY);
      return [];
    }
    const retained = retainScans(value);
    if (retained.length !== value.length) writeScans(retained);
    return retained;
  } catch {
    return [];
  }
}

export function writeScans(scans: SavedScan[]) {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(retainScans(scans)));
    return true;
  } catch {
    return false;
  }
}

export function motionPreference() {
  try { return localStorage.getItem(MOTION_KEY) !== "off"; }
  catch { return true; }
}

export function newSession() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function scanTarget(value: string) {
  const target = value.trim();
  if (!target || /\s/.test(target)) throw new Error("Enter a website address, such as example.com.");
  const candidate = /^[a-z][\w+.-]*:\/\//i.test(target) ? target : `https://${target}`;
  try {
    const url = new URL(candidate);
    if (!["http:", "https:"].includes(url.protocol) || !/[.:]/.test(url.hostname) || url.username || url.password) {
      throw new Error();
    }
    return target;
  } catch {
    throw new Error("Enter a valid HTTP or HTTPS website address.");
  }
}

export function risk(report: Report) {
  if (!report.reachable) return { label: "Site unavailable", tone: "unavailable" };
  switch (report.grade) {
    case "A": return { label: "Low observed risk", tone: "pass" };
    case "B": return { label: "Moderate observed risk", tone: "partial" };
    case "C": return { label: "Elevated observed risk", tone: "partial" };
    default: return { label: "High observed risk", tone: "fail" };
  }
}

export type Tone = "pass" | "partial" | "fail" | "unavailable" | "minor";

/** Colour a non-passing finding by what it risks, not by pass/fail: a missing tag is not a broken certificate. */
export function findingTone(report: Report, finding: Finding): Tone {
  if (finding.status === "pass" || finding.status === "unavailable") return finding.status;
  const severity = report.issues.find(({ id }) => id === finding.id)?.severity;
  return severity === "high" ? "fail" : severity === "medium" ? "partial" : "minor";
}

const TONE_RANK: Tone[] = ["fail", "partial", "minor", "unavailable", "pass"];
export const TONE_LABEL: Record<Tone, string> = {
  fail: "Serious issue", partial: "Needs attention", minor: "Minor gap", unavailable: "Not checked", pass: "Passed",
};

export function categoryTone(report: Report, category: string): Tone {
  const tones = report.findings.filter((finding) => finding.category === category).map((finding) => findingTone(report, finding));
  if (!tones.length) return "unavailable";
  if (tones.every((tone) => tone === "unavailable")) return "unavailable";
  return TONE_RANK.find((tone) => tone !== "unavailable" && tones.includes(tone)) ?? "pass";
}

export function byUrgency(report: Report, findings: Finding[]): Finding[] {
  return [...findings].sort((a, b) => TONE_RANK.indexOf(findingTone(report, a)) - TONE_RANK.indexOf(findingTone(report, b)));
}

/** One plain-language answer to "should I trust this site?", built only from the checks that ran. */
export function verdict(report: Report): string {
  if (!report.reachable) return "We couldn't load this site, so nothing could be checked. Don't follow links to it until it loads normally.";
  const status = (id: string) => report.findings.find((finding) => finding.id === id)?.status;
  const failed = (prefix: string) => report.findings.some((finding) => finding.id.startsWith(prefix) && finding.status === "fail");
  if (failed("blocklist-")) return "This domain is on a malware or phishing blocklist. Don't sign in, pay, or download anything here.";
  if (failed("impersonation") || failed("brand-lookalike")) {
    return "This address looks like it imitates a well-known brand. Go to the brand's site by typing its address yourself.";
  }
  const secure = status("https") === "pass" && status("tls") === "pass";
  const parts = [secure
    ? "The connection is encrypted with a valid certificate."
    : "The connection isn't properly secured, so don't enter passwords or card details here."];
  const age = status("domain-age");
  parts.push(age === "fail" || age === "partial"
    ? "The domain is new, which is common for short-lived scam sites."
    : "No blocklist we checked lists this domain.");
  parts.push(secure ? "Still check the address bar before you sign in or pay." : "Use the site only for reading.");
  return parts.join(" ");
}

/** Turn scan errors into a problem plus a next step. */
export function friendlyError(message: string, target: string): string {
  let host = target;
  try { host = new URL(/^[a-z][\w+.-]*:\/\//i.test(target) ? target : `https://${target}`).hostname; } catch { /* keep the raw target */ }
  if (/DNS lookup/i.test(message)) {
    return `We couldn't find ${host}. Check the spelling. If a link in an email or message sent you here, treat that link as suspicious.`;
  }
  if (/timed? ?out|timeout/i.test(message)) return `${host} took too long to respond. It may be down. Try again in a minute.`;
  if (/private|local|not allowed|blocked/i.test(message)) return `${host} points to a private or blocked address, so it can't be scanned.`;
  return message;
}

export function relativeTime(iso: string, now = Date.now()): string {
  const minutes = Math.round((Date.parse(iso) - now) / 60_000);
  const format = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  if (Math.abs(minutes) < 60) return format.format(minutes, "minute");
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return format.format(hours, "hour");
  return format.format(Math.round(hours / 24), "day");
}

export interface DomainHistory { latest: SavedScan; previous?: SavedScan; count: number }

/** Newest scan per domain, with the one before it for a score change. Input is newest first. */
export function groupByDomain(scans: SavedScan[]): DomainHistory[] {
  const groups = new Map<string, DomainHistory>();
  for (const scan of scans) {
    const group = groups.get(scan.report.domain);
    if (!group) groups.set(scan.report.domain, { latest: scan, count: 1 });
    else groups.set(scan.report.domain, { ...group, previous: group.previous ?? scan, count: group.count + 1 });
  }
  return [...groups.values()];
}

export function scanDate(report: Report) {
  return new Date(report.scanned_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function exportReport(report: Report) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `trust-analyzer-${report.domain}-${report.scanned_at.slice(0, 10)}.json`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Up to three next questions that fit this result, skipping any the user has already asked. */
export function followUps(report: Pick<Report, "findings">, asked: string[]): string[] {
  const hasIssues = report.findings.some(({ status }) => status === "fail" || status === "partial");
  const hasGaps = report.findings.some(({ status }) => status === "unavailable");
  const candidates = [
    ...(hasIssues ? ["Which problem matters most?", "How would the site owner fix it?"] : ["What can this scan not check?"]),
    ...(hasGaps ? ["Why couldn't some checks run?"] : []),
    "Is it safe to sign in or pay here?",
  ];
  const done = new Set(asked.map((question) => question.trim().toLowerCase()));
  return candidates.filter((question) => !done.has(question.toLowerCase())).slice(0, 3);
}

const SEVERITY_RANK: Record<string, number> = { high: 0, medium: 1, low: 2 };

/** Message-check results: the riskiest site first so it is read first, sites that could not be scanned last. */
export function sortLinkResults(results: LinkResult[]): LinkResult[] {
  const score = (result: LinkResult) => (result.ok && result.report ? result.report.score : Number.POSITIVE_INFINITY);
  return [...results].sort((a, b) => score(a) - score(b));
}

/** Labels of the most serious problems the scan found, worst first. */
export function topIssues(report: Pick<Report, "issues">, count: number): string[] {
  return [...report.issues]
    .sort((a, b) => (SEVERITY_RANK[a.severity] ?? 3) - (SEVERITY_RANK[b.severity] ?? 3))
    .slice(0, count)
    .map(({ label }) => label);
}

export function shareUrl(path: string, origin: string): string {
  return `${origin}${path}`;
}
