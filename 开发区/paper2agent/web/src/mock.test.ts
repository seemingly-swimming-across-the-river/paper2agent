import { beforeEach, expect, test, vi } from "vitest";
import { mockFetch } from "./mock";
const storage = new Map<string, string>();
vi.stubGlobal("localStorage", {
  getItem: (k: string) => storage.get(k) || null,
  setItem: (k: string, v: string) => storage.set(k, v),
});
vi.stubGlobal("location", { origin: "http://localhost" });
const call = (path: string, body?: unknown, headers = {}) =>
  mockFetch("/api/v1" + path, {
    method: body ? "POST" : "GET",
    body: body ? JSON.stringify(body) : undefined,
    headers,
  });
const account = async (email: string) => {
  await call("/auth/register", { email, password: "testpass" });
  await call("/auth/login", { email, password: "testpass" });
};
beforeEach(() => {
  storage.clear();
  vi.useRealTimers();
});
test("accounts isolate tasks, events, mutation and artifacts; logout invalidates session", async () => {
  await account("a@test.local");
  const t = await (
    await call(
      "/tasks",
      { title: "A", paper_text: "paper", experiment_request: "run" },
      { "Idempotency-Key": "a" },
    )
  ).json();
  await account("b@test.local");
  expect((await (await call("/tasks")).json()).items).toHaveLength(0);
  for (const path of [`/tasks/${t.task_id}`, `/tasks/${t.task_id}/events`])
    expect((await call(path)).status).toBe(404);
  expect((await call(`/tasks/${t.task_id}/cancel`, {})).status).toBe(404);
  await call("/auth/logout", {});
  expect((await call("/auth/me")).status).toBe(401);
});
test("idempotent create rejects changed body and preserves same logical task", async () => {
  await account("a@test.local");
  const body = { title: "A" },
    headers = { "Idempotency-Key": "same" };
  const first = await (await call("/tasks", body, headers)).json();
  expect((await (await call("/tasks", body, headers)).json()).task_id).toBe(
    first.task_id,
  );
  expect((await call("/tasks", { title: "B" }, headers)).status).toBe(409);
  expect((await (await call("/tasks")).json()).items).toHaveLength(1);
});
test("supplement revision conflict, event replay and successful artifacts", async () => {
  vi.useFakeTimers();
  await account("a@test.local");
  const t = await (
    await call(
      "/tasks",
      { title: "A", experiment_request: "run" },
      { "Idempotency-Key": "a" },
    )
  ).json();
  const path = "/tasks/" + t.task_id;
  expect((await (await call(path)).json()).status).toBe("needs_input");
  expect(
    (await call(path + "/inputs", { revision: 9, paper_text: "paper" })).status,
  ).toBe(409);
  expect(
    (
      await (
        await call(path + "/inputs", { revision: 1, paper_text: "paper" })
      ).json()
    ).revision,
  ).toBe(2);
  vi.advanceTimersByTime(11000);
  const done = await (await call(path)).json();
  expect(done.status).toBe("succeeded");
  expect(done.artifact_refs).toHaveLength(2);
  const events = await (await call(path + "/events")).json();
  expect(
    await (await call(path + "/events?after=" + events.at(-1).event_id)).json(),
  ).toEqual([]);
  expect(
    (await call("/artifacts/" + done.artifact_refs[0].artifact_id)).status,
  ).toBe(200);
});
test("failure keeps partial output and cancellation remains terminal", async () => {
  vi.useFakeTimers();
  await account("a@test.local");
  const t = await (
    await call(
      "/tasks",
      { title: "failure", paper_text: "paper", experiment_request: "[fail]" },
      { "Idempotency-Key": "a" },
    )
  ).json();
  vi.advanceTimersByTime(7000);
  const failed = await (await call("/tasks/" + t.task_id)).json();
  expect(failed.status).toBe("failed");
  expect(failed.artifact_refs).toHaveLength(1);
  const c = await (
    await call(
      "/tasks",
      { title: "cancel", paper_text: "paper" },
      { "Idempotency-Key": "b" },
    )
  ).json();
  await call("/tasks/" + c.task_id + "/cancel", {});
  vi.advanceTimersByTime(20000);
  expect((await (await call("/tasks/" + c.task_id)).json()).status).toBe(
    "cancelled",
  );
});
