import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

test.skip(process.env.REAL_API !== "1", "Requires the real D10 API; not a mock test");

async function register(page: Page, email: string) {
  await page.getByRole("button", { name: "没有账号？注册" }).click();
  await page.getByLabel("邮箱", { exact: true }).fill(email);
  await page.getByLabel("密码", { exact: true }).fill("D10-browser-test-only-2026");
  await page.getByRole("button", { name: "注册并登录", exact: true }).click();
  await expect(page.getByRole("heading", { name: "今天，复现什么？" })).toBeVisible();
}

test("D10 real API: idempotent creation, refresh and cross-account isolation", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const suffix = randomUUID();
  await page.goto("/?mode=api");
  await expect(page.getByText("API · 服务端模式")).not.toBeVisible(); // Authentication has not yet completed.
  await register(page, `d10-a-${suffix}@example.test`);
  await expect(page.getByText("API · 服务端模式")).toBeVisible();
  await expect(page.getByText("原型不调用付费模型", { exact: false })).toBeVisible();

  const creationResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/v1/d10/runs" && response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "创建对话驱动运行", exact: true }).click();
  const created = await creationResponse;
  expect(created.status()).toBe(201);
  expect(created.request().postDataJSON()).toEqual({});
  const key = created.request().headers()["idempotency-key"];
  expect(key).toBeTruthy();
  const first = await created.json();
  expect(first.run_id).toMatch(/^[a-f0-9]{32}$/);
  expect(first.status).toBe("waiting_response");
  expect(first.driver_source).toBe("codex_dialogue_simulation");
  expect(first.model_calls).toBe(0);
  expect(first.api_cost).toBe(0);

  // Explicitly replay the same creation, rather than creating another run.
  const replay = await page.request.post("/api/v1/d10/runs", {
    headers: { Origin: new URL(page.url()).origin, "Idempotency-Key": key },
    data: {},
  });
  expect(replay.status()).toBe(201);
  expect((await replay.json()).run_id).toBe(first.run_id);
  const panel = page.getByRole("region", { name: "对话驱动运行状态" });
  await expect(panel.getByText(first.run_id, { exact: true })).toBeVisible();
  await expect(panel.getByText("等待驱动响应", { exact: true })).toBeVisible();
  await page.reload();
  await expect(panel.getByText(first.run_id, { exact: true })).toBeVisible();
  await expect(panel.getByText("等待驱动响应", { exact: true })).toBeVisible();
  const ownerRead = await page.request.get(`/api/v1/d10/runs/${first.run_id}`);
  expect(ownerRead.status()).toBe(200);
  expect((await ownerRead.json()).run_id).toBe(first.run_id);

  await page.getByRole("button", { name: "退出登录", exact: true }).click();
  await expect(page.getByRole("heading", { name: "继续你的研究" })).toBeVisible();
  await register(page, `d10-b-${suffix}@example.test`);
  const foreignRead = await page.request.get(`/api/v1/d10/runs/${first.run_id}`);
  expect(foreignRead.status()).toBe(404);
  await expect(page.getByRole("region", { name: "对话驱动运行状态" })).toHaveCount(0);
  expect(errors).toEqual([]);
  await testInfo.attach("d10-api-evidence", {
    body: JSON.stringify({ run_id: first.run_id, create_status: created.status(), replay_status: replay.status(), owner_read_status: ownerRead.status(), foreign_read_status: foreignRead.status(), driver_source: first.driver_source, model_calls: first.model_calls, api_cost: first.api_cost, scope: "waiting state only; no Codex response or job executed" }, null, 2),
    contentType: "application/json",
  });
});
