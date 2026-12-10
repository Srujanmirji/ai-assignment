import { deepEqual, equal } from "node:assert/strict";
import test from "node:test";
import { HISTORY_KEY, readScans, retainScans, writeScans } from "../src/reports.ts";

const day = 24 * 60 * 60 * 1000;
function saved(session, timestamp) {
  return { session, report: { scanned_at: new Date(timestamp).toISOString(), domain: "example.com" } };
}

function useStorage(context, entries) {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const storage = new Map(entries);
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: (key) => storage.delete(key),
  } });
  context.after(() => {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else delete globalThis.localStorage;
  });
  return storage;
}

test("history keeps the latest 50 records within 30 days and rejects invalid timestamps", () => {
  const now = Date.UTC(2026, 11, 10);
  const scans = Array.from({ length: 52 }, (_, index) => saved(String(index), now - index * 1000));
  const stale = saved("expired", now - 30 * day);
  const future = saved("future", now + day);
  const invalid = { session: "invalid", report: { scanned_at: "not a date" } };
  deepEqual(retainScans([stale, future, invalid, ...scans], now), scans.slice(0, 50));
});

test("legacy saved scans are migrated in place while recent evidence remains unchanged", (context) => {
  const now = Date.now();
  const recent = saved("recent", now - day);
  const stale = saved("expired", now - 31 * day);
  const storage = useStorage(context, [[HISTORY_KEY, JSON.stringify([recent, stale])]]);
  deepEqual(readScans(), [recent]);
  deepEqual(JSON.parse(storage.get(HISTORY_KEY)), [recent]);
  equal(writeScans([recent, stale]), true);
  deepEqual(JSON.parse(storage.get(HISTORY_KEY)), [recent]);
});

test("corrupt legacy history is cleared safely", (context) => {
  const storage = useStorage(context, [[HISTORY_KEY, "{corrupt json"]]);
  deepEqual(readScans(), []);
  equal(storage.has(HISTORY_KEY), false);
});
