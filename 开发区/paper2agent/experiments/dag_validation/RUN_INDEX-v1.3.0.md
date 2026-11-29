# D08 运行记录索引

版本 v1.3.0 · 2026-11-29 · 保留前两轮历史证据

下表是首轮历史记录：fixture 或 preflight，正式论文实验尝试 0。首轮耗时仅是本地控制流耗时，不能代表训练耗时。第二轮真实数据诊断见后表，两轮都不构成论文复现。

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

每条记录位于 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/migration-20261128/D08/d08-evidence/runs/<run_id>/`，包含冻结配置、事件、逐步输出、DAG、结果与产物哈希清单。合成成功记录 MSE=0.5，独立重算一致；不是论文指标。模型调用和外部 judge 调用均为 0。

A/B 配置共享种子 7、入口版本、30 秒控制流预算和最大修复 1 次。真实配置的训练预算、模型和提示版本、数据版本与评估口径未确定，`protocol_frozen=false`；因此这 4 条预检不计入至少四次正式运行要求。

## 第二轮：真实训练数据的 CPU 工程诊断

看结果前的计划：evidence/round2-plan.json；数据内容哈希、代码哈希、依赖锁、种子、预算、指标和选择规则均已记录。每次预算 30 秒，修复上限 0，模型调用 0，运行中人工介入 0，方法由本轮人为编写，非 Agent 生成。

| 运行 ID | 条件 | 种子 | 状态 | MSE | MAE | 墙钟秒 |
|---|---|---|---|---|---|---|
| timevae-data-diagnostic-A-s7-b420f691ba | A | 7 | succeeded | 0.248751383920 | 0.431289712174 | 0.217358 |
| timevae-data-diagnostic-B-s7-72ae07ea39 | B | 7 | succeeded | 0.248751383920 | 0.431289712174 | 0.263810 |
| timevae-data-diagnostic-A-s11-84504ece6b | A | 11 | succeeded | 0.251863261310 | 0.432840293173 | 0.198244 |
| timevae-data-diagnostic-B-s11-e5c4650972 | B | 11 | succeeded | 0.251863261310 | 0.432840293173 | 0.263540 |

每条位于 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/migration-20261128/D08/d08-round2/runs/<run_id>/`。16 项测试日志 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/migration-20261128/D08/d08-round2/tests.txt`；产物清单全部核对 SHA-256，并在另一个进程重算，再用 Python math.fsum 独立归约 MSE/MAE，误差在 1e-12 相对容差内。配对分数完全一致。两次 B-A 耗时分别 0.046453 秒、0.065295 秒，仅作本轮观察，不能代表一般性能。论文参考差距不可计算，原因是方法、切分和目标均不是论文评价；正式论文复现次数仍为 0。

D01 提交 `9fd3da69b339e89f5141b4f6d181a257d2001a33` 的 Schema 校验：1 输入、28 事件和引用通过，2 个非法事件拒绝，详见 evidence/round2-contract-check.json。仅结构校验，非运行时联调。首轮已知未完成项保留；首轮旧阻塞中的数据内容哈希未核验，对 TimeVAE 已不再成立。

## 第三轮：正式任务准入

证据目录 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-admission-20261129`。revision 2 needs_input，正式运行 0；GPU 宿主可用，最小隔离 9 项通过。原产物 136+86 项哈希复核通过。数据审计与放行条件见 ADMISSION-v1.1.0.md，当轮测试与契约记录见原证据根 contract-check-r2.json。revision 1 导出仍保留在 admission/，当轮导出为 admission-r2/。

## 第四轮：独立评分与真实 PyTorch GPU 环境

证据目录 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-scoring-gpu-20261129`。26测试通过；已知答案独立重算通过。gpu-r1 因解释器挂载路径缺失在启动前失败，修复后 gpu-r2 的两个独立目录 GPU 一步计算、只读输入、评价材料隔离和实际超时终止全部通过。该 run-A/run-B 仅为隔离探针名称，不是正式论文 A/B。正式复现0、付费模型调用0。9种共享验收轨迹仅材料自检，真实API/Temporal/浏览器待其他模块联调。
