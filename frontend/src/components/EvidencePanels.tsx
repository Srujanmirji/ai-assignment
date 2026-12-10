import type { Report } from "../types";

const SOURCE_LABEL: Record<string, string> = {
  age: "RDAP registration",
  cloudflare: "Cloudflare 1.1.1.2",
  quad9: "Quad9 9.9.9.9",
  spamhaus: "Spamhaus DBL",
  surbl: "SURBL",
};

export function RedirectPanel({ report }: { report: Report }) {
  return (
    <section className="panel" aria-labelledby="redirect-title">
      <header className="panel-head">
        <h2 id="redirect-title">Redirect chain</h2>
        <span className="panel-meta">{report.redirects.length} hop(s)</span>
      </header>
      {report.redirects.length === 0 ? (
        <p className="empty">No redirect hops were recorded.</p>
      ) : (
        <ol className="chain">
          {report.redirects.map((hop, index) => (
            <li key={`${hop.url}-${index}`}>
              <div className="chain-row">
                <span className="chain-step">{String(index + 1).padStart(2, "0")}</span>
                <code className="chain-url">{hop.url}</code>
                <span className={`code code-${hop.status >= 400 ? "bad" : hop.status >= 300 ? "warn" : "ok"}`}>
                  {hop.status}
                </span>
              </div>
              {hop.location && <p className="chain-note"><code>{hop.location}</code></p>}
              {hop.note && <p className="chain-note">{hop.note}</p>}
            </li>
          ))}
          <li>
            <div className="chain-row">
              <span className="chain-step">{String(report.redirects.length + 1).padStart(2, "0")}</span>
              <code className="chain-url">{report.final_url}</code>
              <span className="code code-final">final</span>
            </div>
          </li>
        </ol>
      )}
    </section>
  );
}

export function PagesPanel({ report }: { report: Report }) {
  return (
    <section className="panel" aria-labelledby="pages-title">
      <header className="panel-head">
        <h2 id="pages-title">Crawled pages</h2>
        <span className="panel-meta">{report.pages.length} fetched</span>
      </header>
      {report.pages.length === 0 ? (
        <p className="empty">No sub-page was crawled for this scan.</p>
      ) : (
        <ul className="pages">
          {report.pages.map((page) => (
            <li key={`${page.kind}-${page.url}`}>
              <div className="page-row">
                <span className="page-kind">{page.kind}</span>
                <code className="page-url">{new URL(page.url).pathname}</code>
                <span className="page-meta">
                  {page.error ? "error" : `HTTP ${page.status}`}
                  {!page.error && ` · ${page.chars.toLocaleString()} chars`}
                  {!page.error && !page.relevant && " · not counted"}
                </span>
              </div>
              <p className="page-via">
                {page.error ? page.error : `${page.title || "untitled"} — ${page.discovered_via === "link" ? "linked from the homepage" : "found by probing a common path"}`}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function ReputationPanel({ report }: { report: Report }) {
  const entries = Object.entries(report.meta.reputation ?? {});
  return (
    <section className="panel" aria-labelledby="reputation-title">
      <header className="panel-head">
        <h2 id="reputation-title">Reputation sources</h2>
        <span className="panel-meta">keyless</span>
      </header>
      {entries.length === 0 ? (
        <p className="empty">No reputation source ran for this scan.</p>
      ) : (
        <ul className="reputation">
          {entries.map(([key, entry]) => (
            <li key={key}>
              <div className="rep-row">
                <span className="rep-name">{SOURCE_LABEL[key] ?? key}</span>
                <span className={`tag ${entry.available ? "tag-pass" : "tag-unavailable"}`}>
                  {entry.available ? "Answered" : "Unavailable"}
                </span>
              </div>
              <p className="rep-summary">{entry.summary}</p>
              <p className="evidence">{entry.evidence}</p>
              {Object.keys(entry.data).length > 0 && <details><summary>Source data</summary><pre>{JSON.stringify(entry.data, null, 2)}</pre></details>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function FactsPanel({ report }: { report: Report }) {
  const tls = report.meta.tls;
  const contact = report.meta.contact ?? { emails: [], phones: [], addresses: [] };
  const home = report.meta.home;
  return (
    <section className="panel" aria-labelledby="facts-title">
      <header className="panel-head">
        <h2 id="facts-title">Site facts</h2>
        <span className="panel-meta">{report.duration_ms.toLocaleString()} ms</span>
      </header>
      <dl className="facts">
        <div>
          <dt>Resolved address</dt>
          <dd>{home?.resolved_ip || "not resolved"}</dd>
        </div>
        <div>
          <dt>HTTP status</dt>
          <dd>{home?.error ? `error: ${home.error}` : String(home?.status ?? "unknown")}</dd>
        </div>
        <div>
          <dt>TLS</dt>
          <dd>
            {tls?.ok
              ? `${tls.version} · ${tls.issuer} · ${tls.days_left} day(s) left`
              : tls?.error || "no handshake"}
          </dd>
        </div>
        <div>
          <dt>Contact</dt>
          <dd>
            {[...contact.emails, ...contact.phones, ...contact.addresses].join(" · ") || "none found"}
          </dd>
        </div>
        <div>
          <dt>Trackers</dt>
          <dd>{report.meta.trackers?.join(", ") || "none detected"}</dd>
        </div>
        <div>
          <dt>Scanned</dt>
          <dd>{new Date(report.scanned_at).toLocaleString()}</dd>
        </div>
      </dl>
    </section>
  );
}
