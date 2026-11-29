# D06 第二轮交接

版本 v1.1.0 · 2026-11-29 · 开发者 2 号

依据当前任务 v1.8.0、D06 任务 v1.3.0、设计 00/04 v1.0.0、设计 07 v1.1.1，共同接口 v1.0.0。原始基线 `5ff7343d3dd8bea0a777a4971a20bbf961d28f47`；本轮起点 `3bff36c482e6743dfd8364a14ee9207f85a6c970`。工作区 `/home/heli/文档/ChatGPT/paper2agent-workspaces/D06-workbench`；分支 `codex/D06-workbench`。

候选完整 SHA、远端核验结果和最终验收状态保存在 Git 外 `paper2agent-data/evidence/D06/r2-20261129/candidate.json`；最终浏览器证据在同目录 `candidate-final/`，以 `run.json` 中的两端 SHA、frontend_dirty 和 result 为准。开发预验证 `candidate-precheck/` 通过时前端尚未提交，它不代表旧起点已含这些修改。早期 attempt02–04 的测试失败记录也保留，用于核对测试定位和修复经过。

## 变更范围

仅改 `开发区/paper2agent/web/`。未修改后端、共享契约、根规则或沟通区。

- `src/api.ts`：上传 raw bytes；具名 `stage` SSE、整数游标、去重、离线上线重连和终态关闭；补料按 Created 响应处理；表单错误字段归一；隔离旧会话迟到 401。
- `src/types.ts`：列表和详情分开建模；数据 schema 使用对象；新增 Created、Evaluation 类型。
- `src/main.tsx`：补料后读完整快照，退出重置登录视图和上传缓存；保留列表时间；显示后端评估值、单位、来源与演示 provenance；产物标注所属节点。
- `src/mock.ts`：适配 raw upload、整数事件 ID 和列表类型，原有 mock 页面仍可运行。
- `src/api.test.ts`：新增接口及重连回归。
- `e2e/real-api.spec.ts`：真实浏览器验收。
- `scripts/live_check.py`：按固定 D01 SHA 导出源码并在隔离端口启动实际 API/Temporal/Worker/前端，保存日志和证据，结束后清理自建进程。

## 验收与复跑

`npm run build` 通过；`npm test` 9 项通过。mock 浏览器 2 项通过，日志在 `mock-regression/`。实际 API 预验证通过；最终已提交候选的结果见 `candidate-final/run.json` 和 `playwright.json`。桌面与 390px 结果截图已视觉检查，表格、按钮和报告可读，无页面横向裁切。

| 编号     | 实际覆盖                                                                                                                                                                        |
| -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| FE-R2-01 | 浏览器注册 A/B、A 建 2 条/B 建 1 条，独立列表、刷新恢复和注销；B 对 A 详情、事件、输入产物及代码下载均为 404。                                                                  |
| FE-R2-02 | 浏览器上传含二进制字节的 PDF fixture，与授权下载逐字节及 SHA256 对照；三节点完成；代码和报告下载；后端 demo_score=1、来源 synthetic fixture；同一任务补料至 revision=2 并完成。 |
| FE-R2-03 | 浏览器 offline/online，重新连接的 after 大于 0，页面事件 ID 与服务端终态补发完整序列相同且不重复；完成后停止重连；切换任务及账号；取消终态与 API 一致。                         |

固定联调后端 `ff177122cff05d634d6b3934bb9727d9ca1cdccb`。最终环境前端 `http://127.0.0.1:5196`、API `http://127.0.0.1:8126`、Temporal `127.0.0.1:7256`，独立 namespace/queue `p2a-d06-browser`；应用和 Temporal SQLite 各自在全新证据目录。完整复跑命令见 README 的 `scripts/live_check.py`，证据目录需换成新路径。验收脚本结束后不保留在线服务。

## 持久化与边界

迁移后原候选构建、4 项旧单元测试及启动已通过，首轮四张截图已保存并校验：`paper2agent-data/evidence/D06/3bff36c/migration.json`；D00 迁移公共材料在 `evidence/migration-20261128/`。本轮 Git 外证据同样持久保存，`candidate.json` 登记关键证据哈希和远端 SHA。

本轮是真实 API/Temporal/Worker 的演示链路验收；演示代码和合成指标不表示真实训练、模型调用或论文复现。补料路径已验，真实 API 的故障注入路径未另验，mock 失败产物回归保留。正式论文证据页码、修复次数、资源成本及科学评价仍依赖后续后端模块。本轮不宣称已完成 D07 集成或科学复现验收。
