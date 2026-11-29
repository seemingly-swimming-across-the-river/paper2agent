import { afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest";
import type { D10Run } from "./client";

let storageKey: typeof import("./client").storageKey;
let watchD10Run: typeof import("./client").watchD10Run;
let ApiError: typeof import("../api").ApiError;
let createD10Run: typeof import("./client").createD10Run;
let getD10Run: typeof import("./client").getD10Run;
let creationKey: typeof import("./client").creationKey;
let getOrCreateCreationKey: typeof import("./client").getOrCreateCreationKey;
let recordCreatedRun: typeof import("./client").recordCreatedRun;
const transport = vi.fn();
beforeAll(async () => {
  vi.stubGlobal("location", { search: "?mode=api" });
  vi.stubGlobal("window", new EventTarget());
  vi.stubGlobal("fetch", transport);
  ({ storageKey, watchD10Run, createD10Run, getD10Run, creationKey, getOrCreateCreationKey, recordCreatedRun } = await import("./client"));
  ({ ApiError } = await import("../api"));
});

const run: D10Run = { run_id: "one", status: "failed_awaiting_repair", request_id: "req", revision: 1, round: 2, driver_source: "codex_dialogue_simulation", model_calls: 0, api_cost: 0 };
const handlers = () => ({ snapshot: vi.fn(), inaccessible: vi.fn(), transient: vi.fn(), expired: vi.fn() });
beforeEach(() => { vi.useFakeTimers(); transport.mockReset(); });
afterEach(() => vi.useRealTimers());
test("session keys differ for different accounts", () => expect(storageKey("A")).not.toBe(storageKey("B")));
test("create and read use authenticated same-origin endpoints with empty create body", async () => {
  transport.mockImplementation(() => Promise.resolve(new Response(JSON.stringify(run), { status: 200 })));
  await createD10Run("key-A"); await getD10Run("a/b");
  expect(transport.mock.calls[0][0]).toBe("/api/v1/d10/runs");
  expect(transport.mock.calls[0][1]).toMatchObject({ method: "POST", body: "{}", credentials: "same-origin", headers: { "Idempotency-Key": "key-A" } });
  expect(transport.mock.calls[1][0]).toBe("/api/v1/d10/runs/a%2Fb");
});
test("uncertain result reuses persisted key across retries and accounts; success clears only that key", () => {
  const values = new Map<string, string>();
  const storage = { getItem: (k: string) => values.get(k) ?? null, setItem: (k: string, v: string) => { values.set(k, v); }, removeItem: (k: string) => { values.delete(k); } } as Storage;
  const next = vi.fn().mockReturnValueOnce("key-A").mockReturnValueOnce("key-B");
  expect(getOrCreateCreationKey(storage, "A", next)).toBe("key-A");
  expect(getOrCreateCreationKey(storage, "A", next)).toBe("key-A");
  expect(getOrCreateCreationKey(storage, "B", next)).toBe("key-B");
  expect(next).toHaveBeenCalledTimes(2);
  recordCreatedRun(storage, "A", "run-A");
  expect(storage.getItem(storageKey("A"))).toBe("run-A");
  expect(storage.getItem(creationKey("A"))).toBeNull();
  expect(storage.getItem(creationKey("B"))).toBe("key-B");
});
test("storage failure before request does not produce an unpersisted key", () => {
  const storage = { getItem: () => null, setItem: () => { throw new Error("storage denied"); } } as unknown as Storage;
  expect(() => getOrCreateCreationKey(storage, "A", () => "key-A")).toThrow("storage denied");
});
test("uncertain network result causes no automatic retry and explicit retry uses the same key", async () => {
  transport.mockRejectedValueOnce(new TypeError("network lost")).mockImplementationOnce(() => Promise.resolve(new Response(JSON.stringify(run), { status: 201 })));
  await expect(createD10Run("saved-key")).rejects.toThrow("network lost");
  expect(transport).toHaveBeenCalledTimes(1);
  await createD10Run("saved-key");
  expect(transport).toHaveBeenCalledTimes(2);
  expect(transport.mock.calls.map((call) => call[1].headers["Idempotency-Key"])).toEqual(["saved-key", "saved-key"]);
});
test("failure awaiting repair continues polling, and completed stops", async () => {
  const h = handlers(), fetch = vi.fn().mockResolvedValueOnce(run).mockResolvedValueOnce({ ...run, status: "completed" });
  const stop = watchD10Run("one", h, fetch); await vi.advanceTimersByTimeAsync(1200);
  expect(fetch).toHaveBeenCalledTimes(2); expect(h.snapshot).toHaveBeenCalledTimes(2);
  await vi.advanceTimersByTimeAsync(5000); expect(fetch).toHaveBeenCalledTimes(2); stop();
});
test.each([401, 404])("%i stops polling and invokes appropriate handler", async (status) => {
  const h = handlers(), fetch = vi.fn().mockRejectedValue(new ApiError(status, { message: "no access" }));
  const stop = watchD10Run("one", h, fetch); await vi.advanceTimersByTimeAsync(5000);
  expect(fetch).toHaveBeenCalledTimes(1); expect(status === 401 ? h.expired : h.inaccessible).toHaveBeenCalledOnce(); stop();
});
test("stopping old account watcher ignores a late result", async () => {
  const h = handlers(); let resolve!: (value: D10Run) => void;
  const fetch = vi.fn(() => new Promise<D10Run>((r) => { resolve = r; }));
  const stop = watchD10Run("one", h, fetch); stop(); resolve(run); await vi.advanceTimersByTimeAsync(5000);
  expect(h.snapshot).not.toHaveBeenCalled(); expect(fetch).toHaveBeenCalledTimes(1);
});
test("temporary errors retry and mismatched run is never shown", async () => {
  const h = handlers(), fetch = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ ...run, run_id: "other" }).mockResolvedValueOnce(run);
  const stop = watchD10Run("one", h, fetch); await vi.advanceTimersByTimeAsync(2400);
  expect(h.transient).toHaveBeenCalledTimes(2); expect(h.snapshot).toHaveBeenCalledOnce(); stop();
});
