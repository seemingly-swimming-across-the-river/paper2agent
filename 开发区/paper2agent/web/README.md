# D06 中文多用户工作台

版本 v1.2.0 · 2026-11-29 · 开发者 2 号

依据当前任务 v1.9.0、D06 v1.4.0、设计 00/04/09 v1.0.0 与 07 v1.1.1；兼容节点契约 v1.0.0，新增补料契约 v1.1.0。工作区 `/home/heli/文档/ChatGPT/paper2agent-workspaces/D06-workbench`，分支 `codex/D06-workbench`。原始基线 `5ff7343d3dd8bea0a777a4971a20bbf961d28f47`；本轮起点 `263983d2f201aee89ca17cab190b8effd7aa653f`。

## 本轮补料流程

进入实际 API 模式后点击“使用 Traffic 补料示例”，创建的任务会在当前节点展示日期冲突、授权证据摘要、影响和处理选项。选择替代数据必须阅读影响并勾选确认；选择补传材料必须上传可校验的演示 CSV。文件仍走 raw upload，返回的完整 ArtifactRef 才进入决策请求。格式示例：

```csv
date,value
2015-01-01,1
2015-01-02,2
```

确认替代后，实验用途是 diagnostic，产物来源仍为 demo，科学结论 unavailable，正式训练不获准入。补传样例只证明该微型 CSV 的内容通过校验，不证明完整版 Traffic 身份。用途、产物来源、执行状态和科学结论分开显示。

接口：`GET /tasks/{id}/review`、`GET /tasks/{id}/review/events?after=`、`POST /tasks/{id}/decisions`，均在 `/api/v1` 下使用同源会话和后端授权。review/events 为 JSON 增量接口，游标独立于原 SSE；等待期每 1.2 秒同步，任务终态停止轮询。切换账号/任务会中止旧请求并清理状态。证据通过授权 artifact API 读取，只预览有关日期和数据等价性的摘要，保留下载入口。

决策携带当前 revision、gap_id、choice、artifact_refs、note 与 Idempotency-Key。同一次逻辑重试复用 key，409 后刷新问题、保留文字、清空选择和影响确认，用户重新核对后再提交。提交成功后暂禁重复操作，等待服务端恢复。刷新可恢复待补状态和文字草稿；本地文件需要重新选择。退出清除该账号补料草稿和上传引用缓存。

D01 契约来源：`contracts/补料接入-v1.1.0.md`、`openapi-v1.1.0.json`、`schemas-v1.1.0.json`。本目录 `examples/traffic-review-v1.1.0.json` 是该候选发布的样例副本；手写前端类型与适配测试对照此样例。`examples/gap-preview.html` 只是开发期独立 UI 样例，页面明确标注，不代表真实 API 验收。

新增浏览器验证：启动 Vite 后 `npx playwright test gap-panel.spec.ts`（2 项组件用例）；实际联调用下方脚本加 `--browser-test review-api.spec.ts`（2 项，覆盖替代、CSV 校验、409/422、幂等回执、重连、他人待补事项 404、费用及模拟故障归因）。保留 `real-api.spec.ts` 作为上一轮综合回归；可用 `--browser-test 'real-api.spec.ts|review-api.spec.ts'` 一并运行。

## 本地启动

要求 Node 22。在本目录运行 `npm ci`、`npm run dev`，默认地址 http://127.0.0.1:5176 。mock 使用虚构邮箱与至少 12 位密码，演示账号和任务保存在 localStorage；清除 `p2a-d06-mock-v1` 可重置。目标包含 `[fail]` 可触发本地失败场景，论文留空可演示补料。mock 不解析 PDF。

实际后端使用相同页面和 API client，通过 `?mode=api` 切换：

```bash
API_TARGET=http://127.0.0.1:18201 npm run dev -- --host localhost --port 5173 --strictPort
# 浏览器：http://localhost:5173/?mode=api
```

对应 D01 启动入口（在 D01 的 `开发区/paper2agent` 中执行）：

