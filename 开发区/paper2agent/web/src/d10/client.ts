import { ApiError, request } from "../api";
import type { D10PanelProps } from "./D10Panel";

export type D10Run = D10PanelProps;
export const storageKey = (userId: string) => `d10-run:${userId}`;
export const creationKey = (userId: string) => `d10-create-key:${userId}`;
/** Persist before sending: a dropped response must reuse the same creation key. */
export function getOrCreateCreationKey(storage: Storage, userId: string, newKey: () => string = () => crypto.randomUUID()) {
  const key = storage.getItem(creationKey(userId));
  if (key) return key;
  const fresh = newKey();
  storage.setItem(creationKey(userId), fresh);
  return fresh;
}
export function recordCreatedRun(storage: Storage, userId: string, runId: string) {
  storage.setItem(storageKey(userId), runId);
  storage.removeItem(creationKey(userId));
}
export const createD10Run = (key: string, signal?: AbortSignal) => request<D10Run>("/d10/runs", { method: "POST", body: "{}", headers: { "Idempotency-Key": key }, signal });
export const getD10Run = (runId: string, signal?: AbortSignal) => request<D10Run>(`/d10/runs/${encodeURIComponent(runId)}`, { signal });

/** Stop immediately on inaccessible/auth-expired runs; transient errors retry. */
export function watchD10Run(runId: string, handlers: {
  snapshot: (state: D10Run) => void;
  inaccessible: () => void;
  transient: () => void;
  expired: () => void;
}, fetchRun = getD10Run) {
  const controller = new AbortController();
  let active = true;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const poll = async () => {
    try {
      const value = await fetchRun(runId, controller.signal);
      if (!active) return;
      if (value.run_id !== runId) throw new Error("run ID mismatch");
      handlers.snapshot(value);
      if (["completed", "blocked", "cancelled"].includes(value.status)) return;
    } catch (error) {
      if (!active) return;
      if (error instanceof ApiError && error.status === 404) { handlers.inaccessible(); return; }
      if (error instanceof ApiError && error.status === 401) { handlers.expired(); return; }
      handlers.transient();
    }
    if (active) timer = setTimeout(poll, 1200);
  };
  void poll();
  return () => { active = false; controller.abort(); clearTimeout(timer); };
}
