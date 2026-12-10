import { useMemo, useState } from "react";
import type { CheckStatus, Finding, Report } from "../types";
import { STATUS_COLOR, STATUS_LABEL } from "./ScoreDial";

type Filter = "all" | "issues" | "pass" | "unavailable";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All checks" },
  { id: "issues", label: "Failed" },
  { id: "pass", label: "Verified" },
  { id: "unavailable", label: "Unavailable" },
];

function matches(finding: Finding, filter: Filter) {
  if (filter === "all") return true;
  if (filter === "issues") return finding.status === "fail" || finding.status === "partial";
  return finding.status === filter;
}

function Dot({ status }: { status: CheckStatus }) {
  return (
    <span
      className={`dot dot-${status}`}
      style={{ borderColor: STATUS_COLOR[status], background: status === "unavailable" ? "transparent" : STATUS_COLOR[status] }}
      aria-hidden="true"
    />
  );
}

interface Props {
  report: Report;
  activeCategory: string | null;
  onClearCategory: () => void;
}

export function FindingsPanel({ report, activeCategory, onClearCategory }: Props) {
  const [filter, setFilter] = useState<Filter>("all");
  const activeLabel = report.categories.find((c) => c.id === activeCategory)?.label ?? null;

  const rows = useMemo(
    () =>
      report.findings.filter(
        (f) => matches(f, filter) && (!activeCategory || f.category === activeCategory),
      ),
    [report.findings, filter, activeCategory],
  );

  return (
    <section className="panel findings" aria-labelledby="findings-title">
      <header className="panel-head">
        <h2 id="findings-title">Evidence ledger</h2>
        <span className="panel-meta">
          {report.verified_count}/{report.evidence_count} checks produced a verified result
        </span>
      </header>

      <div className="toolbar">
        {FILTERS.map((f) => (
          <button
            key={f.id}
            type="button"
            className={`chip ${filter === f.id ? "is-on" : ""}`}
            aria-pressed={filter === f.id}
            onClick={() => setFilter(f.id)}
          >
            {f.label}
          </button>
        ))}
        {activeLabel && (
          <button type="button" className="chip chip-clear" onClick={onClearCategory}>
            {activeLabel} ✕
          </button>
        )}
      </div>

      {rows.length === 0 ? (
        <p className="empty">No checks match this filter.</p>
      ) : (
        <ol className="ledger">
          {rows.map((f) => (
            <li key={f.id} className={`finding f-${f.status}`}>
              <div className="finding-head">
                <Dot status={f.status} />
                <span className="finding-label">{f.label}</span>
                <span className={`tag tag-${f.status}`}>{STATUS_LABEL[f.status]}</span>
                <span className="finding-points">
                  {f.status === "unavailable" ? "—" : `${f.points}/${f.max_points}`}
                </span>
              </div>
              <p className="evidence">{f.evidence}</p>
              {f.recommendation && f.status !== "pass" && (
                <p className="fix">
                  <span className="fix-key">Fix</span>
                  {f.recommendation}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