```bash
.venv/bin/python -m examples.local_stack \
  --data-dir /home/heli/文档/ChatGPT/paper2agent-data/runs/D01-local \
  --api-port 18201 --temporal-port 17241 \
  --namespace p2a-d01-r2-a --queue p2a-d01-r2-a \
  --origin http://localhost:5173
```

Origin 必须与浏览器的协议、主机和端口完全相同。Vite 保留浏览器 Origin，Cookie 同源发送，后端校验写请求 Origin。生产环境反代 `/api/v1`，由后端负责 Cookie/会话和访问授权。

## 构建与回归

- `npm run build`：TypeScript 与 Vite。
- `npm test`：13 项回归，包括二进制上传、字段错误、具名事件、游标重连、终态停止、旧连接清理、账号切换迟到 401，以及 mock 任务流程。
- 开启 Vite 后：`BASE_URL=http://127.0.0.1:5176 npx playwright test workbench.spec.ts`。2 项 mock 浏览器用例。
- 浏览器安装：`npx playwright install chromium`。本机 Ubuntu 26.04 使用 `PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64` 下载兼容构建，浏览器缓存为 `/tmp/d06-browsers`。

固定后端候选的一键真实 API 验收：

```bash
PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64 \
PLAYWRIGHT_BROWSERS_PATH=/tmp/d06-browsers \
python3 scripts/live_check.py \
  --backend /home/heli/文档/ChatGPT/paper2agent-workspaces/D01-backend \
  --backend-sha 30d43e6185e48c69456ca88cbc1c66b544f36259 \
  --browser-test review-api.spec.ts \
  --evidence /home/heli/文档/ChatGPT/paper2agent-data/evidence/D06/new-check
```

需要 Python 3.12+，D01 已按 `uv.lock` 在 `.venv` 安装依赖；证据路径必须全新。脚本从指定 SHA 导出后端源码，启动独立 Temporal 7256、API 8126、前端 5196，使用独立 SQLite 和 namespace/queue `p2a-d06-browser`。端口可通过参数调整；占用时明确失败。脚本结束关闭自己创建的进程，保留运行配置、源码快照、数据库、组件日志、JSON 浏览器报告和五张截图。配置记录两端 SHA 和前端是否有未提交修改。所有数据库与证据不纳入源码仓库。

单独使用已启动环境：

```bash
REAL_API=1 BASE_URL=http://127.0.0.1:5196 \
EVIDENCE_DIR=/path/to/persistent/evidence \
BACKEND_SHA=<完整后端SHA> FRONTEND_SHA=<完整前端SHA> \
npx playwright test real-api.spec.ts
```

真实浏览器用例验证 A 两条/B 一条、原始字节上传和下载哈希、刷新恢复、注销、三节点、评估指标来源、代码/报告下载、补料 revision、离线重连游标、事件去重、终态停止重连、取消与服务端一致、跨账户任务/事件/产物 404、390px 无溢出。测试账号自动生成，每次保留独立记录。

## 当前契约和结果边界

上传使用原始 `application/octet-stream`，单文件上限 2 MiB；使用后端完整 ArtifactRef。数据引用的 `schema` 是对象。补料提交 `{revision,paper_text}`，响应只作确认，随后重新读取完整快照。事件监听 `stage`，ID 为整数，按 `after` 重连。详情与列表分别建模，详情没有 `updated_at`，不覆盖列表时间字段。指标从授权 EvaluationResult JSON 读取，标注评估器、provenance、单位与来源；缺指标时显示 reason_codes。

报告采用 react-markdown 默认 URL 过滤并禁用原始 HTML。切换任务关闭旧连接，快照按任务代次和请求序号防止迟到覆盖；退出清空缓存，旧会话的迟到 401 不会注销新账号。

本轮实际运行 HTTP、Cookie 会话、Temporal 和 Worker，但后端的规格、代码、清单、指标与报告都是明确标记的演示产物。上传 fixture 的 PDF 仅验证字节传输，没有科学解析；没有模型调用、正式训练或论文复现。真实页码、修复次数、成本及正式指标等待相应后端模块。事件展示最近 50 条；完整日志通过授权产物下载。科学结果与 D07 集成验收不在本轮通过结论内。
