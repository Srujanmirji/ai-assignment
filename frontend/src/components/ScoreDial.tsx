import { useEffect, useState } from "react";
import { Fingerprint, Globe2, Layers3, Link2, LockKeyhole, NotebookText, ShieldCheck, UserRound } from "lucide-react";
import { categoryTone, findingTone, relativeTime, risk, scanDate, TONE_LABEL, verdict, type Tone } from "../reports";
import type { Report } from "../types";

const categoryIcons = {
  transport: LockKeyhole, headers: ShieldCheck, content: NotebookText, identity: UserRound,
  privacy: Layers3, reputation: Fingerprint, redirects: Link2,
};

const labels: Record<string, string> = { headers: "Security Headers", content: "Policies & Contact" };
/** Let a long domain wrap at its dots only, never inside a label such as "trust-analyzer". */
function domainParts(domain: string) {
  return domain.split(".").map((part, index, all) =>
    <span key={index} className="domain-part">{part}{index < all.length - 1 && <>.<wbr/></>}</span>);
}

const scorePath = "M 38 111 A 51 51 0 1 1 112 111";

export function SiteIcon({ report, session }: { report: Report; session: string }) {
  const [failed, setFailed] = useState(false);
  const icon = report.reachable ? `/api/favicon/${encodeURIComponent(session)}` : undefined;
  return <span className="site-icon" aria-hidden="true">
    {icon && !failed ? <img src={icon} width="24" height="24" alt="" referrerPolicy="no-referrer" onError={() => setFailed(true)}/> : <Globe2 size={22}/>}
  </span>;
}

function ScoreDial({ report, animated }: { report: Report; animated: boolean }) {
  const motionQuery = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(() => matchMedia(motionQuery).matches);
  useEffect(() => {
    const preference = matchMedia(motionQuery);
    function update() { setReduced(preference.matches); }
    preference.addEventListener("change", update);
    return () => preference.removeEventListener("change", update);
  }, []);
  const showMotion = animated && !reduced;
  const [display, setDisplay] = useState(showMotion ? 0 : report.score);
  useEffect(() => {
    if (!showMotion || report.score === 0) return;
    let started: number | undefined;
    function count(now: number) {
      started ??= now;
      const progress = Math.min((now - started) / 720, 1);
      setDisplay(Math.round(report.score * (1 - (1 - progress) ** 3)));
      if (progress < 1) frame = requestAnimationFrame(count);
    }
    let frame = requestAnimationFrame(count);
    return () => cancelAnimationFrame(frame);
  }, [report.score, showMotion]);
  const assessment = risk(report);
  return <div className={`score-dial status-${assessment.tone}`} role="img"
    aria-label={`Trust score ${report.score} out of 100, grade ${report.grade}, ${assessment.label.toLowerCase()}`}>
    <svg viewBox="0 0 150 134" aria-hidden="true">
      <path d={scorePath} className="dial-track"/>
      {report.score > 0 && <path d={scorePath} className="dial-fill"
        pathLength={100} strokeDasharray={`${report.score} 101`}/>}
    </svg>
    <div className="dial-center" aria-hidden="true"><strong>{showMotion ? display : report.score}</strong><span>/ 100</span></div>
  </div>;
}

export function ScoreCard({ report, session, animated }: { report: Report; session: string; animated: boolean }) {
  const assessment = risk(report);
  const counts: Record<Tone, number> = { fail: 0, partial: 0, minor: 0, unavailable: 0, pass: 0 };
  report.findings.forEach((finding) => { counts[findingTone(report, finding)] += 1; });
  return <section className={`panel score-card status-${assessment.tone}`} aria-labelledby="score-title">
    <div className="score-main">
      <ScoreDial report={report} animated={animated}/>
      <div className="score-identity">
        <div className="site-title"><SiteIcon report={report} session={session}/><div><p className="small">Trust score</p><h2 id="score-title">{domainParts(report.domain)}</h2></div></div>
        <div className="score-verdict"><span className={`tag tag-${assessment.tone}`}>Grade {report.grade}</span><strong>{assessment.label}</strong></div>
      </div>
    </div>
    <p className="score-advice">{verdict(report)}</p>
    <p className="small score-note">Based on the checks that ran. A score cannot guarantee safety. <a className="inline-link" href="#learn">How scoring works</a></p>
    <div className="score-details">
      <dl className="score-stats">
        <div><dt>How sure we are</dt><dd>{report.confidence}</dd></div>
        <div><dt>Checks completed</dt><dd>{report.verified_count} of {report.evidence_count}</dd></div>
        <div><dt>Scan time</dt><dd>{(report.duration_ms / 1000).toFixed(1)} s</dd></div>
        <div><dt>Scanned</dt><dd><time dateTime={report.scanned_at} title={scanDate(report)}>{relativeTime(report.scanned_at)}</time></dd></div>
      </dl>
      <ul className="score-counts" aria-label="Check outcomes">{(Object.keys(counts) as Tone[]).filter((tone) => counts[tone] || tone === "pass").map((tone) =>
        <li key={tone} className={`status-${tone}`}><span className="status-dot"/><strong>{counts[tone]}</strong> {TONE_LABEL[tone]}</li>)}</ul>
    </div>
  </section>;
}

export function CategoryList({ report, active, onActive }: {
  report: Report; active: string; onActive: (id: string) => void;
}) {
  return <section className="categories" aria-labelledby="category-title">
    <h2 id="category-title">What we checked</h2>
    <ul className="category-grid">
      {report.categories.map((category) => {
        const Icon = categoryIcons[category.id as keyof typeof categoryIcons] ?? ShieldCheck;
        const tone = categoryTone(report, category.id);
        const fraction = category.available ? Math.max(0, Math.min(1, category.earned / category.available)) : 0;
        return <li key={category.id}>
          <button type="button" className={`category-card status-${tone}`} aria-pressed={active === category.id}
            aria-controls="explorer" onClick={() => onActive(category.id)}>
            <span className="category-title"><Icon size={19} aria-hidden="true"/>{labels[category.id] ?? category.label}</span>
            <span className="category-numbers"><strong>{category.earned}</strong><span> / {category.available}</span></span>
            <span className="cat-meter" aria-hidden="true"><span style={{ transform: `scaleX(${fraction})` }}/></span>
            <span className="category-status">{TONE_LABEL[tone]}</span>
          </button>
        </li>;
      })}
    </ul>
  </section>;
}
