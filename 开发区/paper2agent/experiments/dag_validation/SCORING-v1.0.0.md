# 独立预测评分器与共享验收用例

版本 v1.0.0 · 2026-11-29 · D08 v1.4.0，设计 09 v1.0.0（补充设计 00/01/04/05/08）

## 评分器

`forecast_score.py` 不导入训练模块或 PyTorch。输入是两个 NPZ（预测、宿主私有真值）、宿主固定协议 JSON 和锁文件；输出 MSE/MAE 与来源哈希。NPZ 必须只有 values、sample_ids、channel_ids、scale_id；values 为 [样本, horizon, 变量]。样本 ID 严格覆盖冻结清单，允许乱序后按 ID 显式对齐；变量顺序必须完全一致，不猜列名或静默裁剪。

拟议 Traffic 口径：训练段独立拟合 StandardScaler，预测与真值都在同一标准化尺度上评分，scale_id 使用实际 scaler 哈希；所有完整窗口、96 个预测步和 862 变量等权平均。相互重叠的预测窗口各计一次，不按原始时间戳去重。float64 差分与累加，非有限值和溢出拒绝。正式 scaler、样本清单和口径仍须确认冻结；目前只实现和验证通用运算。

宿主在候选锁定后制作 prediction/truth/protocol 哈希锁；锁本身应保存在 Agent 不可写的评价侧。工具验证字节哈希，不能证明可写锁未被恶意替换。评分器只读取预测，不执行候选代码；预测生成的测试输入访问及私有真值分离仍需正式执行器落实。模型评分成功不自动代表论文复现，输出 paper_reproduction=false，最终科学结论由宿主独立判断。

```bash
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/forecast_score.py   --prediction <prediction.npz> --truth <host-private-truth.npz>   --protocol <protocol.json> --lock <host-lock.json> --output <new-result.json>
.venv/bin/python -m unittest discover -s 开发区/paper2agent/experiments/dag_validation -v
```

26 项测试通过（原 20 项 + 新 6 项）。已知答案 1..8 对零真值，MSE=25.5、MAE=4.5；乱序样本由 ID 对齐。独立进程评分后，用 Python math.fsum 另一实现重算一致。测试还覆盖重复/缺失/额外样本、变量错序、NaN/Inf、形状及尺度错误、真值/协议篡改、float32 输入的 float64 累加。

Git 外完整证据：`/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-scoring-gpu-20261129/known-answer/`。这些是合成已知答案，不含论文私有测试分数。

## 提供给 D01/D06 的材料

`traffic-case-v1.0.0.json` 提供 gap_id、revision、问题、证据、影响与选择；包含 9 种预期轨迹。重放命令：

```bash
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/replay_traffic_case.py --output /tmp/traffic-case-replay-new.json
```

该命令检查材料完整性并导出验收脚本，**不模拟或验证后端实现**。真实 API、Temporal、浏览器执行归 D01/D06/D07，需按 D01 新契约适配。本轮适配 D01 v1.1.0，固定提交 30d43e6185e48c69456ca88cbc1c66b544f36259 并核对哈希，见 traffic-d01-adapter-v1.0.0.json。未擅自发布公共 Schema。

- 数据日期：补传后须重新审计；确认当前 CSV 为替代数据，须保留确认人/时间/哈希/用途，不标成原论文同数据复现。
- 样本计数：已程序确认论文计数恰好对应仅扣输入窗口，不要求用户决定算术；实际预测清单按完整输入+预测窗生成。
- batch/checkpoint：论文 batch32 / 官方 batch16；完整10epoch / 最多10epoch且patience3。两个决策可分别选择，不能以实现方便擅自决定。两组均只用验证集选优，禁止训练期测试反馈。
- 确认替代数据后，同任务生成 revision3、恢复最近有效检查点，但其他训练/评分/资源缺口仍在，不能立刻启动正式训练。
- 同一幂等键同一请求返回原结果；不同请求用旧 revision 返回409。冲突幂等键、权限错误等具体 HTTP 码以 D01 契约为准。
- 等待期间不训练、不调用模型；重启后保留等待与决策；跨账号不得读取或提交；工具超时与环境缺项分别归因。

用例不附私有测试结果、测试数组、参考分数或宿主私有路径。mock 驱动模型报告的是确有证据的冲突，模拟来源仍标 demo。付费驱动模型调用为 0。

## 本轮已选择的测试路线

用户授权测试者自行选一种继续。本轮选择当前 CSV 作替代实验、batch16、最多10epoch、patience3、验证最优权重，见 test-selection-v1.0.0.json。该选择供流程测试，不伪造生产系统用户的确认记录，不证明数据与原论文等价。无需继续等待用户回答这几项测试选择；正式方法、样本清单和运行预算仍待落实。
