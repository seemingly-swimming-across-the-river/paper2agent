import { test, expect } from "@playwright/test";
import { createHash } from "node:crypto";
test.skip(
  process.env.REAL_API !== "1",
  "Requires the pinned D01 API, Temporal server and Worker",
);
test("real API: two accounts, raw upload, SSE replay, supplement, cancel and authorized downloads", async ({
  page,
  context,
}, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const requests: { method: string; path: string; status: number }[] = [];
  page.on("response", (r) => {
    if (r.url().includes("/api/v1"))
      requests.push({
        method: r.request().method(),
        path: new URL(r.url()).pathname,
        status: r.status(),
      });
  });
  const suffix = Date.now(),
    password = "D06-browser-test-only-2026",
    emailA = `a-${suffix}@d06.test`,
    emailB = `b-${suffix}@d06.test`;
  const evidence = {
    backend_sha: process.env.BACKEND_SHA,
    frontend_sha: process.env.FRONTEND_SHA,
    task_ids: [] as string[],
    event_cursors: [] as string[],
    uploaded_sha256: "",
    checks: [] as string[],
  };
  const screenshot = async (name: string) =>
    page.screenshot({
      path: testInfo.outputPath(name + ".png"),
      fullPage: true,
    });
  async function register(email: string) {
    await page.getByText("没有账号？注册").click();
    await page.getByLabel("邮箱", { exact: true }).fill(email);
    await page.getByLabel("密码", { exact: true }).fill(password);
    await page.getByRole("button", { name: "注册并登录", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: "今天，复现什么？" }),
    ).toBeVisible();
  }
  async function logout() {
    await page.getByRole("button", { name: "退出登录", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: "继续你的研究" }),
    ).toBeVisible();
  }
  async function create(title: string, paper = "") {
    await page.getByLabel("任务名称").fill(title);
    await page
      .getByLabel("实验目标")
      .fill("仅验证真实 API 和 Temporal 三节点演示");
    if (paper) await page.getByLabel("论文文字 / 材料说明").fill(paper);
    await page.getByRole("button", { name: "开始复现 →" }).dblclick();
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    const id = new URL(page.url()).hash.slice(1);
    evidence.task_ids.push(id);
    return id;
  }
  await page.goto("/?mode=api");
  await register(emailA);
  const bytes = Buffer.from(
    "%PDF-1.4\nD06 binary upload fixture\x00\xff\n%%EOF",
    "latin1",
  );
  await page.getByLabel("或上传论文 PDF").setInputFiles({
    name: "binary-fixture.pdf",
    mimeType: "application/pdf",
    buffer: bytes,
  });
  await page.getByLabel("数据引用（每行一项）").fill("fixture://cpu-data");
  const uploadResponse = page.waitForResponse(
    (r) => r.url().endsWith("/artifacts") && r.request().method() === "POST",
  );
  const a1 = await create("A · 上传和完整链路");
  const uploaded = await uploadResponse,
    ref = await uploaded.json();
  expect(uploaded.request().headers()["content-type"]).toBe(
    "application/octet-stream",
  );
  const uploadedFile = await page.request.get(
    `/api/v1/artifacts/${ref.artifact_id}`,
  );
  expect(await uploadedFile.body()).toEqual(bytes);
  expect(ref.sha256).toBe(createHash("sha256").update(bytes).digest("hex"));
  evidence.uploaded_sha256 = ref.sha256;
  await screenshot("running-real");
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "A · 上传和完整链路", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".intro .badge")).toHaveText("已完成", {
    timeout: 20000,
  });
  await expect(
    page.getByRole("cell", { name: "synthetic fixture", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("cell", { name: "demo_score", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("演示评估", { exact: false }).first(),
  ).toBeVisible();
  const detail = await (await page.request.get(`/api/v1/tasks/${a1}`)).json();
  expect(detail.stages.map((s: { status: string }) => s.status)).toEqual([
    "succeeded",
    "succeeded",
    "succeeded",
  ]);
  const code = detail.artifact_refs.find(
    (a: { media_type: string }) => a.media_type === "text/x-python",
  );
  const report = detail.stages[2].artifact_refs.find(
    (a: { media_type: string }) => a.media_type === "text/markdown",
  );
  for (const artifact of [code, report]) {
    const downloadPromise = page.waitForEvent("download");
    await page
      .locator(`[data-artifact-id="${artifact.artifact_id}"]`)
      .getByRole("button", { name: "下载", exact: true })
      .click();
    const download = await downloadPromise;
    expect(await download.failure()).toBeNull();
    const response = await page.request.get(
      `/api/v1/artifacts/${artifact.artifact_id}`,
    );
    expect(response.status()).toBe(200);
    expect(
      createHash("sha256")
        .update(await response.body())
        .digest("hex"),
    ).toBe(artifact.sha256);
  }
  await page
    .locator(".artifact")
    .filter({ hasText: "text/markdown" })
    .last()
    .getByRole("button", { name: "查看报告" })
    .click();
  await expect(
    page.getByRole("heading", { name: "演示报告", exact: true }),
  ).toBeVisible();
  await screenshot("result-real-desktop");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await screenshot("result-real-390");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByRole("button", { name: "＋ 新建复现" }).click();
  const a2 = await create("A · 补料和重连");
  await expect(page.getByRole("heading", { name: "补充材料" })).toBeVisible({
    timeout: 15000,
  });
  const eventRequests: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes(`/tasks/${a2}/events?`)) eventRequests.push(r.url());
  });
  await page
    .locator("details")
    .filter({
      has: page.locator("summary").filter({ hasText: "事件与日志摘要" }),
    })
    .locator("summary")
    .click();
  await expect
    .poll(() => page.locator("[data-event-id]").count())
    .toBeGreaterThan(0);
  await context.setOffline(true);
  await page.waitForTimeout(1800);
  await context.setOffline(false);
  await expect
    .poll(
      () =>
        eventRequests.some(
          (u) => Number(new URL(u).searchParams.get("after")) > 0,
        ),
      { timeout: 12000 },
    )
    .toBe(true);
  evidence.event_cursors = eventRequests.map(
    (u) => new URL(u).searchParams.get("after") || "",
  );
  await page
    .getByLabel("论文文字与缺项说明")
    .fill("补充论文材料，仅用于链路测试");
  await page.getByRole("button", { name: "提交并继续当前任务" }).click();
  await expect(page.getByText("实验记录 · revision 2")).toBeVisible();
  await expect(page.locator(".intro .badge")).toHaveText("已完成", {
    timeout: 20000,
  });
  const ids = await page
    .locator("[data-event-id]")
    .evaluateAll((nodes) => nodes.map((n) => n.getAttribute("data-event-id")));
  expect(new Set(ids).size).toBe(ids.length);
  const replay = await page.request.get(`/api/v1/tasks/${a2}/events?after=0`);
  const stream = await replay.text();
  const serverIds = [...stream.matchAll(/^id: (\d+)$/gm)].map((m) => m[1]);
  expect(ids).toEqual(serverIds);
  const requestCount = eventRequests.length;
  await page.waitForTimeout(2200);
  expect(eventRequests).toHaveLength(requestCount);
  await expect(page.locator(".task-link")).toHaveCount(2);
  await screenshot("list-and-supplement-real");
  await page
    .getByRole("button", { name: "A · 上传和完整链路", exact: false })
    .click();
  await page
    .getByRole("button", { name: "A · 补料和重连", exact: false })
    .click();
  await expect(
    page.getByRole("heading", { name: "A · 补料和重连", exact: true }),
  ).toBeVisible();
  await logout();
  await register(emailB);
  await expect(page.locator(".task-link")).toHaveCount(0);
  const b1 = await create("B · 取消");
  await expect(page.getByRole("heading", { name: "补充材料" })).toBeVisible();
  await page.getByRole("button", { name: "取消任务", exact: true }).click();
  await expect(page.locator(".intro .badge")).toHaveText("已取消", {
    timeout: 15000,
  });
  expect(
    (await (await page.request.get(`/api/v1/tasks/${b1}`)).json()).status,
  ).toBe("cancelled");
  await expect(page.locator(".task-link")).toHaveCount(1);
  for (const path of [
    `/tasks/${a1}`,
    `/tasks/${a1}/events?after=0`,
    `/artifacts/${code.artifact_id}`,
    `/artifacts/${ref.artifact_id}`,
  ])
    expect((await page.request.get("/api/v1" + path)).status()).toBe(404);
  await page.goto(`/?mode=api#${a1}`);
  await expect(page.getByRole("alert")).toContainText("任务不可用");
  await screenshot("cross-account-denied-real");
  await logout();
  expect((await page.request.get("/api/v1/auth/me")).status()).toBe(401);
  await page.getByLabel("邮箱", { exact: true }).fill(emailA);
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.locator(".task-link")).toHaveCount(2);
  await page.reload();
  await expect(page.locator(".task-link")).toHaveCount(2);
  expect(errors).toEqual([]);
  evidence.checks = [
    "A=2/B=1",
    "raw bytes and sha256",
    "cookie refresh/logout",
    "three stages",
    "artifact downloads and metrics source",
    "SSE cursor reconnect and dedupe",
    "supplement revision 2",
    "terminal stream stops",
    "cancel snapshot agreement",
    "cross-account 404",
    "390px no overflow",
  ];
  await testInfo.attach("acceptance", {
    body: JSON.stringify({ evidence, requests, errors }, null, 2),
    contentType: "application/json",
  });
});
