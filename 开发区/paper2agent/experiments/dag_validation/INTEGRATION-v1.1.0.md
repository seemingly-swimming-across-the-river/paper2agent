# D01 集成建议及验收边界

版本 v1.1.0 · 2026-11-28 · 替代 v1.0.0，旧版保留在 Git；未修改公共契约

本轮核对 D01 已提交版本 `9fd3da69b339e89f5141b4f6d181a257d2001a33` 的 `contracts/schemas-v1.0.0.json`，SHA-256 `f9ce8711b712670e963bf7f21d68b7326336d031fe699ea12858cf837534cbb0`。在 D08 独立环境通过 JSON Schema 校验了 1 份 TaskInput、28 条 StageEvent 及其 ArtifactRef；确认节点状态 needs_input 和额外 provenance 字段会拒绝。检查结果见 evidence/round2-contract-check.json。此前“尚无固定 Schema、未做 Schema 校验”的当前状态说明已删除；API、Temporal、权限与运行时联调仍未做。

| 建议 | 前置条件 | 失败状态/原因 | 接口影响与 fixture | 证据和待验 |
|---|---|---|---|---|
| intake 完成关键规格核对 | 明确指标、数据身份、方法和来源 | 任务 needs_input；节点 failed/critical_spec_missing | 沿用 unresolved/field_errors；fixture_missing | 首轮 fixture-missing-B-771e867bf6ec；补料新 revision 恢复仍待做 |
| 冒烟只做足够便宜的可运行性检查 | 可读输入、形状、一步计算、输出格式 | smoke_failure / repair_budget_exhausted | 子步骤产物和 attempt_id，不把内部成功直接当整节点成功 | 首轮修复/耗尽 fixture；第二轮 B 真实拟合小批量成功；真实 Agent 修复未测 |
| 执行器必须实际终止超时进程 | 独立进程组、预算传入执行端 | wall_clock_budget_exhausted | 保留日志、退出原因和部分产物；后端仍裁决终态 | diagnostic.bounded 的真实进程终止测试；非容器资源限制 |
| 候选与评分前置条件一起锁定 | 代码、配置、权重、数据切分和协议哈希确定 | locked artifact changed / missing lock | candidate_lock/prediction_lock 作为产物引用；正式必填字段由设计者决定 | 四次诊断先验证选优、再锁定、再预测评分；篡改权重拒绝；同账号进程仍可接触文件，强制隔离待验 |
| 保持“运行完成”和“论文结论”分开 | 方法和评分身份能辨认 | 评价不适用不得伪装成功复现 | 建议来源允许 fixture/diagnostic/真实论文运行，或独立 evidence_kind；由设计者发布契约版本 | D01 RunManifest.provenance 当前只允许 demo；D08 真实数据诊断不能改名 demo 强行接入 |
| 三节点聚合内部步骤 | workflow 唯一裁决状态、为各 run 分配身份和事件游标 | 防止内部步骤提前标绿/跨 run 游标冲突 | intake=规格，coding=冒烟/训练/验证/锁定/预测，evaluation=评分/报告 | 28 条历史示例结构通过；语义聚合、唯一任务/运行身份、SSE 联调待验 |
| 领域缺口有证据才解除 | 材料证据或限定验证候选规则 | needs_input | gap ledger，关联规格 revision 和受影响主张 | 首轮三路径 fixture；TimeVAE 评分定义和 iTransformer 测试反馈问题尚未解决 |

`integration_input.json` 是合成输入；events_success.json/events_failure.json 是首轮实际 fixture 的事件，不是第二轮训练日志。artifact URI 指向本机历史产物；发布到网页需要通过授权仓储转换，JSON Schema 通过不表示下载授权通过。D08 max_repairs=1 映射总尝试 max_attempts=2，不可直接照抄。当前诊断的 steps.json/result.json 仍是 D08 自有对象，不冒充 RunManifest 或 EvaluationResult。

## 验收状态

| 规则 | 当前状态 | 原因 |
|---|---|---|
| DAG-01 | 未通过 | 两项论文正式配置未冻结；正式复现 0 次。4 次回归诊断不能替代 2 项论文各 A/B |
| DAG-02 | 部分完成 | 首轮 14 条清单、第二轮 4 次真实数值诊断的独立重算与全量对照；论文差距仍不可计算 |
| DAG-03 | 工程层补强 | 合成缺规格/修复/耗尽证据；真实数值诊断验证冒烟、锁定、独立评分、实际超时终止；生产隔离待验 |
| DAG-04 | 部分完成 | 真实协议缺口已定位，三补足路径合成覆盖；正式论文歧义仍待材料 |
| DAG-05 | 本轮已核对 | 源码/数据/配置/日志和指标有引用；A/B 结果一样，不作性能收益归因 |
| DAG-06 | 部分完成 | 输入/事件/引用完成固定 Schema 校验；真实结果来源枚举、运行身份映射和 API/Temporal 集成未完成 |

建议方案设计者先处理来源分类与任务准入清单，再分派一个目标指标和评估材料齐备的正式任务。开发者 3 号只更新 D08 开发说明及实现，未替其他角色发布任务/设计新版。
