import { Component, lazy, Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowRight, Download, RotateCw, Shield, ShieldCheck } from "lucide-react";
import { resetChat, scanUrl, sendChat } from "./api";
import { ChatRail, type Message } from "./components/ChatRail";
import { EvidenceExplorer, type EvidenceTab } from "./components/FindingsPanel";
import { ApiDocumentation, Learn, Settings } from "./components/Information";
import { Capabilities, ScanForm } from "./components/ScanForm";
import { RecentScans, ScanLibrary } from "./components/ScanLibrary";
import { CategoryList, ScoreCard } from "./components/ScoreDial";
import { currentPage, Shell, type Page } from "./components/Shell";
import { Terrain } from "./components/Terrain";
import { exportReport, friendlyError, HISTORY_KEY, MOTION_KEY, motionPreference, newSession, readScans, retainScans, scanTarget, writeScans, type SavedScan } from "./reports";

const Globe = lazy(() => import("./components/Globe"));

/** The globe is decoration: if its chunk fails to load, drop it instead of blanking the app. */
class Optional extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? null : this.props.children; }
}

export default function App() {
  const [page, setPage] = useState(currentPage);
  const [scans, setScans] = useState(readScans);
  const [active, setActive] = useState<SavedScan | null>(null);
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [storageError, setStorageError] = useState("");
  const [loading, setLoading] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  const [animated, setAnimated] = useState(motionPreference);
  const [tab, setTab] = useState<EvidenceTab>("Overview");
  const [category, setCategory] = useState("");
  const [drilldown, setDrilldown] = useState(0);
  const [messages, setMessages] = useState<Message[]>([]);
  const [ambientSession] = useState(newSession);
  const assistant = useRef<HTMLDialogElement>(null);
  const evidenceFocus = useRef(false);
  const resultFocus = useRef(false);
  const operation = useRef(false);
  const scanAbort = useRef<AbortController | null>(null);
  const scanList = useRef(scans);
  const busy = loading || chatBusy;
  const report = active?.report ?? null;

  useEffect(() => {
    function onHash() { setPage(currentPage()); }
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    function pruneHistory() {
      if (document.hidden) return;
      const retained = retainScans(scanList.current);
      if (retained.length === scanList.current.length) return;
      scanList.current = retained;
      setScans(retained);
      writeScans(retained);
    }
    function refreshHistory(event: StorageEvent) {
      if (event.key !== HISTORY_KEY && event.key !== null) return;
      const current = readScans();
      scanList.current = current;
      setScans(current);
    }
    document.addEventListener("visibilitychange", pruneHistory);
    window.addEventListener("storage", refreshHistory);
    return () => {
      document.removeEventListener("visibilitychange", pruneHistory);
      window.removeEventListener("storage", refreshHistory);
    };
  }, []);

  useEffect(() => {
    if (page !== "analyze" || !active) return;
    if (evidenceFocus.current) {
      evidenceFocus.current = false;
      document.querySelector<HTMLElement>("#explorer [aria-selected=true]")?.focus();
    } else if (resultFocus.current && !assistant.current?.open) {
      resultFocus.current = false;
      document.getElementById("scan-result-heading")?.focus();
    }
  }, [page, active, category, tab]);

  function navigate(next: Page) {
    if (currentPage() !== next) window.location.hash = next;
    setPage(next);
    if (page !== next) window.scrollTo(0, 0);
  }

  function openScan(scan: SavedScan) {
    resultFocus.current = !assistant.current?.open;
    if (active?.session !== scan.session) setMessages([]);
    setActive(scan);
    setTab("Overview");
    setCategory("");
    setValue(scan.report.url);
    setError("");
    navigate("analyze");
  }

  function remember(scan: SavedScan) {
    const next = retainScans([scan, ...scanList.current]);
    scanList.current = next;
    setScans(next);
    setStorageError(writeScans(next) ? "" : "Browser storage is unavailable. This scan will be available until you leave the page.");
    openScan(scan);
  }

  async function runScan(raw: string) {
    if (operation.current) return;
    let target: string;
    try { target = scanTarget(raw); }
    catch (cause) { setError((cause as Error).message); return; }
    const session = newSession();
    const controller = new AbortController();
    scanAbort.current = controller;
    operation.current = true;
    setValue(target);
    setError("");
    setLoading(true);
    navigate("analyze");
    try {
      const data = await scanUrl(target, session, controller.signal);
      remember({ session, report: data });
    } catch (cause) {
      if (controller.signal.aborted) setError("Scan cancelled.");
      else setError(cause instanceof Error ? friendlyError(cause.message, target) : "Analysis failed. Try again.");
    } finally {
      scanAbort.current = null;
      operation.current = false;
      setLoading(false);
    }
  }

  async function ask(text: string) {
    if (operation.current) return;
    operation.current = true;
    setChatBusy(true);
    const question: Message = { id: newSession(), role: "user", text };
    const next = newSession();
    setMessages((previous) => [...previous, question]);
    try {
      const answer = await sendChat(active?.session ?? ambientSession, text, next, report?.scanned_at);
      const message: Message = { id: newSession(), role: "bot", text: answer.reply, intent: answer.intent, source: answer.source, notice: answer.notice };
      if (answer.report) {
        remember({ session: next, report: answer.report });
        setMessages([question, message]);
      } else {
        setMessages((previous) => [...previous, message]);
      }
    } catch (cause) {
      setMessages((previous) => [...previous, { id: newSession(), role: "bot", intent: "error",
        text: cause instanceof Error ? cause.message : "The assistant could not answer. Try again." }]);
    } finally {
      operation.current = false;
      setChatBusy(false);
    }
  }

  async function clearChat() {
    if (operation.current) return;
    operation.current = true;
    setChatBusy(true);
    try {
      await resetChat(active?.session ?? ambientSession);
      setMessages([]);
    } catch {
      setMessages((previous) => [...previous, { id: newSession(), role: "bot", intent: "error", text: "The conversation could not be cleared. Try again." }]);
    } finally {
      operation.current = false;
      setChatBusy(false);
    }
  }

  function showEvidence(nextTab: EvidenceTab, nextCategory = "") {
    assistant.current?.close();
    navigate("analyze");
    setCategory(nextCategory);
    setTab(nextTab);
    setDrilldown((version) => version + 1);
    evidenceFocus.current = true;
    requestAnimationFrame(() => {
      if (!evidenceFocus.current) return;
      evidenceFocus.current = false;
      document.querySelector<HTMLElement>("#explorer [aria-selected=true]")?.focus();
    });
  }

  function selectMotion(enabled: boolean) {
    setAnimated(enabled);
    try { localStorage.setItem(MOTION_KEY, enabled ? "on" : "off"); return true; }
    catch { return false; }
  }

  function clearHistory() {
    if (!writeScans([])) return false;
    scanList.current = [];
    setScans([]);
    setStorageError("");
    return true;
  }

  return <div data-motion={animated ? "on" : "off"}>
    <Shell page={page} openAssistant={() => assistant.current?.showModal()}>
      {page === "analyze" && <div className="analysis">
        <Terrain/>
        <section className={report ? "hero hero-compact" : "hero"} aria-labelledby="hero-title">
          <div className="hero-content">
            {report ? <h1 id="hero-title">Check another website</h1> : <>
              <h1 id="hero-title">Analyze any website.<span>Understand its risks.</span></h1>
              <p>Inspect security, privacy, and reputation signals. See the evidence behind every result.</p>
              <Capabilities/>
            </>}
            <ScanForm value={value} setValue={(next) => { setValue(next); setError(""); }} onSubmit={() => void runScan(value)}
              onCancel={() => scanAbort.current?.abort()} loading={loading} disabled={chatBusy} error={error}/>
          </div>
          {!report && <Optional><Suspense fallback={<div className="globe globe-loading" aria-hidden="true"/>}><Globe motion={animated}/></Suspense></Optional>}
        </section>
        {storageError && <p className="notice" role="status">{storageError}</p>}
        {report && active ? <div className="results" key={active.session}>
          <div className="section-head"><h2 id="scan-result-heading" tabIndex={-1}><ShieldCheck size={22} aria-hidden="true"/>Scan results</h2>
            <div className="section-actions">
              <button type="button" className="button outline" disabled={busy} onClick={() => void runScan(report.url)}><RotateCw size={17} aria-hidden="true"/>Rescan</button>
              <button type="button" className="button outline" onClick={() => exportReport(report)}><Download size={17} aria-hidden="true"/>Download report</button>
            </div></div>
          <div className="result-lead">
            <ScoreCard report={report} session={active.session} animated={animated}/>
            <section className="assistant-card" aria-labelledby="report-assistant-title">
              <h3 id="report-assistant-title"><Shield size={18} aria-hidden="true"/> Security Assistant</h3>
              <p>Ask a follow-up about {report.domain}, such as whether it's safe to sign in or pay here.</p>
              <button className="text-link" type="button" onClick={() => assistant.current?.showModal()} aria-haspopup="dialog">
                Open assistant <ArrowRight size={16} aria-hidden="true"/>
              </button>
            </section>
          </div>
          <CategoryList report={report} active={category} onActive={(id) => showEvidence("Findings", category === id ? "" : id)}/>
          <EvidenceExplorer report={report} tab={tab} onTab={setTab} category={category} onCategory={setCategory} drilldown={drilldown}/>
        </div> : null}
        <RecentScans scans={scans} open={openScan} busy={busy}/>
      </div>}
      {page === "history" && <ScanLibrary scans={scans} busy={busy} open={openScan} rescan={(scan) => void runScan(scan.report.url)}/>}
      {page === "learn" && <Learn/>}
      {page === "api" && <ApiDocumentation/>}
      {page === "settings" && <Settings animated={animated} setAnimated={selectMotion} scanCount={scans.length} clear={clearHistory}/>}
    </Shell>
    <ChatRail dialogRef={assistant} messages={messages} busy={busy} report={report} onSend={(text) => void ask(text)}
      onClear={() => void clearChat()} onEvidence={showEvidence}/>
  </div>;
}
