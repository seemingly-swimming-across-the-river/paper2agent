# 首项正式任务准入：iTransformer Traffic 96→96

版本 v1.1.0 · 2026-11-29 · D08 v1.4.0 / 当前任务 v1.9.0 / 设计09 v1.0.0

结论：needs_input；规格草案 v1.1.0 revision 3，未冻结，正式运行 0。本轮基础代码提交 72d8b2d，原始基线 5ff7343。本文件给出开发者 3 号的证据和解除条件，由方案设计者决定协议口径。

## 已确认的材料

[ICLR 2024 论文](https://proceedings.iclr.cc/paper_files/paper/2024/file/2ea18fdc667e0ef2ad82b2b4d65147ad-Paper-Conference.pdf)实页 14 为数据与训练设置、实页 23 Table 10 为目标结果；已渲染核对。论文 PDF SHA256 bbc5ac19cd29b081ffeee43fec0444716258856d6017e1eb7bf5ea033bfb2000。目标为全部 862 变量、输入 96、预测 96；参考分数单独保存在宿主 evidence/paper-reference-private.json，不写入 Agent 规格。

[官方代码](https://github.com/thuml/iTransformer/tree/c2426e68ca13f74aaec08045c5c724d8ad328124)本轮固定 SHA 为 `c2426e68ca13f74aaec08045c5c724d8ad328124`。这是当前代码快照，不声称是论文发表时版本。只下载核对源码，没有执行参考实现。

Traffic CSV：17544 行、862 变量，全部有限、小时连续；SHA256 cb06463d56fa17d87f47027cd9389ceae82a69eddee51cdb61480e120dab0b16。全文只在宿主证据区。实际日期 2016-07-01 02:00 到 2018-07-02 01:00；论文实页 13 描述 2015–2016，二者是否等价仍未确认。

70/10/20 原始行数为 12280/1756/3508；保留前段 96 点上下文后，96→96 完整预测窗口为 12089/1661/3413。论文 Table 4 的 12185/1757/3509 **恰好等于仅扣输入窗口的数量**。因此不是已证实的数据缺失，应明确统计单位并冻结实际预测样本清单。

## 仍需解除的条件

| 缺口 | 放行条件 |
|---|---|
| 数据身份 | 解释时间范围差异并批准该 CSV 身份；或替换数据后重新核验 |
| 切分与指标 | 固定上述半开区间、完整预测窗口、样本 ID、train-only scaler；独立评分器固定全部变量与 horizon 的 MSE/MAE 归约 |
| 训练设置 | 论文 batch 32 与官方脚本 batch 16 二选一并写清依据；明确 10 epoch 与 early-stop patience 3 的关系及 checkpoint 选择 |
| 测试泄露 | 官方训练每个 epoch 计算/打印 test_loss；A/B 都必须移除，测试输入和标签由宿主/独立评价器控制 |
| 脚手架 | 发布编码 Agent 可见白名单；官方方法参考源码和私有分数不得默认暴露 |
| 框架与隔离 | 已验证真实 PyTorch/GPU 合成一步计算；继续验证正式方法与实际数据分片挂载，以及进程树总预算 |
| 预算 | 冻结时间、显存/内存、磁盘、修复次数与费用；落实整个进程树的资源上限 |
| A/B 可比性 | 固定模型、提示、输入、种子、评估和预算，只改变预定检查步骤，再产生不可变规格 revision |

草案暂列官方模型参数 e_layers=4、d_model=d_ff=512、heads=8、dropout=.1、Adam lr=.001；争议字段保持 null，不擅自选值。真实数据必须先拆分、只读挂载；不能把含测试段的完整 CSV 交给训练进程。

## 已有验证与本轮新增

宿主 NVIDIA RTX 5070 Ti Laptop，12227 MiB；固定 PyTorch/CUDA 安装与隔离内一步计算已通过，见 HANDOFF-v1.0.0.md。最小 bwrap canary 的 train_A、train_B、evaluation、memory/file/wall/CPU budget、源数据未改、输出目录分离共 9 项通过。训练不可写输入、不可读取未挂载评价目录及宿主路径符号链接；评价进程单独挂载合成评价材料。

前轮最小探针限制：使用合成材料与系统 Python；本轮另已通过真实 PyTorch/GPU 合成一步计算，仍不是正式方法和数据；RLIMIT 是单进程限制，不是 cgroup 总额度。请求了网络命名空间隔离，但未单独做联网验证。docker info 的失败是 Podman 模板字段不兼容，不能据此断言容器不可用。

证据根 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-admission-20261129`：traffic-audit.json、host-probes.json、python-environment.json、isolation/result.json、sources/official-code-index.json。此旧证据根中的 admission-r2 和 admission 均为历史；本轮新证据根见 HANDOFF，当前导出 admission-r3。源论文、CSV、官方代码哈希见 sources 索引。重跑准入与测试命令见 README；隔离探针参数见 `isolation_probe.py --help`，Traffic 审计见 `traffic_audit.py --help`。

D01 对接样例仅 Schema 验证，不是 HTTP/Temporal 调用；详见 INTEGRATION。下一步落实正式方法、实际评分清单和运行预算；独立评分器已实现，不重复运行四次回归诊断来充当论文进度。

## 本轮测试选择与新增证据

用户授权测试者自行选择后，本轮采用现有 CSV 作替代实验、batch16、最多10epoch、patience3、验证最优；见 test-selection-v1.0.0.json。原论文等价性仍未确认，但不再阻止这条替代测试路线。独立评分器已通过已知答案与拒绝错误输入的验证；正式样本/scaler、方法实现、白名单及整体预算仍未冻结，因此没有正式 A/B。
