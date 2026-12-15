import { useState } from "react";
import { risk, sortLinkResults, topIssues } from "../reports";
import type { LinkResult, ScannedSite } from "../types";

interface Props {
  results: LinkResult[] | null;
  skipped: number;
  busy: boolean;
  error: string;
  onCheck: (text: string) => void;
  onOpen: (site: ScannedSite) => void;
}

function LinkCard({ result, onOpen }: { result: LinkResult; onOpen: (site: ScannedSite) => void }) {
  if (!result.ok || !result.report || !result.session) {
    return <li className="link-card link-card-failed">
      <div><h3>{result.url}</h3><p className="small">Could not be scanned: {result.error}</p></div>
    </li>;
  }
  const { report, session } = result;
  const assessment = risk(report);
  const issues = topIssues(report, 2);
  return <li className={`link-card status-${assessment.tone}`}>
    <div className="link-card-main">
      <h3>{report.domain}</h3>
      <p className="small">{result.url}</p>
      <p>{issues.length ? `Main concerns: ${issues.join("; ")}.`
        : report.caps.length ? `Score capped at ${report.caps[0].limit}: ${report.caps[0].reason}.`
        : "No failed or partial checks."}</p>
    </div>
    <div className="link-card-score">
      <span className={`tag tag-${assessment.tone}`}>Grade {report.grade}</span>
      <strong>{report.score}<span className="small"> / 100</span></strong>
      <span className="small">{assessment.label}</span>
    </div>
    <button type="button" className="button outline" onClick={() => onOpen({ report, session })}>Open full report</button>
  </li>;
}

export function MessageCheck({ results, skipped, busy, error, onCheck, onOpen }: Props) {
  const [text, setText] = useState("");
  const sorted = results ? sortLinkResults(results) : [];
  return <section className="subpage">
    <div className="page-header"><h1>Check a message</h1>
      <p>Got a text or email with a link you do not trust? Paste it here and every link in it is scanned.</p></div>
    <form className="panel tool-form" onSubmit={(event) => { event.preventDefault(); onCheck(text); }}>
      <label htmlFor="message-text">Message or email text</label>
      <textarea id="message-text" rows={6} maxLength={4000} value={text} placeholder="Paste the message here, links included."
        onChange={(event) => setText(event.target.value)}/>
      <p className="small">The text is only used to find the links, up to five, and is not kept.</p>
      <div className="tool-actions">
        <button className="button primary" type="submit" disabled={!text.trim() || busy}>{busy ? "Checking links…" : "Check links"}</button>
      </div>
      {error && <p className="inline-error" role="alert">{error}</p>}
    </form>
    <div role="status" className="sr-only">{busy ? "Checking links" : results ? `${results.length} links checked` : ""}</div>
    {results && <section className="tool-results" aria-labelledby="link-results-title">
      <h2 id="link-results-title">{results.length} link{results.length === 1 ? "" : "s"} found</h2>
      <ul className="link-list">{sorted.map((result) => <LinkCard key={result.url} result={result} onOpen={onOpen}/>)}</ul>
      {skipped > 0 && <p className="small">{skipped} more link{skipped === 1 ? " was" : "s were"} not checked. Only the first five are scanned.</p>}
      <p className="small">A scan cannot prove a message is genuine. Do not enter passwords or payment details from a link you did not expect.</p>
    </section>}
  </section>;
}
