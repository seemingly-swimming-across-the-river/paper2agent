# D08 首轮记录索引

版本 v1.0.0 · 2026-11-28

全部记录为 fixture 或 preflight；真实实验尝试 0，正式完整执行 0，真实 A/B 性能对照待验。耗时仅是本地控制流耗时，不能代表训练耗时。

| run_id | provenance | condition | status | repairs | human_interventions | elapsed_seconds | model_cost | metric | performance_gap |
|---|---|---|---|---|---|---|---|---|---|
| fixture-exhausted-A-b18104abb710 | fixture | A | succeeded | 0 | 0 | 0.015564626999548636 | 0 | 0.5 | 不可计算 |
| fixture-exhausted-B-9fedd83736ef | fixture | B | failed | 1 | 0 | 0.0006366439993144013 | 0 | 不可计算 | 不可计算 |
| fixture-missing-A-37cc37eb0e5c | fixture | A | succeeded | 0 | 0 | 0.0009221799991792068 | 0 | 0.5 | 不可计算 |
| fixture-missing-B-771e867bf6ec | fixture | B | needs_input | 0 | 0 | 0.0002743909990385873 | 0 | 不可计算 | 不可计算 |
| fixture-repair-A-a5f0e2b0374b | fixture | A | succeeded | 0 | 0 | 0.0009076330006791977 | 0 | 0.5 | 不可计算 |
| fixture-repair-B-2b4322d25cb5 | fixture | B | succeeded | 1 | 0 | 0.0012438789999578148 | 0 | 0.5 | 不可计算 |
| fixture-success-A-ac6789adfdea | fixture | A | succeeded | 0 | 0 | 0.0011671199990814785 | 0 | 0.5 | 不可计算 |
| fixture-success-B-9bbaf13a0a85 | fixture | B | succeeded | 0 | 0 | 0.0007365840010606917 | 0 | 0.5 | 不可计算 |
| fixture-validation-A-9d69dc7d1654 | fixture | A | succeeded | 0 | 0 | 0.0006444829996326007 | 0 | 0.5 | 不可计算 |
| fixture-validation-B-3cc89df613e6 | fixture | B | succeeded | 0 | 0 | 0.0007179149997682543 | 0 | 0.5 | 不可计算 |
| itransformer-candidate-A-796e32eed8b3 | preflight | A | needs_input | 0 | 0 | 0.00011441700007708278 | 0 | 不可计算 | 不可计算 |
| itransformer-candidate-B-e239068bdb77 | preflight | B | needs_input | 0 | 0 | 0.00011423599971749354 | 0 | 不可计算 | 不可计算 |
| timevae-candidate-A-2113632f16d8 | preflight | A | needs_input | 0 | 0 | 0.00011223100045754109 | 0 | 不可计算 | 不可计算 |
| timevae-candidate-B-c483ca34ce13 | preflight | B | needs_input | 0 | 0 | 0.00011154700041515753 | 0 | 不可计算 | 不可计算 |

每条记录位于 `/tmp/d08-evidence/runs/<run_id>/`，包含冻结配置、事件、逐步输出、DAG、结果与产物哈希清单。合成成功记录 MSE=0.5，独立重算一致；不是论文指标。模型调用和外部 judge 调用均为 0。

A/B 配置共享种子 7、入口版本、30 秒控制流预算和最大修复 1 次。真实配置的训练预算、模型和提示版本、数据版本与评估口径未确定，`protocol_frozen=false`；因此这 4 条预检不计入至少四次正式运行要求。
