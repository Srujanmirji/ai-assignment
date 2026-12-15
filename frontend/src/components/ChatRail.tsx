import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, Copy, Shield, Trash2, X } from "lucide-react";
import { followUps, shareUrl } from "../reports";
import type { Report } from "../types";
import type { EvidenceTab } from "./FindingsPanel";

export interface Message {
  id: string;
  role: "user" | "bot";
  text: string;
  intent?: string;
  source?: "ai" | "rules";
  notice?: string | null;
  /** A shareable report link the assistant just made. */
  sharePath?: string;
  /** A results page the assistant filled in, so the user can open it. */
  view?: "message" | "compare";
}

const prompts = [
  "Why this trust score?", "What are the security risks?", "Is this website trustworthy?",
  "Explain the failed checks.", "Show the redirect chain.", "What trackers were detected?",
];

const references: Record<string, { tab: EvidenceTab; category?: string }> = {
  explain: { tab: "Overview" }, verdict: { tab: "Overview" }, issues: { tab: "Findings" },
  coverage: { tab: "Overview" }, transport: { tab: "Findings", category: "transport" },
  headers: { tab: "Findings", category: "headers" }, trackers: { tab: "Findings", category: "privacy" },
  redirects: { tab: "Redirect Chain" }, reputation: { tab: "Reputation" }, pages: { tab: "Crawled Pages" },
  contact: { tab: "Overview" }, identity: { tab: "Findings", category: "identity" },
  policies: { tab: "Findings", category: "content" }, evidence: { tab: "Findings" }, scan: { tab: "Overview" },
};

