# D01 集成交接

版本 v1.3.0 · 2026-11-29 · 替代 v1.2.0

当前对接固定 D01 提交 30d43e6185e48c69456ca88cbc1c66b544f36259 的 v1.1.0 契约。已核对该提交的 Schema 与先前通过校验的工作区快照逐字节一致。traffic-d01-adapter-v1.0.0.json 提供真实字段名和映射；TaskInput 1、DecisionInput 1、ReviewState 2、ReviewEvents 1 结构校验通过。后续契约若变化，需重新校验。

日期 gap_id=traffic-date-identity，选择 use_alternative/replace_data；revision 必须取当前 ReviewState，不能照抄样例 1。接受替代数据后 purpose=diagnostic，artifact_provenance=demo，scientific_conclusion=unavailable，formal_training_allowed=false。D01 示例的 succeeded 仅表示演示完成，不表示正式缺口全部解决。

当前 DecisionInput 仅支持日期/数据选择，尚不能承载 batch/checkpoint 决策；D08 域用例保留这些缺口，不向 API 发送不支持的枚举。来源字段的 demo 限制仍在，D08 真实 GPU 探针和评分结果保持独立来源，不改名 demo 强行注入。

共享材料和九种预期轨迹见 SCORING-v1.0.0.md。没有实际调用 API/Temporal/浏览器；不可将材料自检作为重启、越权、幂等验收通过。后续 D01/D06/D07 在真实环境执行这些场景。

前轮 evidence/admission-r2 和历史 28 事件校验保留为历史样例，不替代新版契约。当前正式规格 v1.1.0 revision3 仍 needs_input；当前 evidence/current-validation.json 记录本轮结果。完整证据与命令见 HANDOFF-v1.0.0.md。
