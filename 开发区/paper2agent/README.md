# D01 后端智能体脚手架

版本 v1.2.0 · 2026-11-29 · 开发者 1 号

基于当前任务 v1.2.0、开发者 1 号任务单 v1.0.0 和设计 00、01–03、07 v1.0.0。基线 `5ff7343d3dd8bea0a777a4971a20bbf961d28f47`；分支 `codex/D01-backend`。本目录只包含 D01 后端、契约、测试和启动配置，未改前端、设计或任务单。

当前默认路径是**确定性演示**：实际运行 FastAPI、SQLite、Temporal 服务、Worker 和三节点 Activity，产物为演示规格、示例代码、模拟运行清单、合成指标和报告。`succeeded` 在本演示中表示演示链路完成，不能解释为真实训练或论文复现成功。真实论文解析、OpenHands 正式任务集成、容器训练、科学评估分别留给 D03–D05。

## 第三轮补料与恢复（当前）

依据当前任务 v1.9.0、D01 v1.4.0、设计09 v1.0.0。当前 API 为 v1.1.0；新增接口与兼容策略见 [补料接入契约](contracts/补料接入-v1.1.0.md)。新建 Traffic 样例见 `examples/traffic-review-input.json`。账号隔离、Cookie/Origin、原 SSE、下载和第二轮联调启动命令保持可用。原 v1.0 契约文件保留，前端新功能接 `contracts/openapi-v1.1.0.json`、`schemas-v1.1.0.json`、`traffic-review-fixtures-v1.1.0.json`。

后端在原任务等待决策，持久化缺口、输入版本、用户来源及规格引用；确认后 revision 更新，从 intake 重算并锁定新规格后恢复。此轮全部是模拟模型与演示产物，formal_training_allowed 始终 false。微型 CSV 校验不等于正式 Traffic 数据准入。

```bash
.venv/bin/python -m examples.verify_review \
  --output /home/heli/文档/ChatGPT/paper2agent-data/evidence/D01-r3/new-validation
```

输出目录必须全新；脚本启动独立 API 18301、Temporal 17341、namespace/queue p2a-d01-r3，验证两种选择、无回答时重启仍等待、revision 冲突和幂等、恢复及两类模拟故障，结束关闭服务并保存哈希。重建和运行完整测试仍按下文命令。真实 DeepSeek V4 调用未获本轮模型与费用授权，未执行；不将 OpenHands 无调用构造测试计作付费验收。

## 第二轮持久化联调入口

依据当前开发任务 v1.8.0、D01 任务 v1.3.0、设计 07 v1.1.1；其余设计 00–03 与共同契约仍为 v1.0.0。正式工作区为 `/home/heli/文档/ChatGPT/paper2agent-workspaces/D01-backend`，首轮临时路径只作历史记录。迁移后的虚拟环境已从锁文件重新安装，入口不再引用旧 worktree。

```bash
cd /home/heli/文档/ChatGPT/paper2agent-workspaces/D01-backend/开发区/paper2agent
uv sync --frozen --python 3.12.16
.venv/bin/python -m examples.local_stack \
  --data-dir /home/heli/文档/ChatGPT/paper2agent-data/runs/D01-local \
  --api-port 18201 --temporal-port 17241 \
  --namespace p2a-d01-r2-a --queue p2a-d01-r2-a \
  --origin http://localhost:5173
```

命令保持前台运行，Ctrl+C 依次关闭 API、Worker、Temporal，数据库及日志保留。API 为 `http://127.0.0.1:18201`；D06 在自己的 web 目录启动 `API_TARGET=http://127.0.0.1:18201 npm run dev -- --host localhost --port 5173 --strictPort`。代理保留 Origin，浏览器访问 `http://localhost:5173`；不要混用 localhost 与 127.0.0.1 的前端 origin。若换前端端口，同时调整 `--origin`。本地 HTTP Cookie 不设 Secure，生产仍按原说明使用 HTTPS + Secure。

契约与 fixture 文件保持原 v1.0.0，没有接口变更。上传为 raw body；补料需当前 revision；SSE 终态发送后关闭；下载通过同源 Cookie 授权。三节点、失败、补料输入见原 API 说明。取消与终态在同一 SQLite 写事务内裁决：取消标记先提交则 cancelled，终态先提交则后续取消不改变终态。产物、快照和最终事件原子保存，重试不重复终态事件。

完整回归与双环境实进程验证：