function MessageBody({ text }: { text: string }) {
  return <div className="msg-body">{text.split("\n").filter(Boolean).map((line, index) =>
    <p key={index} className={line.startsWith("- ") ? "msg-item" : undefined}>
      {(line.startsWith("- ") ? line.slice(2) : line).split(/(`[^`]+`)/g).map((part, partIndex) =>
        part.startsWith("`") && part.endsWith("`") ? <code key={partIndex}>{part.slice(1, -1)}</code> : part)}
    </p>)}</div>;
}

function ShareLink({ path }: { path: string }) {
  const url = shareUrl(path, window.location.origin);
  const [copied, setCopied] = useState(false);
  async function copy() {
    try { await navigator.clipboard.writeText(url); setCopied(true); } catch { setCopied(false); }
  }
  return <p className="msg-share small"><a href={url}>{url}</a>
    <button type="button" className="text-link" onClick={() => void copy()}>{copied ? "Copied" : "Copy link"}</button></p>;
}

function FollowUps({ report, messages, busy, submit }: {
  report: Report | null; messages: Message[]; busy: boolean; submit: (text: string) => void;
}) {
  const last = messages.at(-1);
  if (!report || busy || !last || last.role !== "bot" || last.intent === "error") return null;
  const asked = messages.filter(({ role }) => role === "user").map(({ text }) => text);
  const questions = followUps(report, asked);
  if (!questions.length) return null;
  return <div className="msg-followups" role="group" aria-label="Follow-up questions">
    {questions.map((question) => <button type="button" className="chip" key={question} onClick={() => submit(question)}>{question}</button>)}
  </div>;
}

function Prompts({ report, busy, submit }: { report: Report | null; busy: boolean; submit: (text: string) => void }) {
  return <div className="chat-prompts">{(report ? prompts : ["What do you check?"]).map((prompt) =>
    <button type="button" className="chip" key={prompt} disabled={busy} onClick={() => submit(prompt)}>{prompt}</button>)}</div>;
}

export function ChatRail({ dialogRef, messages, busy, report, onSend, onClear, onEvidence, onView }: {
  dialogRef: React.RefObject<HTMLDialogElement | null>;
  messages: Message[];
  busy: boolean;
  report: Report | null;
  onSend: (text: string) => void;
  onClear: () => void;
  onEvidence: (tab: EvidenceTab, category?: string) => void;
  onView: (view: "message" | "compare") => void;
}) {
  const [value, setValue] = useState("");
  const [copied, setCopied] = useState("");
  const [copyStatus, setCopyStatus] = useState("");
  const log = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLInputElement>(null);

  useEffect(() => {
    // Open a new answer at its first line; long replies would otherwise land mid-text.
    const last = log.current?.querySelector<HTMLElement>(".msg:last-of-type");
    if (last && messages.at(-1)?.role === "bot") last.scrollIntoView({ block: "start" });
    else if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages, busy]);

  function submit(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    onSend(trimmed);
    setValue("");
  }

  async function copy(message: Message) {
    try {
      await navigator.clipboard.writeText(message.text);
      setCopied(message.id);
      setCopyStatus("Response copied.");
    } catch {
      setCopyStatus("Copy failed. Select the response to copy it.");
    }
  }

  return <dialog className="drawer chat-drawer" ref={dialogRef} aria-labelledby="chat-title"
    onClose={() => { setCopied(""); setCopyStatus(""); }}>
    <header className="drawer-head">
      <span className="assistant-mark"><Shield size={20}/></span>
      <div><h2 id="chat-title">Security Assistant</h2><p className="small">{report ? report.domain : "No website selected"}</p></div>
      <button type="button" className="icon-button drawer-close" aria-label="Close assistant" onClick={() => dialogRef.current?.close()}><X size={21}/></button>
    </header>
    <div className="chat-log" ref={log} role="log" aria-label="Conversation" tabIndex={0}>
      {!messages.length && <div className="chat-intro"><h3>{report ? "Ask about this scan" : "Investigate a website"}</h3>
        <p>{report ? "Ask how the score was calculated or look into a specific finding." : "Send a domain or start a scan from Analyze. The assistant uses the report to explain what the checks found."}</p></div>}
      {messages.map((message) => {
        const reference = report && message.intent ? references[message.intent] : undefined;
        return <article key={message.id} className={`msg msg-${message.role}`} aria-label={message.role === "user" ? "You" : "Assistant"}>
          <span className="msg-intent">{message.role === "user" ? "You" : message.source === "ai" ? "AI analyst" : message.intent === "error" ? "Assistant" : message.intent === "action" ? "Assistant action" : "Built-in answer"}</span>
          <MessageBody text={message.text}/>
          {message.notice && <p className="msg-notice small">{message.notice}</p>}
          {message.sharePath && <ShareLink path={message.sharePath}/>}
          {message.view && <button type="button" className="text-link" onClick={() => onView(message.view!)}>
            {message.view === "compare" ? "View the full comparison" : "View all link results"} <ArrowRight size={14}/></button>}
          {message.role === "bot" && <div className="msg-actions">
            {reference && <button type="button" className="text-link" onClick={() => onEvidence(reference.tab, reference.category)}>View supporting evidence <ArrowRight size={14}/></button>}
            <button type="button" className="icon-button" aria-label={copied === message.id ? "Response copied" : "Copy response"} onClick={() => void copy(message)}>{copied === message.id ? <Check size={17}/> : <Copy size={17}/>}</button>
          </div>}
        </article>;
      })}
      <FollowUps report={report} messages={messages} busy={busy} submit={submit}/>
      {busy && <p className="chat-pending" role="status">Reviewing the evidence…</p>}
    </div>
    <div className="chat-bottom">
      <span className="sr-only" role="status">{copyStatus}</span>
      {messages.length ? <details className="chat-suggestions"><summary>Suggested questions</summary><Prompts report={report} busy={busy} submit={submit}/></details>
        : <Prompts report={report} busy={busy} submit={submit}/>}
      <form className="chat-form" onSubmit={(event) => { event.preventDefault(); submit(value); }}>
        <label className="sr-only" htmlFor="chat-input">Message the assistant</label>
        <input ref={composer} id="chat-input" value={value} maxLength={2048} placeholder={report ? "Ask about this scan" : "Enter a domain or ask a question"} onChange={(event) => setValue(event.target.value)}/>
        <button className="button primary" type="submit" disabled={!value.trim() || busy} aria-label="Send message"><ArrowRight size={19}/></button>
      </form>
      <button className="text-link clear-chat" type="button" disabled={!messages.length || busy} onClick={() => { composer.current?.focus(); onClear(); }}><Trash2 size={15}/>Clear conversation</button>
    </div>
  </dialog>;
}
