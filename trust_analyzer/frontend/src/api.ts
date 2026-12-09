import type { ChatReply, Report } from "./types";

async function readError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    return body.error || body.detail || `Request failed (${res.status})`;
  } catch {
    return `Request failed (${res.status})`;
  }
}

export async function scanUrl(url: string, sessionId?: string): Promise<Report> {
  const res = await fetch("/api/scan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, session_id: sessionId }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return (await res.json()) as Report;
}

export async function sendChat(sessionId: string, message: string): Promise<ChatReply> {
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return (await res.json()) as ChatReply;
}
