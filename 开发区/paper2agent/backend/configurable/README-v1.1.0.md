# D08 配置化三节点后端验收

版本 v1.1.0 · 替代v1.0.0 · 2026-11-29 · 任务：开发者3号-D08-DeepSeek三节点后端验收 v1.0.0，总表v2.6.0；设计00/09 v1.0.0、10 v1.1.0

基线 b26b52b95b1762461cddb967ad3b4e15f02e71a5。开发分支 codex/D08-dag-validation，持久工作区 /home/heli/文档/ChatGPT/paper2agent-workspaces/D08-dag-validation。只新增 backend/configurable 与 tests/test_configurable.py，既有 paid3 固定合成通道、公共演示契约和前端不修改。候选 SHA 由 Git 和对话交接登记。

## 结果

BE-D08-01 免费预检通过：28 passed、0 skipped，真实本地HTTP、Temporal服务器/Worker和bwrap执行。上轮审核环境的user namespace阻塞在获准宿主执行中不复现；未修改内核策略、未禁用隔离、未增加直接宿主执行回退。

BE-D08-02 已通过本轮两项合成实验的真实后端三节点测试：DeepSeek V4 Pro经真实HTTP/Temporal/Worker参与规格、代码和评分解释，bwrap执行，宿主先计算机器指标再请求报告，两个成功运行均独立重算一致。预算为用户本轮明确授权20元，共10次明确HTTP200请求，按已核对官方高峰价保守估算0.045306元，实际账户账单未对账。请求、失败和修复都留在同一账本，不复用旧一次性授权。详见 PAID-HANDOFF-v1.0.0.md。

BE-D08-03 通过两种小型结构：累计平方和输出列表，分组均值输出字典。变化在 cases.py 的输入材料、独立真值和本地替代模型响应；core/flow/api/评分器无需改动。cases.py 的源码是模拟模型响应，不是执行器的固定AST。实际执行接受符合大小限制的Python标准库程序，使用相同隔离边界。新论文仍需领域输入、方法/依赖、评分协议及资源配置，不代表任意论文即插即用。

BE-D08-04 复验：新增逐项源码/规格/清单/预测篡改拒绝、启动确认丢失幂等、未知请求不重发及进程中断阻断。原先仅覆盖错误结果的通过结论不够，已按集成审查补齐。关键规格缺失进入needs_input，下游无请求；错误实现完成执行但独立评分失败，模型虽声称成功，report.conclusion仍为checks_failed，机器字段和任务终态失败不被覆盖。原始模型文字单列model_commentary_untrusted，不应在产品里作为主结论。

## 流程和产物

API工厂 create_app(engine, temporal_client, queue, host_cases, token) 提供 POST /tasks（case_id）及 GET /tasks/{run_id}；用宿主注册的配置任意扩展小任务，输入契约见 task-schema-v1.0.0.json。它是专门的可配置验收入口，尚未合入原 /api/v1/tasks 或网页。Bearer令牌仅用于隔离本地验收，不声称完整多用户产品认证。

节点一先在真实隔离器预检，再请求模型提取规格，保留证据、未决项和revision；未决项或输出契约被改变时needs_input。节点二按冻结spec生成solve(data)，标准库Python程序在bwrap里执行，stdout作为JSON预测；无固定函数名以外的运算限制、无固定目标AST匹配。节点三先校验输入/预测/真值哈希并由宿主独立计算MSE/MAE，再发送允许的指标摘要供模型解释。真值不送模型、不挂给执行器、不开放下载。

每个task/run/revision贯穿请求、响应、状态事件、spec、manifest、evaluation和report；请求先落盘再调用，重复或未知结果不自动重发，Temporal maximum_attempts=1。API返回允许产物的哈希/大小/授权URI，下载只开放白名单；私有真值返回404。运行内持久锁串行化节点副作用。取消、修复循环、跨重启恢复、上传大数据、GPU及生产并发不在本轮已验范围。

## 重跑

在专属worktree的开发区/paper2agent目录运行，使用worktree根自己的.venv；依赖取基线pyproject.toml/uv.lock，不借用集成环境。

```bash
P2A_TEMPORAL_TEST=1 ../../.venv/bin/python -m pytest tests/test_configurable.py tests/test_paid3_flow.py tests/test_paid3_provider.py tests/test_d10_sandbox.py -q --basetemp=/tmp/d08-configurable-replay-new
```

basetemp选择专用新目录，pytest会清理该目录。测试启动独立Temporal开发服务、随机队列和空闲HTTP端口，全部使用替代传输，不读真实凭证。环境需要bwrap和用户命名空间权限；失败须登记环境原因，不能跳过后称通过。pytest临时输出若需保留，应转存持久证据。实际源码只读，任务不见/home、宿主凭据和其他任务数据。

持久证据：/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-configurable-20261129。tests-r1.log为初轮6项，tests-r2.log为最终28项；pytest-r2/test_live_http_temporal_two_st0 下有逐次HTTP状态、Temporal历史、9份公开请求、4个任务终态与各run产物。validation-summary.json给出完整运行ID，evidence-manifest.json覆盖文件哈希。

独立重算：在同一后端目录执行 `../../.venv/bin/python -m backend.configurable.recompute --run <持久证据中的run目录>`。该命令不调用Engine，以另一段标量归约代码检查产物哈希并复算MSE/MAE；本轮三个已执行任务均一致，详见 independent-recomputation.json。

## 流程建议与下一步

把“隔离预检→规格→执行→机器评分→模型解释”的顺序固定下来。先让一个小实验通过，再换输出结构验证可迁移性；不要只换同一个加法题的数字。模型文字只解释机器结果，不授权改分或改终态。

本轮真实付费已完成，额度与账本见PAID-HANDOFF。下一步按审查流程验收候选；新增真实论文材料、生产多用户认证、GPU和完整实验预算仍需对应实现和授权。完整后端合成流程通过不等于正式论文复现或整个产品验收通过。