```bash
uv sync --frozen --extra openhands
P2A_TEMPORAL_TEST=1 P2A_OPENHANDS_TEST=1 LITELLM_LOCAL_MODEL_COST_MAP=True .venv/bin/python -m pytest -q
.venv/bin/python -m examples.verify_isolation \
  --output /home/heli/文档/ChatGPT/paper2agent-data/evidence/D01-r2/new-validation
```

验证输出目录必须不存在；同时使用 API 18201/18202、Temporal 17241/17242，请先停止占用这些端口的联调服务。双环境测试先只启动 A Worker，断言 B 无事件且保持 queued，再启动 B Worker；验证各自任务、产物归属、HTTP 补料与实际 Worker 停启恢复。退出自动关闭服务，保存 SQLite、日志、下载产物、SSE、结果和 SHA256。它验证演示环境隔离，不表示真实训练容器或计算资源隔离已验收。

第二轮交接见 `D01-交接-v1.1.0.md`。OpenHands 真实调用尚无本轮模型/预算授权，保持待验；所有本轮执行均为 model_calls=0。

## 安装与启动

要求 Linux、Python **3.12.16**、uv **0.13.10**。`uv.lock` 固定传递依赖；FastAPI 0.135.1、Pydantic 2.14.4、Temporal SDK 1.23.0。从本目录执行：

```bash
uv sync --frozen --python 3.12.16
cp .env.example .env
set -a
source .env
set +a
```

分别在三个终端加载同一 `.env` 后启动：

```bash
# 终端 1：首次需要网络下载固定 CLI v1.10.1，数据库在 P2A_DATABASE 同目录
uv run --frozen python -m examples.dev_server
# 终端 2
uv run --frozen python -m backend.workflow.worker
# 终端 3
uv run --frozen uvicorn backend.api.app:app --host 127.0.0.1 --port 8101
```

可选用 `docker compose -p p2a-d01 --env-file .env up -d temporal` 替代终端 1。Compose 镜像固定为 Temporal CLI 1.10.1 的 Linux amd64 manifest digest；本次核实镜像存在，但没有实际拉取/启动 Compose 容器。实际启动验收使用固定 CLI，服务报告 Server 1.32.2。ARM64 环境需维护者提供对应镜像 digest。

每个工作区自行选择数据库父目录、API 端口、Temporal 端口、namespace 和 queue，Compose 使用不同项目名。不要让两个独立服务共享同一个 Temporal SQLite 文件。默认本地 HTTP 开发显式设 `P2A_SECURE_COOKIE=0`；HTTPS 部署必须恢复 `1`（代码默认值为 `1`），并将 `P2A_ORIGIN` 设置为工作台的精确 origin。未设置/不匹配 Origin 的写请求返回 403，包含注册、登录、注销和上传。

```bash
uv run --frozen python -m examples.live_smoke
uv run --frozen pytest -q
P2A_TEMPORAL_TEST=1 uv run --frozen pytest -q
```

最后一条会启动临时本地 Temporal 服务，验证 Worker 重启、补料、取消和 API outbox 恢复。测试使用独立临时数据库、端口与任务队列。普通测试不下载 Temporal 服务；集成测试需要网络（首次下载）和监听本机端口能力。

## API 与前端交接

- OpenAPI：`contracts/openapi-v1.0.0.json`；运行时 `/openapi.json`、`/docs`。
- JSON Schema：`contracts/schemas-v1.0.0.json`。
- 固定响应：`contracts/fixtures-v1.0.0.json`，A 两条任务、B 一条；含运行中、待补料、失败留存、成功报告、游标 4 后补发及产物正文。
- 生成器：`uv run --frozen python -m examples.export_contracts`。fixture 由真实 API/Activity 生成；重新生成会改变随机标识及时间，审核后再发布。测试核对冻结 OpenAPI、Pydantic 及 JSON Schema。

登录响应与 `/auth/me` 同形；浏览器使用同源 Cookie。前端开发代理必须保留浏览器 Origin，并让后端 `P2A_ORIGIN` 等于前端 origin。创建请求不传 owner、task_id 或 revision，它们由服务端分配；带 `Idempotency-Key`，按账户隔离，同键异请求 409。列表按 `(updated_at DESC, task_id DESC)` 排序，`next_cursor` 视为不透明字符串。

`stages` 是按 intake、coding、evaluation 排列的数组，每项都有 `stage/status/summary/artifact_refs`。取消接口 202 表示已持久化取消意图，Worker 裁决后才返回终态。补料 `{revision, paper_text, evaluation_request?}` 仅允许 needs_input 状态，revision 增加；当前响应可能仍为 needs_input，随后由 Worker 推进。阶段没有 needs_input 枚举，待补料阶段为 running，任务状态为 needs_input。

