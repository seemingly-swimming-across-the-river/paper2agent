# D06 第三轮交接 · 用户补料与恢复

版本 v1.2.0 · 2026-11-29 · 开发者 2 号

依据当前任务 v1.9.0、D06 v1.4.0、设计 09/00/04 v1.0.0、07 v1.1.1。原节点契约 v1.0.0 与新增补料契约 v1.1.0 分别使用，不把 API 总版本写入旧对象。原始基线 `5ff7343d3dd8bea0a777a4971a20bbf961d28f47`；本轮起点 `263983d2f201aee89ca17cab190b8effd7aa653f`。

持久化 worktree `/home/heli/文档/ChatGPT/paper2agent-workspaces/D06-workbench`，分支 `codex/D06-workbench`。本轮仅改 `开发区/paper2agent/web/`；未改 D01、根规则、设计或沟通区。本地写权限、起点、Git 状态及上一轮证据可读性已核对。

## 交付

- `src/gaps/GapPanel.tsx`：当前节点中的缺口、授权依据、影响与处理选择；替代用途必须确认影响；补传材料、文字草稿、提交锁、同逻辑重试键、409 后刷新及重新选择。
- `src/gaps/review-types.ts`、`adapter.ts`：对应 D01 发布的 v1.1 类型和明确选项说明，不另造共享协议。
- `src/gaps/useReview.ts`：review 与独立 JSON 事件游标同步，去重、分页、终态停轮询；切换任务/账号中止旧请求，迟到结果不串页。证据摘要按授权产物读取。
- `src/gaps/ReviewSummary.tsx`、`result-labels.ts`：分开显示任务用途、产物来源、正式训练准入和科学结论；展示规格锁定、恢复节点、决策来源、失效旧产物、问题类别/处理/复验和费用。缺指标时显示当前原因。
- `src/main.tsx`、`api.ts`：实际 review/decisions 接入、Traffic 示例入口、原论文文本补料兼容及退出草稿清理。新旧 revision 不一致时不显示可提交旧表单。
- `examples/traffic-review-v1.1.0.json`：D01 已发布样例副本，仅作类型/映射回归；独立 UI 预览另有醒目标记。
- `e2e/review-api.spec.ts`：实际 API/Temporal/Worker 的两条补料路径及异常、恢复、隔离验收。
- `scripts/live_check.py`：增加 `--browser-test`，其余固定 SHA、独立端口和持久化日志管理沿用上轮。

## 验证与证据

构建和 13 项单元测试通过。旧工作台与独立补料组件 4 项浏览器回归通过。实际补料预验收 2 项通过；最终以已提交候选的结果为准。

| 本轮要求         | 覆盖                                                                                                                                                     |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 同任务暂停并恢复 | Traffic 缺口等待时 coding 未启动；替代和补传 CSV 两条路径均由 revision 1 升至 2，锁定后在同一 task_id 完成演示。                                         |
| 提交前可见影响   | 替代选项显示仅用于诊断、产物仍演示、不授予正式训练，未勾选前不能提交。证据预览显示论文描述、实际起止日期和等价性未确认。                                 |
| 冲突和重复提交   | 真实后端拒绝旧 revision 409；界面保留文字、清空选择并刷新。双击无重复决策；同 key 重放返回同回执，新 key 旧版本仍409。                                   |
| 校验与故障       | 非法日期 CSV 返回422，任务不升版；换合格微型样例后恢复。模拟 tool_timeout/environment_missing 分别归为工具/运行环境，展示动作、复验、0 USD与缺指标原因。 |
| 等待与隔离       | 不回应仍 needs_input；刷新和离线重连状态一致；review 事件序列与服务端一致且无重复。B 对 A 待补任务、review/events、证据和决策均404；退出清理私有草稿。   |
| 窄屏             | 390px 无页面横向溢出断言；等待和补传界面截图检查可读。                                                                                                   |

真实后端锁定 `30d43e6185e48c69456ca88cbc1c66b544f36259`。Git 外证据根 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/D06/r3-20261129/`：`ui-first/`、`ui-regression/` 是独立 UI 样例；`mock-regression/` 是旧页面及组件回归；`live-precheck/` 的前端尚未提交，不能把当时 HEAD 当成新功能已属于旧提交。最终两端 SHA、远端核验和哈希见 `candidate.json`，最终运行配置、日志、截图及浏览器报告见 `candidate-final/`。

## 复跑

在本 web 目录执行 `npm ci`、`npm run build`、`npm test`。D01 worktree 需按其 uv.lock 安装 `.venv`。实际联调：

```bash
PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64 \
PLAYWRIGHT_BROWSERS_PATH=/tmp/d06-browsers \
python3 scripts/live_check.py \
  --backend /home/heli/文档/ChatGPT/paper2agent-workspaces/D01-backend \
  --backend-sha 30d43e6185e48c69456ca88cbc1c66b544f36259 \
  --browser-test 'real-api.spec.ts|review-api.spec.ts' \
  --evidence /home/heli/文档/ChatGPT/paper2agent-data/evidence/D06/new-r3-check
```

证据目录必须全新。脚本使用前端5196、API8126、Temporal7256、独立 SQLite、namespace/queue p2a-d06-browser；组件退出清理仅限自建进程。最终记录 frontend_dirty=false 才表示该候选已提交。日常人工演示的 D01 启动与 Origin 对齐命令见 README，浏览器必须带 `?mode=api`；在新建页使用 Traffic 补料示例。

## 边界

等待恢复、用户决策和故障分类是真实 API/Temporal/Worker；驱动建议、运行和产物是演示。替代选择仅改变 purpose=diagnostic，不改变 artifact_provenance=demo、scientific_conclusion=unavailable、formal_training_allowed=false。补传 CSV 只校验微型样例，不解决完整版 Traffic 身份或正式训练准入。恢复从 intake 重算，未宣称任意 DAG/训练 checkpoint 恢复。

本轮没有付费 DeepSeek 调用，也没有正式 iTransformer 训练、独立科学评分或 D07 集成结论。Worker 重启保持等待由 D01 本轮后端证据覆盖，本前端浏览器用例验证刷新和重连，不冒充独立的 Worker 重启测试。远端推送与本地验收分开登记。
