# D01 集成交接

版本 v1.2.0 · 2026-11-29 · D08 开发者 3 号；替代 v1.1.0，历史由 Git 保留。

本轮只读核对 D01 提交 ff177122cff05d634d6b3934bb9727d9ca1cdccb，Schema SHA256 f9ce8711b712670e963bf7f21d68b7326336d031fe699ea12858cf837534cbb0。新样例见 evidence/admission-r2/；完整来源在 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-admission-20261129/admission-r2`。

- task-input.json：结构样例，30 秒为样例预算，demo_scenario=success 是现有契约字段；**不要直接 POST 当正式执行请求**。
- task-view.json：任务 needs_input；intake failed、coding skipped、evaluation succeeded。最后一项仅表示生成阻塞摘要，metrics 为空，不表示论文评分成功。
- stage-events.json：三个节点事件，task_id 与 revision 2 一致；仅供映射验证，不写入线上事件流。
- admission-result.json：D08 自有 admission_audit 对象，不冒充 EvaluationResult。
- diagnostic-evidence.json：引用历史真实数据诊断及实际指标，paper_reproduction=false，不改名 demo。

RunManifest、ExperimentSpec、EvaluationResult 当前 provenance 仍只允许 demo。需设计者发布可表达真实来源的新契约；开发者 3 号未修改公共协议。file URI 为本机核验证据，网页下载需要宿主授权转换；其中规格和结果包含宿主证据路径，不应原样交给不可信 Agent。

本轮校验 1 TaskInput、1 TaskView、3 StageEvent 和所有引用结构/哈希；加上历史样例的 1 输入、28 事件及两项非法事件拒绝。未做 API/Temporal/SSE 或权限联调。运行命令与结果记录见 evidence/current-validation.json；20 项自动测试记录在持久证据 tests-final.txt。

DAG-01 正式论文运行未完成；DAG-02 仍只具工程证据；DAG-03 新增最小宿主隔离探针，生产框架待验；DAG-04 准入缺口有解除条件；DAG-05 保留历史全量证据；DAG-06 结构校验通过，真实来源与业务联调未完成。此次按 D08 v1.3.0 交付“尚不满足正式条件”的替代交付项，不宣称六项总验收通过。
