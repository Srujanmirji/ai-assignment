import { useEffect, useRef, useState } from "react";
import type { Report } from "../types";

export interface Message {
  id: string;
  role: "user" | "bot";
  text: string;
  intent?: string;
}

function Inline({ text }: { text: string }) {
  return (
    <>
      {text.split(/(`[^`]+`)/g).map((part, i) =>
        part.startsWith("`") && part.endsWith("`") ? (
          <code key={i}>{part.slice(1, -1)}</code>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  );
}

function Body({ text }: { text: string }) {
  const lines = text.split("\n");
  return (
    <div className="msg-body">
      {lines.map((line, i) =>
        line.startsWith("- ") ? (
          <p className="msg-item" key={i}>
            <span className="msg-bullet" aria-hidden="true" />
            <Inline text={line.slice(2)} />
          </p>
        ) : (
          <p key={i}>
            <Inline text={line} />
          </p>
        ),
      )}
    </div>
  );
}

interface Props {
  messages: Message[];
  busy: boolean;
  report: Report | null;
  onSend: (text: string) => void;
}

export function ChatRail({ messages, busy, report, onSend }: Props) {
  const [value, setValue] = useState("");
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, busy]);

  const prompts = report
    ? ["Why this score?", "What are the issues?", "Check the reputation", "Show the redirects", "Is it safe to use?"]
    : ["What do you check?", "Scan example.com"];

  function submit(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    onSend(trimmed);
    setValue("");
  }

  return (
    <section className="chat" aria-labelledby="chat-title">
      <header className="chat-head">
        <h2 id="chat-title">Analyst</h2>
        <span className="chat-context">
          {report ? `${report.domain} · ${report.score}/100` : "no scan in context"}
        </span>
      </header>

      <div className="chat-log" ref={logRef} aria-live="polite" aria-relevant="additions">
        {messages.map((m) => (
          <article key={m.id} className={`msg msg-${m.role}`}>
            {m.role === "bot" && m.intent && m.intent !== "chat" && (
              <span className="msg-intent">{m.intent}</span>
            )}
            <Body text={m.text} />
          </article>
        ))}
        {busy && (
          <article className="msg msg-bot">
            <p className="msg-pending">Working through the evidence</p>
          </article>
        )}
      </div>

      <div className="chat-prompts">
        {prompts.map((p) => (
          <button key={p} type="button" className="chip" onClick={() => submit(p)} disabled={busy}>
            {p}
          </button>
        ))}
      </div>

      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          submit(value);
        }}
      >
        <label className="sr-only" htmlFor="chat-input">
          Ask about the scan or enter a domain
        </label>
        <input
          id="chat-input"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder={report ? `Ask about ${report.domain}` : "example.com"}
          autoComplete="off"
          spellCheck={false}
        />
        <button type="submit" className="btn send" disabled={busy || !value.trim()}>
          Send
        </button>
      </form>
    </section>
  );
}
