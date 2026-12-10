import type { ChatReply, Report } from "./types";

async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    return body.error || (typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  } catch {
    return `Request failed (${response.status})`;
  }
}

async function post<T>(path: string, body: Record<string, unknown>, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) throw new Error(await readError(response));
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export function scanUrl(url: string, sessionId: string, signal?: AbortSignal) {
  return post<Report>("/api/scan", { url, session_id: sessionId }, signal);
}

export function sendChat(sessionId: string, message: string, nextSessionId: string, scannedAt?: string) {
  return post<ChatReply>("/api/chat", { session_id: sessionId, message, scanned_at: scannedAt, next_scan_session_id: nextSessionId });
}

export function resetChat(sessionId: string) {
  return post<void>("/api/chat/reset", { session_id: sessionId });
}
