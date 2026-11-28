# D06 中文多用户工作台

版本 v1.0.0 · 设计 00 / 04 / 07 v1.0.0 · 共同接口 v1.0.0。

任务：D06；角色：开发者 2 号。基线 `5ff7343`（baseline-v0.1.0）。独立分支 `codex/D06-workbench`。仅修改本 web 目录。

## 启动

Node 22，执行 `npm ci`、`npm run dev`，访问 http://127.0.0.1:5176 。独立端口 5176。

默认是浏览器本地 mock，账号使用虚构邮箱和密码；数据（包括演示密码）存入 localStorage，仅为交互 fixture，不具备服务端安全性。不得输入真实密码。清除浏览器 `p2a-d06-mock-v1` 可重置。mock 会按时间推进三个阶段，目标包含 `[fail]` 可演示执行失败；论文留空可演示补料。

真实后端：`API_TARGET=http://127.0.0.1:8011 npm run dev`，访问 `http://127.0.0.1:5176/?mode=api`。页面与 API client 相同，替换 transport。使用同源代理和 Cookie 会话；生产部署请反代 `/api/v1`，真实模式必须携带 `mode=api`。前端从 `/auth/me` 恢复账号，不提交 owner。

## 校验

- `npm run build`：TypeScript + Vite。
- `npm test`：mock 账户隔离、幂等冲突、补料 revision、游标补发、失败部分产物及取消。
- 启动 dev 后执行 `PLAYWRIGHT_BROWSERS_PATH=/tmp/d06-browsers npx playwright test`。首次安装浏览器：`npx playwright install chromium`。当前 Ubuntu 26.04 不受此 Playwright 版本识别，本机安装使用 `PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64`；兼容构建不等于官方系统支持。
- 浏览器用例及截图输出至 `test-results/`，不入 Git。

## 待 D01 冻结 / 联调

1. 共同接口尚未给出完整 JSON Schema。补料暂用 `{revision,paper_text}`，预算暂用 `{max_seconds}`，数据暂用 `{ref,version,schema}`，版本和 schema 为空表示待补充；上传暂用 multipart 字段 `file` 返回完整 ArtifactRef。需要对照 D01 OpenAPI 修订，不能声称已匹配完整契约。
2. 服务端若采用 CSRF token，需冻结获取与请求头方式；当前凭借同源 Cookie 和服务端 Origin 校验的约定，尚未真实验证。
3. 实际规格、证据页码、修复次数、资源成本、结构化指标需后端提供授权产物或明确摘要字段。页面不虚构数值，演示 MAE 明确标注。
4. mock 的 SSE 路由以轮询返回事件数组；真实模式用 EventSource、after 游标重连及快照同步。真实 SSE 断网、Last-Event-ID、401/404、跨账户产物访问需要 D01 联调。
5. Mock 文件只适用于演示文本，PDF 不解析，sha256 留空；它不证明文件校验、模型调用、实验运行或论文复现。
6. 事件展示最近 50 条；未提供历史日志分页 API。完整日志可通过授权产物下载。

报告使用 react-markdown 默认 URL 过滤且禁用原始 HTML；任务切换关闭旧连接，异步快照以 generation 和请求序号防止覆盖。
