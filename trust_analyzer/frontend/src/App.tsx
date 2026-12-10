import { useCallback, useState } from "react";
import { scanUrl, sendChat } from "./api";
import { ChatRail, type Message } from "./components/ChatRail";
import { ScoreDial, CategoryList, STATUS_COLOR } from "./components/ScoreDial";
import { FindingsPanel } from "./components/FindingsPanel";
import { FactsPanel, PagesPanel, RedirectPanel, ReputationPanel } from "./components/EvidencePanels";
import type { Report } from "./types";

const VERDICT: Record<string, string> = {
  A: "Strong, independently verifiable signals.",
  B: "Solid overall, with gaps worth knowing.",
  C: "Mixed signals. Confirm the operator before sharing sensitive data.",
  D: "Weak signals. Avoid credentials and payment details.",
  F: "Little could be verified. Treat it as unsafe until confirmed.",
};

const CHECKS = [
  ["Transport & TLS", 16, "HTTPS, certificate chain, TLS version"],
  ["Policies & contact", 20, "Privacy, terms, about and contact pages"],
  ["Reputation", 18, "RDAP age, Cloudflare, Quad9, Spamhaus, SURBL"],
  ["Redirects & URL", 16, "Chain depth, cross-domain hops, brand bait"],
  ["Security headers", 12, "HSTS, CSP, nosniff, referrer, frame options"],
  ["Identity", 10, "Title, description, org markup, email domain"],
  ["Trackers", 8, "Third-party analytics and ad vendors"],
] as const;

const HELLO: Message = {
  id: "hello",
  role: "bot",
  text:
    "I scan a site and explain what its trust signals actually prove.\n" +
    "Send a domain, then ask `why the score`, `what are the issues`, `check the reputation`, `show the redirects` or `is it safe to use?`\n" +
    "Every answer cites the evidence the check was based on.",
  intent: "intro",
};

let counter = 0;
const nextId = () => `m${++counter}`;

function summary(report: Report): string {
  const failed = report.findings.filter((f) => f.status === "fail").length;
  const unavailable = report.findings.filter((f) => f.status === "unavailable").length;
  return (
    `Scanned ${report.final_url} — ${report.score}/100 (grade ${report.grade}, ${report.confidence} confidence).\n` +
    `${report.verified_count}/${report.evidence_count} checks produced a verified result` +
    (failed ? `; ${failed} failed` : "; nothing failed") +
    (unavailable ? `; ${unavailable} could not run` : "") +
    ".\nAsk `why this score` for the arithmetic behind it."
  );
}

