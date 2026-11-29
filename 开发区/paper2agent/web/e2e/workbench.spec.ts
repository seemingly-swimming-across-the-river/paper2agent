import { test, expect } from "@playwright/test";
test("register, create once, restore, complete, report, mobile and account switch", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByText("没有账号？注册").click();
  await page.getByLabel("邮箱", { exact: true }).fill("a@test.local");
  await page.getByLabel("密码", { exact: true }).fill("testpassword1");
  await page.getByRole("button", { name: "注册并登录", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "今天，复现什么？" }),
  ).toBeVisible();
  await page.getByLabel("任务名称").fill("CPU 论文复现实验");
  await page.getByLabel("实验目标").fill("检查模拟三节点贯通");
  await page.getByLabel("论文文字 / 材料说明").fill("论文演示材料");
  await page.getByRole("button", { name: "开始复现 →" }).dblclick();
  await expect(
    page.getByRole("heading", { name: "CPU 论文复现实验", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "test-results/running-desktop.png",
    fullPage: true,
  });
  await expect(page.locator(".task-link")).toHaveCount(1);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "CPU 论文复现实验", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "查看报告" })).toBeVisible({
    timeout: 20000,
  });
  await page.getByRole("button", { name: "查看报告" }).click();
  await expect(
    page.getByRole("heading", { name: "演示实验报告" }),
  ).toBeVisible();
  await expect(page.locator(".task-link")).toHaveCount(1);
  await page.screenshot({
    path: "test-results/result-desktop.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "test-results/result-390.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "☰ 任务列表" }).click();
  await page.getByRole("button", { name: "退出登录", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "继续你的研究" }),
  ).toBeVisible();
  await page.getByText("没有账号？注册").click();
  await page.getByLabel("邮箱", { exact: true }).fill("b@test.local");
  await page.getByLabel("密码", { exact: true }).fill("testpassword2");
  await page.getByRole("button", { name: "注册并登录", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "今天，复现什么？" }),
  ).toBeVisible();
  await expect(page.locator(".task-link")).toHaveCount(0);
});

test("supplement, partial failure download, cancellation and unavailable task", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByText("没有账号？注册").click();
  await page.getByLabel("邮箱", { exact: true }).fill("states@test.local");
  await page.getByLabel("密码", { exact: true }).fill("testpassword1");
  await page.getByRole("button", { name: "注册并登录", exact: true }).click();
  await page.getByLabel("任务名称").fill("待补料失败场景");
  await page.getByLabel("实验目标").fill("[fail]");
  await page.getByRole("button", { name: "开始复现 →" }).click();
  await expect(page.getByRole("heading", { name: "补充材料" })).toBeVisible();
  await page.getByLabel("论文文字与缺项说明").fill("补充论文材料");
  await page.getByRole("button", { name: "提交并继续当前任务" }).click();
  await expect(page.getByText("实验记录 · revision 2")).toBeVisible();
  await expect(
    page.getByText("失败阶段：代码编写与实验运行。已有文件保留如下。"),
  ).toBeVisible({ timeout: 15000 });
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载", exact: true }).click();
  expect((await downloaded).suggestedFilename()).toBeTruthy();
  await page.screenshot({
    path: "test-results/failure-desktop.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "＋ 新建复现" }).click();
  await page.getByLabel("任务名称").fill("取消场景");
  await page.getByLabel("实验目标").fill("取消");
  await page.getByRole("button", { name: "开始复现 →" }).click();
  await page.getByRole("button", { name: "取消任务", exact: true }).click();
  await expect(page.locator(".intro .badge")).toHaveText("已取消");
  await page.goto("/#unavailable-task");
  await expect(page.getByRole("alert")).toContainText("任务不可用");
  await page.getByRole("button", { name: "返回 / 刷新列表" }).focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: "今天，复现什么？" }),
  ).toBeVisible();
});
