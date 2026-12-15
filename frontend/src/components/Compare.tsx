import { useState } from "react";
import { risk } from "../reports";
import type { CheckStatus, CompareResult, ScannedSite } from "../types";

const STATUS_WORD: Record<CheckStatus, string> = { pass: "Passed", partial: "Partial", fail: "Failed", unavailable: "Not checked" };

interface Props {
  result: CompareResult | null;
  busy: boolean;
  error: string;
  onCompare: (a: string, b: string) => void;
  onOpen: (site: ScannedSite) => void;
}

function SiteSummary({ site, label, ahead, onOpen }: { site: ScannedSite; label: string; ahead: boolean; onOpen: (site: ScannedSite) => void }) {
  const assessment = risk(site.report);
  return <div className={`compare-site panel status-${assessment.tone}`}>
    <p className="small">{label}{ahead && <strong className="compare-ahead"> · Higher score</strong>}</p>
    <h3>{site.report.domain}</h3>
    <p className="compare-score"><strong>{site.report.score}</strong><span className="small"> / 100</span></p>
    <p><span className={`tag tag-${assessment.tone}`}>Grade {site.report.grade}</span> <span className="small">{assessment.label}</span></p>
    <button type="button" className="button outline" onClick={() => onOpen(site)}>Open full report</button>
  </div>;
}

function Bar({ earned, available }: { earned: number; available: number }) {
  const width = available ? Math.round((earned / available) * 100) : 0;
  return <span className="compare-bar" aria-hidden="true"><span style={{ width: `${width}%` }}/></span>;
}

export function Compare({ result, busy, error, onCompare, onOpen }: Props) {
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  return <section className="subpage">
    <div className="page-header"><h1>Compare two websites</h1>
      <p>Which of two shops, banks or offers looks more trustworthy? Scan both and see where they differ.</p></div>
    <form className="panel tool-form" onSubmit={(event) => { event.preventDefault(); onCompare(a, b); }}>
      <div className="compare-inputs">
        <div><label htmlFor="compare-a">First website</label>
          <input id="compare-a" value={a} placeholder="example.com" onChange={(event) => setA(event.target.value)} autoComplete="off" spellCheck={false}/></div>
        <div><label htmlFor="compare-b">Second website</label>
          <input id="compare-b" value={b} placeholder="example.org" onChange={(event) => setB(event.target.value)} autoComplete="off" spellCheck={false}/></div>
      </div>
      <div className="tool-actions">
        <button className="button primary" type="submit" disabled={!a.trim() || !b.trim() || busy}>{busy ? "Comparing…" : "Compare"}</button>
      </div>
      {error && <p className="inline-error" role="alert">{error}</p>}
    </form>
    <div role="status" className="sr-only">{busy ? "Comparing the two websites" : result ? "Comparison ready" : ""}</div>
    {result && <section className="tool-results" aria-labelledby="compare-title">
      <h2 id="compare-title">{result.comparison.summary.replaceAll("`", "")}</h2>
      <div className="compare-sites">
        <SiteSummary site={result.a} label="First" ahead={result.comparison.winner === "a"} onOpen={onOpen}/>
        <SiteSummary site={result.b} label="Second" ahead={result.comparison.winner === "b"} onOpen={onOpen}/>
      </div>
      <h3>By category</h3>
      <ul className="compare-categories">{result.comparison.categories.map((category) => <li key={category.id}>
        <span className="compare-label">{category.label}</span>
        <span className="compare-pair"><Bar {...category.a}/><span className="small">{category.a.earned}/{category.a.available}</span></span>
        <span className="compare-pair"><Bar {...category.b}/><span className="small">{category.b.earned}/{category.b.available}</span></span>
        <span className="small compare-edge">{category.edge === "tie" ? "Equal" : `${category.edge === "a" ? result.a.report.domain : result.b.report.domain} ahead`}</span>
      </li>)}</ul>
      <h3>Checks that differ</h3>
      {result.comparison.differences.length ? <div className="table-wrap"><table className="compare-table">
        <caption className="sr-only">Checks where the two websites got different results</caption>
        <thead><tr><th scope="col">Check</th><th scope="col">{result.a.report.domain}</th><th scope="col">{result.b.report.domain}</th></tr></thead>
        <tbody>{result.comparison.differences.map((row) => <tr key={row.id}>
          <th scope="row">{row.label}</th>
          <td>{STATUS_WORD[row.a.status]} <span className="small">{row.a.points}/{row.max_points}</span></td>
          <td>{STATUS_WORD[row.b.status]} <span className="small">{row.b.points}/{row.max_points}</span></td>
        </tr>)}</tbody>
      </table></div> : <p>Every check came out the same for both sites.</p>}
      <p className="small">Both scans ran just now. Scores are most comparable when both sites had the same checks available.</p>
    </section>}
  </section>;
}
