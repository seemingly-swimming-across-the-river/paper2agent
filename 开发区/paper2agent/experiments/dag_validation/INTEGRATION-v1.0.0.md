# D01 集成建议及验收边界

版本 v1.0.0 · 2026-11-28 · 建议稿，未修改公共契约

只读对照了 D01 工作区 `backend/contracts/models.py`，读取时 SHA-256 为 `e86c7edf20ff8b1fb8a4b07e65e3dbc67709e598d15a39eb53384f1abdb66510`。这是开发中快照，不是已发布固定 Schema；D01 发布后需重新校验。本目录没有导入 D01 运行环境，没有进行 Pydantic 校验、API 或 Temporal 联调。

| 建议 | 前置条件 | 失败状态/原因 | 接口影响与 fixture | 当前证据 / 待验 |
|---|---|---|---|---|
| 规格门槛交由 intake Activity 执行 | critical fields/缺口决策有明确来源 | 任务 needs_input；节点 failed，原因 critical_spec_missing | 用现有 unresolved/field_errors 描述缺项；fixture_missing | fixture-missing-B-771e867bf6ec；补料 InputPatch revision 后恢复待实现 |
| 有限冒烟修复 | D04 明确数据读取、形状、一步训练和预测格式检查 | repair_budget_exhausted | 现有 attempts 表达总尝试；建议在 configuration/artifact_refs 放每次新代码版本和前驱 | fixture-repair-B-2b4322d25cb5、fixture-exhausted-B-9fedd83736ef；真实代码修复未测 |
| 评分前要求锁定候选与协议 | 可信运行器冻结 code/checkpoint/spec/data/protocol 哈希，正式标签仅给评价端 | candidate_changed / missing_lock | candidate_lock 产物引用可先放 artifact_refs；正式必填字段由设计者决定 | 成功 fixture 的 candidate_lock.json 和篡改拒绝测试；目前仅锁合成预测/配置/标签，真实权重和权限隔离待验 |
| 领域歧义三路径 | 核验材料/冻结验证选择规则/问题清单 | needs_input 或 validation_budget_exhausted | gap ledger 产物；claims 或 parameters 附来源与假设 | resolve_gap 单测和 fixture_validation；真实协议缺口仍待补料 |
| 运行证据与来源分开表达 | 明确 demo/fixture/preflight/真实执行分类 | 不支持的 provenance 拒绝或保留为外部产物 | D01 当前 provenance 只允许 demo；不要把 D08 fixture/preflight 重标为真实；建议由设计者扩展枚举 | D08 result.json 自有结构不是 RunManifest/EvaluationResult；映射尚未完成 |
| 三节点事件归并 | D01 workflow 唯一裁决节点状态 | 内部步骤失败不等于整个 coding 最终失败 | D08 StageEvent 字段对齐，但 running/succeeded 表示内部步骤；按 attempt_id 归并后才能用于 StageView | events_success.json/events_failure.json 为小型开发样例；不能直接接 UI 就认为节点成功 |
| 失败摘要保留部分产物 | 失败结果和清单可读 | failed / needs_input | failure result 作为外部 artifact；节点三失败摘要仍由 D01 编排 | runner 保留 result/dag/events/artifact_manifest；未实现正式 ExperimentReport |

`integration_input.json` 为拟映射 TaskInput 的合成输入，不是论文输入。`events_success.json` 和 `events_failure.json` 是实际 fixture 事件摘取；哈希/文件 URI 指向本机运行产物，跨环境交接必须通过授权仓储重建 URI。公共 ArtifactRef 本地 URI 可用于开发核验，不代表网页获得下载权限。

D08 输入预算的 max_repairs=1 表示第一次执行之后允许修复一次，映射 D01 max_attempts=2；二者不能直接照抄。当前 D08 任务 needs_input 在 result.json 中表示，不作为 StageEvent.status（该字段只允许节点状态）。D01 的 demo provenance 和 1–3 次尝试限制没有在本分支改动。

## 验收状态

| 规则 | 本轮状态 | 原因 |
|---|---|---|
| DAG-01 | 未通过 | 两项候选已有独立预检记录和重跑命令；正式配对配置未冻结，实际实验 0 次 |
| DAG-02 | 部分完成 | 14 条记录清单及合成指标独立重算；真实性能和完整执行对照待验 |
| DAG-03 | fixture 层完成 | 缺规格暂停、冒烟修复/耗尽、锁定后评分与篡改拒绝已测；真实 runner 待验 |
| DAG-04 | 部分完成 | 两个真实协议缺口已定位并阻断预检；三补足路径合成覆盖，真实补足未完成 |
| DAG-05 | 本轮范围已核对 | 报告明确引用运行 ID、源哈希和日志，不作门槛性能收益归因 |
| DAG-06 | 部分完成 | 提供输入、事件与产物引用样例和三节点映射建议；固定 Schema 校验/API联调未做 |

交接后由方案设计者更新任务状态与协议。开发者未改沟通区、指导文档区、main 或 D01/D06 文件，也没有合并或推送分支。
