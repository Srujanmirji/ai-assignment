import { useId, useRef, useState } from "react";
import { ChevronDown, Search } from "lucide-react";
import { byUrgency, findingTone, TONE_LABEL, verdict } from "../reports";
import type { Report } from "../types";
import { FactsPanel, PagesPanel, RedirectPanel, ReputationPanel } from "./EvidencePanels";

export const tabs = ["Overview", "Findings", "Redirect Chain", "Crawled Pages", "Reputation"] as const;
export type EvidenceTab = typeof tabs[number];

export function EvidenceExplorer({ report, tab, onTab, category, onCategory, drilldown }: {
  report: Report; tab: EvidenceTab; onTab: (tab: EvidenceTab) => void; category: string; onCategory: (category: string) => void; drilldown: number;
}) {
  const id = useId();
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const selected = tabs.indexOf(tab);
  return <section className="panel explorer" id="explorer" aria-labelledby="explorer-title">
    <header className="panel-head"><h2 id="explorer-title">Evidence explorer</h2><span className="small">{report.evidence_count} checks</span></header>
    <div className="tabs" role="tablist" aria-label="Evidence views"
      onKeyDown={(event) => {
        const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, Home: -selected, End: tabs.length - selected - 1 };
        if (!(event.key in offsets)) return;
        event.preventDefault();
        const next = (selected + offsets[event.key] + tabs.length) % tabs.length;
        onTab(tabs[next]);
        tabRefs.current[next]?.focus();
      }}>
      {tabs.map((name, index) => <button key={name} type="button" role="tab" id={`${id}-tab-${index}`}
        ref={(node) => { tabRefs.current[index] = node; }} aria-selected={tab === name} tabIndex={tab === name ? 0 : -1}
        aria-controls={`${id}-panel`} onClick={() => onTab(name)}>{name}</button>)}
    </div>
    <div className="tab-panel" role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-tab-${selected}`} tabIndex={0}>
      {tab === "Overview" && <Overview report={report} openFindings={() => { onCategory(""); onTab("Findings"); tabRefs.current[1]?.focus(); }}/>}
      {tab === "Findings" && <FindingRows key={drilldown} report={report} category={category} onCategory={onCategory}/>}
      {tab === "Redirect Chain" && <RedirectPanel report={report}/>}
      {tab === "Crawled Pages" && <PagesPanel report={report}/>}
      {tab === "Reputation" && <ReputationPanel report={report}/>}
    </div>
  </section>;
}

function Overview({ report, openFindings }: { report: Report; openFindings: () => void }) {
  const issues = byUrgency(report, report.findings.filter(({ status }) => status === "fail" || status === "partial"));
  return <div className="overview">
    <p className="overview-verdict">{verdict(report)}</p>
    {report.caps.length > 0 && <p className="notice"><strong>Score capped at {report.caps[0].limit}.</strong> {report.caps[0].reason}</p>}
    <h3>Findings to review</h3>
    {issues.length ? <ul className="overview-list">{issues.slice(0, 4).map((finding) => {
      const tone = findingTone(report, finding);
      return <li key={finding.id}><span className={`tag tag-${tone}`}>{TONE_LABEL[tone]}</span>
        <div><strong>{finding.label}</strong><p>{finding.evidence}</p></div></li>;
    })}</ul> : <p>No failed or partial checks were returned.</p>}
    <button className="button outline" type="button" onClick={openFindings}>Browse all findings</button>
    <div className="overview-facts"><FactsPanel report={report}/></div>
  </div>;
}

function FindingRows({ report, category, onCategory }: {
  report: Report; category: string; onCategory: (category: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [showPassed, setShowPassed] = useState(false);
  const needle = query.trim().toLowerCase();
  const categoryLabel = report.categories.find(({ id }) => id === category)?.label;
  const matching = byUrgency(report, report.findings.filter((finding) => (!category || category === finding.category)
    && [finding.label, finding.evidence, finding.recommendation].some((text) => text.toLowerCase().includes(needle))));
  const passed = matching.filter(({ status }) => status === "pass").length;
  const rows = showPassed ? matching : matching.filter(({ status }) => status !== "pass");
  return <div className="findings-view">
    <div className="filters">
      <label className="search-field"><Search size={16} aria-hidden="true"/><span className="sr-only">Search evidence</span>
        <input type="search" value={query} placeholder="Search evidence" onChange={(event) => setQuery(event.target.value)}/></label>
      <label className="select-field"><span className="sr-only">Category</span><select value={category} onChange={(event) => onCategory(event.target.value)}>
        <option value="">All categories</option>{report.categories.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
      </select></label>
    </div>
    <p className="small result-count" role="status">
      {rows.length} {rows.length === 1 ? "check" : "checks"}{categoryLabel ? ` in ${categoryLabel}` : ""}{showPassed ? "" : rows.length === 1 ? " needs review" : " need review"}
    </p>
    {!rows.length && <p className="empty">{passed ? "Every matching check passed." : "No checks match. Try a different search or category."}</p>}
    <div className="ledger">{rows.map((finding) => {
      const tone = findingTone(report, finding);
      return <details className="finding" key={finding.id}>
        <summary><span className={`status-dot status-${tone}`}/><strong>{finding.label}</strong>
          <span className={`tag tag-${tone}`}>{TONE_LABEL[tone]}</span>
          <span className="finding-points">{finding.status === "unavailable" ? "—" : `${finding.points}/${finding.max_points}`}</span><ChevronDown size={16} aria-hidden="true"/></summary>
        <div className="finding-detail">
          <h3>What we observed</h3>
          <p>{finding.evidence}</p>
          {finding.recommendation && finding.status !== "pass" && <><h3>Fix for the site owner</h3><p>{finding.recommendation}</p></>}
          <details className="raw"><summary>Raw data</summary><pre>{JSON.stringify(finding, null, 2)}</pre></details>
        </div>
      </details>;
    })}</div>
    {passed > 0 && <button className="button outline show-passed" type="button" aria-expanded={showPassed} onClick={() => setShowPassed(!showPassed)}>
      {showPassed ? "Hide passed checks" : `Show ${passed} passed ${passed === 1 ? "check" : "checks"}`}</button>}
  </div>;
}
