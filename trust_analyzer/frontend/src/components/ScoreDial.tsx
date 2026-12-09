import type { Category, CheckStatus, Report } from "../types";

const SIZE = 268;
const C = SIZE / 2;
const R = 106;
const START = -225;
const SWEEP = 270;

export const STATUS_COLOR: Record<CheckStatus, string> = {
  pass: "var(--ok)",
  partial: "var(--warn)",
  fail: "var(--bad)",
  unavailable: "var(--na)",
};

export const STATUS_LABEL: Record<CheckStatus, string> = {
  pass: "Verified",
  partial: "Partial",
  fail: "Failed",
  unavailable: "Unavailable",
};

function polar(angle: number, r: number) {
  const rad = (angle * Math.PI) / 180;
  return { x: C + r * Math.cos(rad), y: C + r * Math.sin(rad) };
}

function arc(from: number, to: number, r: number) {
  const a = polar(from, r);
  const b = polar(to, r);
  return `M ${a.x.toFixed(2)} ${a.y.toFixed(2)} A ${r} ${r} 0 ${to - from > 180 ? 1 : 0} 1 ${b.x.toFixed(2)} ${b.y.toFixed(2)}`;
}

interface Props {
  report: Report;
  active: string | null;
  onActive: (id: string | null) => void;
}

export function ScoreDial({ report, active, onActive }: Props) {
  const total = report.categories.reduce((sum, c) => sum + c.cap, 0) || 1;
  let cursor = START;
  const segments = report.categories.map((cat: Category) => {
    const span = (cat.cap / total) * SWEEP;
    const from = cursor + 0.9;
    const to = cursor + span - 0.9;
    cursor += span;
    const fraction = cat.available > 0 ? Math.min(1, cat.earned / cat.available) : 0;
    return { cat, from, to: Math.max(to, from + 1), fillTo: from + (to - from) * fraction };
  });

  return (
    <div className="dial-wrap">
      <svg
        className="dial"
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        role="img"
        aria-label={`Trust score ${report.score} out of 100, grade ${report.grade}`}
      >
        <circle cx={C} cy={C} r={R - 16} className="dial-well" />
        {segments.map(({ cat, from, to, fillTo }) => (
          <g key={cat.id}>
            <path d={arc(from, to, R)} className="dial-track" />
            <path
              d={arc(from, Math.max(fillTo, from + 1), R)}
              style={{ stroke: STATUS_COLOR[cat.status] }}
              className={`dial-fill ${active && active !== cat.id ? "is-dim" : ""}`}
            />
            <path
              d={arc(from, to, R)}
              className={`dial-hit ${active === cat.id ? "is-active" : ""}`}
              onClick={() => onActive(active === cat.id ? null : cat.id)}
            >
              <title>{`${cat.label}: ${cat.earned} of ${cat.available} points`}</title>
            </path>
          </g>
        ))}
      </svg>
      <div className="dial-center">
        <div className="dial-score">{report.score}</div>
        <div className="dial-scale">/ 100</div>
        <div className={`grade grade-${report.grade}`}>Grade {report.grade}</div>
      </div>
    </div>
  );
}

export function CategoryList({
  report,
  active,
  onActive,
}: Props) {
  return (
    <ul className="cats" aria-label="Score by category">
      {report.categories.map((cat) => {
        const pct = cat.available > 0 ? Math.round((cat.earned / cat.available) * 100) : 0;
        return (
          <li key={cat.id}>
            <button
              type="button"
              className={`cat ${active === cat.id ? "is-active" : ""}`}
              aria-pressed={active === cat.id}
              onClick={() => onActive(active === cat.id ? null : cat.id)}
            >
              <span className="cat-name">{cat.label}</span>
              <span className="cat-meter" aria-hidden="true">
                <span
                  className="cat-meter-fill"
                  style={{ width: `${pct}%`, background: STATUS_COLOR[cat.status] }}
                />
              </span>
              <span className="cat-points">
                {cat.earned}
                <span className="cat-cap">/{cat.available}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
