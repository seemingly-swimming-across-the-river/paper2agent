import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL: process.env.BASE_URL || "http://127.0.0.1:5176",
    headless: true,
  },
  timeout: 60000,
  outputDir: process.env.EVIDENCE_DIR
    ? `${process.env.EVIDENCE_DIR}/browser`
    : "test-results",
  reporter: process.env.EVIDENCE_DIR
    ? [
        ["list"],
        ["json", { outputFile: `${process.env.EVIDENCE_DIR}/playwright.json` }],
      ]
    : "list",
});
