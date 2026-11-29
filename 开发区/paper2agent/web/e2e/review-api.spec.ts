import { test, expect, type Page } from "@playwright/test";
test.skip(process.env.REAL_API !== "1", "Requires pinned D01 v1.1 stack");
const password = "D06-review-browser-2026";
async function register(page: Page, name: string) {
  await page.goto("/?mode=api");
  await page.getByText("没有账号？注册").click();
  const email = `${name}-${Date.now()}@d06.test`;
  await page.getByLabel("邮箱", { exact: true }).fill(email);
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "注册并登录", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "今天，复现什么？" }),
  ).toBeVisible();
  return email;
}
async function logout(page: Page) {
  await page.getByRole("button", { name: "退出登录", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "继续你的研究" }),
  ).toBeVisible();
}
async function traffic(page: Page, title: string) {
  await page.getByRole("button", { name: "使用 Traffic 补料示例" }).click();
  await page.getByLabel("任务名称").fill(title);
  await page.getByRole("button", { name: "开始复现 →" }).click();
  await expect(
    page.getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "需要你的决定" })).toBeVisible(
    { timeout: 15000 },
  );
  return new URL(page.url()).hash.slice(1);
}
async function review(page: Page, id: string) {
  const response = await page.request.get(`/api/v1/tasks/${id}/review`);
  expect(response.status()).toBe(200);
  return response.json();
}
async function attach(page: Page, info: any, data: unknown) {
  await info.attach("review-acceptance", {
    body: JSON.stringify(
      {
        backend_sha: process.env.BACKEND_SHA,
        frontend_sha: process.env.FRONTEND_SHA,
        data,
      },
      null,
      2,
    ),
    contentType: "application/json",
  });
}
test("real review: paused alternative, revision conflict, reconnect and pending account isolation", async ({
  page,
  context,
}, info) => {
  test.setTimeout(90000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const emailA = await register(page, "review-a");
  const a1 = await traffic(page, "A · Traffic 替代用途");
  const before = await review(page, a1);
  await expect(
    page.getByText("数据等价性尚未确认。", { exact: false }),
  ).toBeVisible();
  expect(before.formal_training_allowed).toBe(false);
  expect(before.gaps[0].source).toBe("mock_driver");
  await expect(
    page.getByText("请求正式复现（尚未准入）", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("等待补料，尚无评估指标。")).toBeVisible();
  const evidence = await page.request.get(
    `/api/v1/artifacts/${before.gaps[0].evidence_refs[0].artifact_id}`,
  );
  expect((await evidence.json()).identity_equivalence).toBe("not established");
  await page.waitForTimeout(1600);
  let task = await (await page.request.get(`/api/v1/tasks/${a1}`)).json();
  expect(task.status).toBe("needs_input");
  expect(task.stages[1].status).toBe("pending");
  expect((await review(page, a1)).decisions).toHaveLength(0);
  await page.screenshot({
    path: info.outputPath("traffic-paused.png"),
    fullPage: true,
  });
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "需要你的决定" }),
  ).toBeVisible();
  const sseRequests: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes(`/tasks/${a1}/events?`)) sseRequests.push(r.url());
  });
  await context.setOffline(true);
  await page.waitForTimeout(1600);
  await context.setOffline(false);
  await expect
    .poll(
      () =>
        sseRequests.some(
          (url) => Number(new URL(url).searchParams.get("after")) > 0,
        ),
      { timeout: 10000 },
    )
    .toBe(true);
  await expect(
    page.getByRole("heading", { name: "需要你的决定" }),
  ).toBeVisible();
  await page
    .getByRole("radio", { name: "将当前数据用于替代实验", exact: false })
    .check();
  await expect(
    page.getByText(
      "任务用途将变为诊断；后续产物仍是演示，不能作为原论文的正式复现结论，也不获得正式训练资格。",
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "保存决定并继续" }),
  ).toBeDisabled();
  await page
    .getByLabel("补充说明")
    .fill("确认仅用于替代用途，不认定与论文数据等价。");
  await page.getByRole("checkbox").check();
  await page.route(
    `**/tasks/${a1}/decisions`,
    async (route) => {
      const body = route.request().postDataJSON();
      await route.continue({
        postData: JSON.stringify({ ...body, revision: 999 }),
      });
    },
    { times: 1 },
  );
  const conflict = page.waitForResponse(
    (r) => r.url().endsWith(`/tasks/${a1}/decisions`) && r.status() === 409,
  );
  await page.getByRole("button", { name: "保存决定并继续" }).click();
  await conflict;
  await expect(
    page.getByRole("alert").filter({ hasText: "问题版本已更新" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "保存决定并继续" }),
  ).toBeDisabled();
  await page.screenshot({
    path: info.outputPath("revision-conflict.png"),
    fullPage: true,
  });
  await page
    .getByRole("radio", { name: "将当前数据用于替代实验", exact: false })
    .check();
  await expect(page.getByLabel("补充说明")).toHaveValue(
    "确认仅用于替代用途，不认定与论文数据等价。",
  );
  await expect(page.getByRole("checkbox")).not.toBeChecked();
  await page.getByRole("checkbox").check();
  const accepted = page.waitForResponse(
    (r) => r.url().endsWith(`/tasks/${a1}/decisions`) && r.status() === 200,
  );
  await page.getByRole("button", { name: "保存决定并继续" }).dblclick();
  const response = await accepted;
  const body = response.request().postDataJSON(),
    key = response.request().headers()["idempotency-key"];
  const receipt = await response.json();
  await expect(page.locator(".intro .badge")).toHaveText("已完成", {
    timeout: 20000,
  });
  await expect(
    page.getByText("诊断 / 替代实验", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("尚无科学结论", { exact: true })).toBeVisible();
  const after = await review(page, a1);
  expect(after.purpose).toBe("diagnostic");
  expect(after.artifact_provenance).toBe("demo");
  expect(after.scientific_conclusion).toBe("unavailable");
  expect(after.formal_training_allowed).toBe(false);
  expect(after.locked_revision).toBe(2);
  expect(after.decisions).toHaveLength(1);
  const eventPage = await (
    await page.request.get(`/api/v1/tasks/${a1}/review/events?after=0`)
  ).json();
  await expect
    .poll(() => page.locator("[data-review-event-id]").count())
    .toBe(eventPage.items.length);
  const reviewIds = await page
    .locator("[data-review-event-id]")
    .evaluateAll((nodes) =>
      nodes.map((n) => Number(n.getAttribute("data-review-event-id"))),
    );
  expect(reviewIds).toEqual(
    eventPage.items.map((e: { event_id: number }) => e.event_id),
  );
  expect(new Set(reviewIds).size).toBe(reviewIds.length);

  const replay = await page.request.post(`/api/v1/tasks/${a1}/decisions`, {
    data: body,
    headers: { Origin: new URL(page.url()).origin, "Idempotency-Key": key },
  });
  expect(replay.status()).toBe(200);
  expect(await replay.json()).toEqual(receipt);
  const stale = await page.request.post(`/api/v1/tasks/${a1}/decisions`, {
    data: body,
    headers: {
      Origin: new URL(page.url()).origin,
      "Idempotency-Key": "stale-" + Date.now(),
    },
  });
  expect(stale.status()).toBe(409);
  expect((await review(page, a1)).decisions).toHaveLength(1);
  await page.screenshot({
    path: info.outputPath("alternative-resumed.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "＋ 新建复现" }).click();
  const a2 = await traffic(page, "A · 等待用户材料");
  await page
    .getByRole("radio", { name: "补传可核验材料", exact: false })
    .check();
  await page.getByLabel("补充说明").fill("A 私有补料草稿");
  const pending = await review(page, a2);
  await logout(page);
  expect(
    await page.evaluate(() =>
      Object.keys(sessionStorage).some((k) => k.startsWith("gap-draft:")),
    ),
  ).toBe(false);
  await register(page, "review-b");
  const b1 = await traffic(page, "B · 自己的待补任务");
  await expect(page.locator(".task-link")).toHaveCount(1);
  for (const path of [
    `/tasks/${a2}/review`,
    `/tasks/${a2}/review/events?after=0`,
    `/artifacts/${pending.gaps[0].evidence_refs[0].artifact_id}`,
  ])
    expect((await page.request.get("/api/v1" + path)).status()).toBe(404);
  expect(
    (
      await page.request.post(`/api/v1/tasks/${a2}/decisions`, {
        headers: {
          Origin: new URL(page.url()).origin,
          "Idempotency-Key": "foreign-" + Date.now(),
        },
        data: {
          revision: 1,
          gap_id: pending.gaps[0].gap_id,
          choice: "use_alternative",
          artifact_refs: [],
          note: "",
        },
      })
    ).status(),
  ).toBe(404);
  await page.goto(`/?mode=api#${a2}`);
  await expect(page.getByRole("alert")).toContainText("任务不可用");
  await expect(page.getByRole("heading", { name: "需要你的决定" })).toHaveCount(
    0,
  );
  await expect(page.getByText("A 私有补料草稿")).toHaveCount(0);
  await page.screenshot({
    path: info.outputPath("pending-other-account-denied.png"),
    fullPage: true,
  });
  await logout(page);
  await page.getByLabel("邮箱", { exact: true }).fill(emailA);
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.locator(".task-link")).toHaveCount(2);
  await page.goto(`/?mode=api#${a2}`);
  await expect(
    page.getByRole("heading", { name: "需要你的决定" }),
  ).toBeVisible();
  await page
    .getByRole("radio", { name: "补传可核验材料", exact: false })
    .check();
  await expect(page.getByLabel("补充说明")).toHaveValue("");
  expect((await review(page, a2)).task_status).toBe("needs_input");
  expect(errors).toEqual([]);
  await attach(page, info, {
    a1,
    a2,
    b1,
    before,
    after,
    reconnected_after: sseRequests.map((u) =>
      new URL(u).searchParams.get("after"),
    ),
    receipt,
    foreign_status: 404,
    errors,
  });
});

test("real review: validate CSV material, preserve drafts, resume same task and show categorized failures", async ({
  page,
}, info) => {
  test.setTimeout(90000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await register(page, "review-material");
  const id = await traffic(page, "Traffic · 可校验补料");
  await page
    .getByRole("radio", { name: "补传可核验材料", exact: false })
    .check();
  await page.getByLabel("补充说明").fill("补传微型 CSV，仅校验样例内容。");
  await page.reload();
  await expect(page.getByLabel("补充说明")).toHaveValue(
    "补传微型 CSV，仅校验样例内容。",
  );
  await page.getByLabel("补传材料（单文件不超过 2 MiB）").setInputFiles({
    name: "invalid.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("date,value\n2018-01-01,1\n2018-01-02,2\n"),
  });
  const rejected = page.waitForResponse(
    (r) => r.url().endsWith(`/tasks/${id}/decisions`) && r.status() === 422,
  );
  await page.getByRole("button", { name: "保存决定并继续" }).click();
  await rejected;
  await expect(
    page.getByRole("alert").filter({ hasText: "演示 CSV" }),
  ).toBeVisible();
  const rejectedState = await review(page, id);
  expect(rejectedState.revision).toBe(1);
  expect(
    rejectedState.failures.some(
      (f: { code: string }) => f.code === "invalid_supplement",
    ),
  ).toBe(true);
  expect(rejectedState.task_status).toBe("needs_input");
  await page.screenshot({
    path: info.outputPath("invalid-material.png"),
    fullPage: true,
  });
  await page.getByLabel("补传材料（单文件不超过 2 MiB）").setInputFiles({
    name: "traffic-supplement-demo.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("date,value\n2015-01-01,1\n2015-01-02,2\n"),
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: info.outputPath("material-390-before-submit.png"),
    fullPage: true,
  });
  const decision = page.waitForResponse(
    (r) => r.url().endsWith(`/tasks/${id}/decisions`) && r.status() === 200,
  );
  await page.getByRole("button", { name: "保存决定并继续" }).click();
  const accepted = await decision;
  expect(accepted.request().postDataJSON().artifact_refs).toHaveLength(1);
  await expect(page.locator(".intro .badge")).toHaveText("已完成", {
    timeout: 20000,
  });
  const state = await review(page, id);
  expect(state.revision).toBe(2);
  expect(state.decisions[0].choice).toBe("replace_data");
  expect(state.decisions[0].validation_scope).toBe("uploaded_sample_only");
  expect(state.locked_revision).toBe(2);
  expect(state.purpose).toBe("demo");
  expect(state.formal_training_allowed).toBe(false);
  await expect(
    page.getByText("校验范围：仅所上传演示样例内容。"),
  ).toBeVisible();
  await page.screenshot({
    path: info.outputPath("material-resumed.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 1280, height: 900 });
  const faults = [];
  for (const [fault, category, label] of [
    ["tool_timeout", "tool", "工具"],
    ["environment_missing", "environment", "运行环境"],
  ]) {
    const created = await page.evaluate(
      async ({ fault }) => {
        const response = await fetch("/api/v1/tasks", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Idempotency-Key": crypto.randomUUID(),
          },
          body: JSON.stringify({
            title: fault,
            paper_text: "演示材料",
            experiment_request: "验证故障归因",
            fault_scenario: fault,
          }),
        });
        return response.json();
      },
      { fault },
    );
    await page.goto(`/?mode=api#${created.task_id}`);
    await expect(page.locator(".intro .badge")).toHaveText("失败", {
      timeout: 20000,
    });
    await expect(
      page.getByRole("heading", { name: `${label} · ${fault}` }),
    ).toBeVisible();
    await expect(page.getByText("执行失败，尚无可用评估指标。")).toBeVisible();
    const failure = await review(page, created.task_id);
    expect(
      failure.failures.some(
        (f: { category: string }) => f.category === category,
      ),
    ).toBe(true);
    faults.push(failure);
    await page.screenshot({
      path: info.outputPath(fault + ".png"),
      fullPage: true,
    });
  }
  expect(errors).toEqual([]);
  await attach(page, info, {
    task_id: id,
    rejectedState,
    state,
    faults,
    errors,
  });
});
