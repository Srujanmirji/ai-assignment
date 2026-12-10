import { useState } from "react";
import { ArrowUpRight, Clock3, Download, RotateCw, Search } from "lucide-react";
import { exportReport, groupByDomain, relativeTime, risk, scanDate, type DomainHistory, type SavedScan } from "../reports";
import { SiteIcon } from "./ScoreDial";

interface Props {
  scans: SavedScan[];
  busy: boolean;
  open: (scan: SavedScan) => void;
  rescan: (scan: SavedScan) => void;
}

function Change({ group }: { group: DomainHistory }) {
  if (!group.previous) return null;
  const delta = group.latest.report.score - group.previous.report.score;
  const since = relativeTime(group.previous.report.scanned_at);
  const text = delta === 0 ? `unchanged since ${since}` : `${delta > 0 ? "up" : "down"} ${Math.abs(delta)} since ${since}`;
  return <span className="small score-change">{text} · {group.count} scans</span>;
}

export function ScanLibrary({ scans, busy, open, rescan }: Props) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("");
  const groups = groupByDomain(scans);
  const matches = groups.filter(({ latest: { report } }) =>
    (!filter || risk(report).label === filter) && report.domain.toLowerCase().includes(query.trim().toLowerCase()));
  return <section className="subpage">
    <div className="page-header"><h1>Scan history</h1>
      <p>Revisit, rescan or download scans saved in this browser. Each site shows its latest result.</p></div>
    <div className="panel library">
      <div className="filters">
        <label className="search-field"><Search size={16} aria-hidden="true"/><span className="sr-only">Search domains</span><input type="search" placeholder="Search domains" value={query} onChange={(event) => setQuery(event.target.value)}/></label>
        <label className="select-field"><span className="sr-only">Filter by risk</span><select value={filter} onChange={(event) => setFilter(event.target.value)}>
          <option value="">All risk levels</option>{[...new Set(groups.map(({ latest }) => risk(latest.report).label))].sort().map((label) => <option key={label}>{label}</option>)}
        </select></label>
      </div>
      {scans.length === 0 ? <div className="empty-library"><Clock3 size={27} aria-hidden="true"/><h2>No scans yet</h2><p>Analyze a website to save its results here.</p><a className="button outline" href="#analyze">Analyze a website <ArrowUpRight size={16} aria-hidden="true"/></a></div>
        : matches.length === 0 ? <p className="empty">No scans match. Try a different domain or risk level.</p>
        : <ul className="scan-list">{matches.map((group) => {
          const { report, session } = group.latest, assessment = risk(report);
          return <li key={session}>
            <button className="scan-record" type="button" disabled={busy} onClick={() => open(group.latest)}>
              <SiteIcon report={report} session={session}/><span><strong>{report.domain}</strong>
                <time className="small" dateTime={report.scanned_at} title={scanDate(report)}>{relativeTime(report.scanned_at)}</time><Change group={group}/></span>
            </button>
            <div className="scan-record-score"><span className={`tag tag-${assessment.tone}`}>Grade {report.grade}</span><strong>{report.score}<span className="small"> / 100</span></strong><span className="small">{assessment.label}</span></div>
            <div className="record-actions">
              <button className="icon-button" type="button" disabled={busy} aria-label={`Rescan ${report.domain}`} onClick={() => rescan(group.latest)}><RotateCw size={18} aria-hidden="true"/></button>
              <button className="icon-button" type="button" aria-label={`Download report for ${report.domain}`} onClick={() => exportReport(report)}><Download size={18} aria-hidden="true"/></button>
            </div>
          </li>;
        })}</ul>}
    </div>
  </section>;
}

export function RecentScans({ scans, busy, open }: Pick<Props, "scans" | "busy" | "open">) {
  if (!scans.length) return null;
  return <section className="recent" aria-labelledby="recent-title">
    <div className="recent-head"><h2 id="recent-title">Recent scans</h2><a className="text-link" href="#history">View history <ArrowUpRight size={16} aria-hidden="true"/></a></div>
    <ul>{groupByDomain(scans).slice(0, 3).map(({ latest: scan }) => <li key={scan.session}>
      <button type="button" className="recent-item" disabled={busy} onClick={() => open(scan)}>
        <strong>{scan.report.domain}</strong><span className={`tag tag-${risk(scan.report).tone}`}>{scan.report.grade}</span>
        <span>{scan.report.score}/100</span><time className="small" dateTime={scan.report.scanned_at} title={scanDate(scan.report)}>{relativeTime(scan.report.scanned_at)}</time>
      </button>
    </li>)}</ul>
  </section>;
}