export default function App() {
  const [report, setReport] = useState<Report | null>(null);
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([HELLO]);
  const [chatBusy, setChatBusy] = useState(false);
  const [sessionId] = useState(() => `s-${crypto.randomUUID()}`);

  const runScan = useCallback(
    async (raw: string) => {
      const target = raw.trim();
      if (!target || loading) return;
      setLoading(true);
      setError("");
      try {
        const data = await scanUrl(target, sessionId);
        setReport(data);
        setActive(null);
        setMessages((prev) => [...prev, { id: nextId(), role: "bot", text: summary(data) }]);
      } catch (err) {
        const message = err instanceof Error ? err.message : "Scan failed";
        setError(message);
        setMessages((prev) => [...prev, { id: nextId(), role: "bot", text: message, intent: "error" }]);
      } finally {
        setLoading(false);
      }
    },
    [loading, sessionId],
  );

  const onSend = useCallback(
    async (text: string) => {
      setMessages((prev) => [...prev, { id: nextId(), role: "user", text }]);
      setChatBusy(true);
      try {
        const res = await sendChat(sessionId, text);
        if (res.report) setReport(res.report);
        setMessages((prev) => [...prev, { id: nextId(), role: "bot", text: res.reply, intent: res.intent }]);
      } catch (err) {
        const message = err instanceof Error ? err.message : "The analyst could not answer";
        setMessages((prev) => [...prev, { id: nextId(), role: "bot", text: message, intent: "error" }]);
      } finally {
        setChatBusy(false);
      }
    },
    [sessionId],
  );

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.4">
              <path d="M10 2.2 3.6 4.6v5.1c0 3.5 2.6 6.4 6.4 7.5 3.8-1.1 6.4-4 6.4-7.5V4.6Z" />
              <path d="M7.4 9.9 9.3 12l3.4-4" />
            </svg>
          </span>
          <span className="brand-name">Trust Analyzer</span>
        </div>
        <span className="topbar-note">keyless · evidence first</span>
      </header>

      <div className="workspace">
        <main className="main-col">
          {!report && (
            <section className="hero">
              <p className="kicker">Website trust analysis</p>
              <h1>Read a site&rsquo;s signals before you trust it.</h1>
              <p className="hero-copy">
                One request, one TLS handshake, up to six internal pages and five keyless reputation
                sources. Every verdict shows the evidence it was based on, and checks that could not
                run are excluded from the score rather than held against the site.
              </p>
              <ScanForm value={input} setValue={setInput} onSubmit={runScan} loading={loading} error={error} />
              <ul className="checks">
                {CHECKS.map(([label, cap, detail]) => (
                  <li key={label}>
                    <span className="check-cap">{cap}</span>
                    <div>
                      <p className="check-label">{label}</p>
                      <p className="check-detail">{detail}</p>
                    </div>
                  </li>
                ))}
              </ul>
              <p className="hero-foot">No API keys, no accounts. Scoring is deterministic and reproducible.</p>
            </section>
          )}

          {report && (
            <>
              <form
                className="scanbar"
                onSubmit={(e) => {
                  e.preventDefault();
                  runScan(input);
                }}
              >
                <label className="sr-only" htmlFor="scan-input">
                  Website to scan
                </label>
                <input
                  id="scan-input"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder={report.domain}
                  autoComplete="off"
                  spellCheck={false}
                />
                <button type="submit" className="btn primary" disabled={loading || !input.trim()}>
                  {loading ? "Scanning" : "Scan"}
                </button>
              </form>

              {loading && <div className="progress" role="status" aria-label="Scanning" />}
              {error && <p className="error">{error}</p>}

              <section className="panel score-card" aria-labelledby="score-title">
                <ScoreDial report={report} active={active} onActive={setActive} />
                <div className="score-side">
                  <p className="kicker">{report.host}</p>
                  <h2 id="score-title" className="verdict">{VERDICT[report.grade]}</h2>
                  <p className="score-url">
                    <code>{report.final_url}</code>
                  </p>
                  {report.caps.length > 0 && (
                    <p className="score-cap">
                      Score capped at {report.caps[0].limit}. {report.caps[0].reason}
                    </p>
                  )}
                  <div className="score-stats">
                    <div>
                      <span className="stat-key">Confidence</span>
                      <span className="stat-val">{report.confidence}</span>
                    </div>
                    <div>
                      <span className="stat-key">Verified</span>
                      <span className="stat-val">
                        {report.verified_count}/{report.evidence_count}
                      </span>
                    </div>
                    <div>
                      <span className="stat-key">Unavailable</span>
                      <span className="stat-val">{report.evidence_count - report.verified_count}</span>
                    </div>
                  </div>
                  <CategoryList report={report} active={active} onActive={setActive} />
                  <p className="score-note">
                    Points are normalised over the checks that ran. Select a category to filter the
                    ledger.
                  </p>
                </div>
              </section>

              <FindingsPanel
                report={report}
                activeCategory={active}
                onClearCategory={() => setActive(null)}
              />

              <div className="grid-2">
                <RedirectPanel report={report} />
                <PagesPanel report={report} />
                <ReputationPanel report={report} />
                <FactsPanel report={report} />
              </div>

              <p className="legend">
                {(["pass", "partial", "fail", "unavailable"] as const).map((s) => (
                  <span key={s}>
                    <span className="legend-dot" style={{ background: STATUS_COLOR[s] }} />
                    {{ pass: "Verified", partial: "Partial", fail: "Failed", unavailable: "Unavailable" }[s]}
                  </span>
                ))}
              </p>
            </>
          )}
        </main>

        <aside className="chat-col">
          <ChatRail messages={messages} busy={chatBusy} report={report} onSend={onSend} />
        </aside>
      </div>
    </div>
  );
}

interface FormProps {
  value: string;
  setValue: (v: string) => void;
  onSubmit: (v: string) => void;
  loading: boolean;
  error: string;
}

function ScanForm({ value, setValue, onSubmit, loading, error }: FormProps) {
  return (
    <form
      className="scanbar hero-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(value);
      }}
    >
      <label className="sr-only" htmlFor="url">
        Website to scan
      </label>
      <input
        id="url"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="example.com"
        autoComplete="off"
        spellCheck={false}
        autoFocus
      />
      <button type="submit" className="btn primary" disabled={loading || !value.trim()}>
        {loading ? "Scanning" : "Analyze"}
      </button>
      {error && <p className="error">{error}</p>}
      {loading && <div className="progress" role="status" aria-label="Scanning" />}
    </form>
  );
}