SSE 使用事件名 `stage`、整数 `id` 和 StageEvent JSON；支持 `after` 或 `Last-Event-ID`，同时出现时 `after` 优先。活动任务每 0.5 秒发送保活注释，终态补发完成后关闭。注销后已有 SSE 也会停止。上传是原始 `application/octet-stream` 请求体，上限 2 MiB，返回完整 ArtifactRef；不是 multipart。下载校验账户与 SHA256，以附件方式返回；详情、事件、补料、取消、下载对其他账户统一 404。

## 实现与恢复边界

`backend/contracts` 定义机器契约，`backend/api` 处理 HTTP/账户授权，`backend/store.py` 负责 SQLite 原子事务，`backend/workflow` 负责 Temporal Workflow 与 I/O Activities。`CodingAgent`、`JobRunner` 端口分别位于 coding、runner；D04 实现正式作业，当前不宣称 Docker runner 已实现。

任务创建与 outbox 在同一个事务中持久化。API 后台按稳定 Workflow ID 补交，用 REJECT_DUPLICATE 防止丢失回执后重复执行。Activity 的事件、产物和快照同事务提交，按 revision/action/stage 去重；Worker 重启依赖 Temporal 历史回放。取消意图持久化到任务记录，由 Workflow 每节点前后、待补料每秒读取，当前没有独立 Temporal signal 端点。此轮不涉及真实训练检查点恢复。

账户密码使用 Argon2，服务端生成一对一 account_id；会话随机 token 的 SHA256 入库，24 小时到期，注销撤销。没有开放自选 owner。此脚手架没有实现邮件验证、找回密码、登录限速、数据库迁移、生产运维及大文件对象存储。`budget_exhausted` 是可选演示故障注入，尚不代表真实计算资源预算控制；正式预算在 D04 执行端实现。

## OpenHands 上游与小型修改示例

官方来源：https://github.com/OpenHands/software-agent-sdk

查阅源码固定 SHA：`4a2b9508e31c90e59145d1dd39368022465ceb6b`，MIT。选择依据：其 Python >=3.12 和 SDK/Tools 1.64.1 支持本轮明确的 Agent、Conversation、工具及成本接口。实际安装 `openhands-sdk==1.64.1`、`openhands-tools==1.64.1`，可选依赖及传递依赖均在 `uv.lock`。本机独立上游源码位于 `/tmp/paper2agent-upstream-sdk`，未混入应用 Git 历史。可重新取得：

```bash
git clone https://github.com/OpenHands/software-agent-sdk.git /tmp/paper2agent-upstream-sdk
git -C /tmp/paper2agent-upstream-sdk checkout --detach 4a2b9508e31c90e59145d1dd39368022465ceb6b
uv sync --frozen --extra openhands
LITELLM_LOCAL_MODEL_COST_MAP=True OPENHANDS_SUPPRESS_BANNER=1 \
  uv run --frozen --extra openhands python -m examples.openhands_small_edit \
  --workspace /tmp/p2a-openhands-check-001
```

上述无凭证命令已通过：实际构造 SDK Agent/LocalConversation/自定义工具，`model_calls=0`；没有运行官方需要凭证的 hello-world，也没有完成真实模型代码修改。本次按任务单的无凭证分支交付真实模式命令，状态为**待验**：

```bash
# 从环境提供 LLM_API_KEY、LLM_MODEL，可选 LLM_BASE_URL，不要写进仓库
LITELLM_LOCAL_MODEL_COST_MAP=True OPENHANDS_SUPPRESS_BANNER=1 \
  timeout --signal=INT --kill-after=10s 120s \
  uv run --frozen --extra openhands python -m examples.openhands_small_edit \
  --workspace /tmp/p2a-openhands-real-001 --real
```

适配器只暴露单文件读取/替换工具，不暴露 shell 或任意路径；工作目录必须全新，防止不明结果被同路径静默重试。上限 5 次 Agent 迭代、SDK 成本上限 0.10（取决于模型成本元数据），关闭 LLM 自动重试。保留 `example.py`、`change.patch`、`audit.json` 和 Conversation 历史。真实调用前审查模型定价；未知调用结果保留原目录。输出代码不会自动执行。这个工具级限制不是完整 OS 沙箱，正式隔离仍由 D04 runner 实现。

适配器使用 `LocalConversation(profile_store_dir=...)` 避免 SDK 默认写用户目录，禁用用户/公共 skills。固定 SDK 版本发生变化时需要复验该接口。源码许可证与版本记录见 `examples/upstream-lock.json`、`examples/OpenHands-LICENSE.txt`。
