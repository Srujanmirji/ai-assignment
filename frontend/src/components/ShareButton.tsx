import { useState } from "react";
import { Share2 } from "lucide-react";
import { createShare } from "../api";
import { shareUrl } from "../reports";
import type { Report } from "../types";

export function ShareButton({ session, report, disabled }: { session: string; report: Report; disabled: boolean }) {
  const [link, setLink] = useState("");
  const [status, setStatus] = useState("");
  const [working, setWorking] = useState(false);

  async function share() {
    setWorking(true);
    try {
      const { path } = await createShare(session, report.scanned_at);
      const url = shareUrl(path, window.location.origin);
      setLink(url);
      try { await navigator.clipboard.writeText(url); setStatus("Link copied."); }
      catch { setStatus("Copy this link to share it."); }
    } catch (cause) {
      setLink("");
      setStatus(cause instanceof Error ? cause.message : "The link could not be made. Try again.");
    } finally {
      setWorking(false);
    }
  }

  return <>
    <button type="button" className="button outline" disabled={disabled || working} onClick={() => void share()}>
      <Share2 size={17} aria-hidden="true"/>Share link
    </button>
    <p className="share-note small" role="status">
      {status}{link && <> <a href={link}>{link}</a>. Anyone with it can read this report for 30 days.</>}
    </p>
  </>;
}
