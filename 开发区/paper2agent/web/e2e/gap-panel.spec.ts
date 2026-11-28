import { test, expect } from "@playwright/test";
test("UI sample: alternative impact is visible before confirmation and double click submits once", async ({
  page,
}, info) => {
  await page.goto("/examples/gap-preview.html");
  await expect(
    page.getByText(
      "数据身份尚未确认，无法据此开始正式复现。相关训练保持暂停。",
    ),
  ).toBeVisible();
  await page
    .getByRole("radio", { name: "将当前数据用于替代实验", exact: false })
    .check();
  await expect(
    page.getByText(
      "后续结果仅用于替代或诊断实验，不构成对原论文结果的正式复现。",
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "保存决定并继续" }),
  ).toBeDisabled();
  await page
    .getByRole("checkbox", { name: "我已阅读以上影响，确认按此方案继续" })
    .check();
  await page.screenshot({
    path: info.outputPath("alternative-before-submit.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "保存决定并继续" }).dblclick();
  await expect(page.getByRole("status")).toHaveText(
    "模拟恢复 · 已保存 1 次决定",
  );
  await expect(page.getByTestId("submit-count")).toHaveText("逻辑提交次数：1");
});
test("UI sample: revision conflict reloads question and preserves material draft through refresh", async ({
  page,
}, info) => {
  await page.goto("/examples/gap-preview.html?conflict=1");
  await page
    .getByRole("radio", { name: "补传可核验材料", exact: false })
    .check();
  await page.getByLabel("补充说明").fill("请检查数据发布日期和可核验引用");
  await page.reload();
  await expect(page.getByLabel("补充说明")).toHaveValue(
    "请检查数据发布日期和可核验引用",
  );
  await page.getByRole("button", { name: "保存决定并继续" }).click();
  await expect(page.getByText("等待补料 · revision 2")).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("问题版本已更新");
  await expect(
    page.getByRole("button", { name: "保存决定并继续" }),
  ).toBeDisabled();
  await page
    .getByRole("radio", { name: "补传可核验材料", exact: false })
    .check();
  await expect(page.getByLabel("补充说明")).toHaveValue(
    "请检查数据发布日期和可核验引用",
  );
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: info.outputPath("gap-390.png"),
    fullPage: true,
  });
  await page.getByRole("button", { name: "保存决定并继续" }).click();
  await expect(page.getByRole("status")).toHaveText(
    "模拟恢复 · 已保存 1 次决定",
  );
  await expect(page.getByTestId("submit-count")).toHaveText("逻辑提交次数：2");
});
