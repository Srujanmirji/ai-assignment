import { useRef } from "react";
import type { ReactNode } from "react";
import { BookOpen, Braces, Clock3, MailWarning, Menu, Scale, ScanLine, Settings2, Shield, X } from "lucide-react";

export const pages = [
  { id: "analyze", label: "Analyze", icon: ScanLine },
  { id: "message", label: "Check a message", icon: MailWarning },
  { id: "compare", label: "Compare", icon: Scale },
  { id: "history", label: "Scan History", icon: Clock3 },
  { id: "learn", label: "Learn", icon: BookOpen },
  { id: "api", label: "API Documentation", icon: Braces },
  { id: "settings", label: "Settings", icon: Settings2 },
] as const;

export type Page = typeof pages[number]["id"];

export function currentPage(): Page {
  const hash = window.location.hash.slice(1);
  if (hash === "reports") return "history"; // Reports was merged into history; keep old links working.
  return pages.find((page) => page.id === hash)?.id ?? "analyze";
}

function Brand() {
  return <a className="brand" href="#analyze" aria-label="Trust Analyzer, Analyze">
    <svg viewBox="0 0 40 44" width="34" height="38" aria-hidden="true" fill="none">
      <path d="M20 3C16 6 10 8 4 8v13c0 9 6 15 16 20 10-5 16-11 16-20V8c-6 0-12-2-16-5Z" stroke="currentColor" strokeWidth="2.6"/>
      <path d="M20 10c-3 2-7 3-10 3v8c0 6 4 10 10 13 6-3 10-7 10-13v-8c-3 0-7-1-10-3Z" fill="currentColor" opacity=".2"/>
      <path d="m14 22 4 4 8-9" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
    <span>Trust<span>Analyzer</span></span>
  </a>;
}

function NavLinks({ page, close }: { page: Page; close?: () => void }) {
  return <nav className="nav-links" aria-label="Main navigation">
    {pages.map(({ id, label, icon: Icon }) => (
      <a className={id === "settings" ? "nav-settings" : undefined} key={id} href={`#${id}`}
        aria-current={id === page ? "page" : undefined} onClick={close}>
        <Icon size={19} aria-hidden="true"/>{label}
      </a>
    ))}
  </nav>;
}

export function Shell({ page, children, openAssistant }: { page: Page; children: ReactNode; openAssistant: () => void }) {
  const menu = useRef<HTMLDialogElement>(null);
  return <div className="shell">
    <a className="skip" href="#main-content" onClick={(event) => { event.preventDefault(); document.getElementById("main-content")?.focus(); }}>Skip to content</a>
    <aside className="desktop-nav"><Brand/><NavLinks page={page}/></aside>
    <header className="topbar">
      <div className="mobile-brand">
        <button className="icon-button" type="button" aria-label="Open navigation" aria-haspopup="dialog" onClick={() => menu.current?.showModal()}><Menu size={22}/></button>
        <Brand/>
      </div>
      <button className="button outline assistant-toggle" type="button" onClick={openAssistant} aria-haspopup="dialog"><Shield size={17}/> <span>Assistant</span></button>
    </header>
    <dialog className="drawer nav-drawer" ref={menu} aria-labelledby="navigation-title">
      <div className="drawer-head"><h2 id="navigation-title">Trust Analyzer</h2><button className="icon-button" aria-label="Close navigation" onClick={() => menu.current?.close()}><X size={21}/></button></div>
      <NavLinks page={page} close={() => menu.current?.close()}/>
    </dialog>
    <main className="main" id="main-content" tabIndex={-1}>
      {children}
      <footer className="site-footer"><nav aria-label="About this site">
        <a href="/about">About</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a><a href="/contact">Contact</a>
      </nav></footer>
    </main>
  </div>;
}
