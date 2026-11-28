import { beforeEach, afterEach, test, expect, vi } from "vitest";
import type { Event as StageEvent, Status } from "./types";
class FakeSource {
  static instances: FakeSource[] = [];
  onopen: (() => void) | null = null;
  onerror: (() => unknown) | null = null;
  listeners = new Map<string, (event: { data: string }) => void>();
  closed = false;
  constructor(public url: string) {
    FakeSource.instances.push(this);
  }
  addEventListener(name: string, listener: (event: { data: string }) => void) {
    this.listeners.set(name, listener);
  }
  close() {
    this.closed = true;
  }
  emit(event: StageEvent) {
    this.listeners.get("stage")?.({ data: JSON.stringify(event) });
  }
}
beforeEach(() => {
  vi.resetModules();
  vi.useFakeTimers();
  FakeSource.instances = [];
  vi.stubGlobal("location", { search: "?mode=api" });
  vi.stubGlobal("EventSource", FakeSource);
  vi.stubGlobal("window", new EventTarget());
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
const event = (id: number): StageEvent => ({
  event_id: id,
  task_id: "task",
  stage: "intake",
  status: "running",
  message: "demo",
  timestamp: "2026-11-29T00:00:00Z",
  revision: 1,
  schema_version: "1.0.0",
});
test("raw upload preserves binary body and maps body field errors", async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValue(new Response(JSON.stringify({ artifact_id: "file" })));
  vi.stubGlobal("fetch", fetcher);
  const { api, request } = await import("./api");
  const file = new File([new Uint8Array([0, 255, 128])], "paper.pdf");
  await api.upload(file);
  expect(fetcher.mock.calls[0][1].body).toBe(file);
  expect(fetcher.mock.calls[0][1].headers["Content-Type"]).toBe(
    "application/octet-stream",
  );
  fetcher.mockResolvedValue(
    new Response(
      JSON.stringify({
        message: "invalid",
        field_errors: { "body.password": "too short" },
      }),
      { status: 422 },
    ),
  );
  await expect(request("/auth/register")).rejects.toMatchObject({
    detail: { field_errors: { password: "too short" } },
  });
});
test("named stage events deduplicate and reconnect from last numeric cursor; terminal closes", async () => {
  vi.stubGlobal("fetch", vi.fn());
  const { subscribe } = await import("./api");
  const events: StageEvent[] = [];
  let status: Status = "running";
  const sync = vi.fn(async () => status);
  const stop = subscribe("task", (e) => events.push(e), sync, vi.fn());
  const first = FakeSource.instances[0];
  expect(first.url).toContain("after=0");
  first.emit(event(1));
  first.emit(event(1));
  expect(events.map((e) => e.event_id)).toEqual([1]);
  await first.onerror?.();
  await vi.advanceTimersByTimeAsync(1500);
  const second = FakeSource.instances[1];
  expect(second.url).toContain("after=1");
  second.emit(event(1));
  second.emit(event(2));
  expect(events.map((e) => e.event_id)).toEqual([1, 2]);
  status = "succeeded";
  await second.onerror?.();
  await vi.advanceTimersByTimeAsync(10000);
  expect(FakeSource.instances).toHaveLength(2);
  stop();
});
test("closing a subscription prevents late old task events and reconnects", async () => {
  vi.stubGlobal("fetch", vi.fn());
  const { subscribe } = await import("./api");
  const received = vi.fn(),
    sync = vi.fn(async () => "running" as Status);
  const stop = subscribe("task", received, sync, vi.fn());
  const first = FakeSource.instances[0];
  stop();
  first.emit(event(1));
  await first.onerror?.();
  await vi.advanceTimersByTimeAsync(3000);
  expect(received).not.toHaveBeenCalled();
  expect(sync).not.toHaveBeenCalled();
  expect(FakeSource.instances).toHaveLength(1);
  expect(first.closed).toBe(true);
});

test("browser online event reconnects an offline stream at its cursor", async () => {
  vi.stubGlobal("fetch", vi.fn());
  const { subscribe } = await import("./api");
  const stop = subscribe("task", vi.fn(), async () => "running", vi.fn());
  const first = FakeSource.instances[0];
  first.emit(event(3));
  window.dispatchEvent(new Event("offline"));
  expect(first.closed).toBe(true);
  await vi.advanceTimersByTimeAsync(5000);
  expect(FakeSource.instances).toHaveLength(1);
  window.dispatchEvent(new Event("online"));
  expect(FakeSource.instances[1].url).toContain("after=3");
  stop();
  window.dispatchEvent(new Event("online"));
  expect(FakeSource.instances).toHaveLength(2);
});

test("a late 401 from the old session cannot expire a newly logged in account", async () => {
  let resolveOld: (response: Response) => void = () => {};
  const fetcher = vi
    .fn()
    .mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          resolveOld = resolve;
        }),
    )
    .mockResolvedValue(
      new Response(
        JSON.stringify({
          email: "new@d06.test",
          user_id: "new",
          account_id: "new",
        }),
      ),
    );
  vi.stubGlobal("fetch", fetcher);
  const expired = vi.fn();
  window.addEventListener("session-expired", expired);
  const { api } = await import("./api");
  const old = api.task("old").catch(() => {});
  await api.login("new@d06.test", "test-password");
  resolveOld(
    new Response(JSON.stringify({ message: "old session" }), { status: 401 }),
  );
  await old;
  expect(expired).not.toHaveBeenCalled();
});
