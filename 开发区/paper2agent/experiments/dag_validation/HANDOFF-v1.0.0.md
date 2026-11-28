# D08 本轮交接：评分、补料用例、GPU

版本 v1.0.0 · 2026-11-29 · 任务 D08 v1.4.0 / 总表 v1.9.0 / 设计09 v1.0.0、07 v1.1.1

基线 72d8b2d79999f908b86ef71f863721ac1275532a；分支 codex/D08-dag-validation；工作区 `/home/heli/文档/ChatGPT/paper2agent-workspaces/D08-dag-validation`。变更范围只在开发区/paper2agent/experiments/dag_validation。未改公共契约、其他开发者工作区、沟通区或原始数据。候选 SHA 以提交和对话交接为准。

## 已完成与证据

- 独立评分器及6项测试，合计26测试通过。已知答案 MSE25.5 / MAE4.5，单独进程运行并用 Python math.fsum 复算一致。
- Traffic 共用材料9场景；适配 D01 v1.1.0 提交 30d43e6185e48c69456ca88cbc1c66b544f36259，固定内容哈希。结构校验通过，不代表实际API/Temporal/浏览器通过。
- 按用户授权选择当前CSV作替代测试、batch16、最多10epoch、patience3、验证最优。测试选择已保存，真实产品仍由任务用户确认。
- 专属环境 torch2.7.1+cu128 / CUDA12.8，在 RTX5070Ti Laptop 的隔离环境真实执行前向、反向和Adam更新。探针输入 [2,96,862]，仅Linear操作，不是iTransformer。
- 两个独立可写目录、只读输入、未挂载评分真值、宿主路径/符号链接访问拒绝、超时终止及已观察到的后代进程停止通过。run-A/run-B 是环境探针，不能计作论文A/B。

持久证据根：`/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-scoring-gpu-20261129`。

| 文件 | 说明 |
|---|---|
| install.log / install-report.json / environment-lock.txt | 固定版本安装、来源与依赖 |
| tests.txt / tests-final.txt | 回归记录 |
| known-answer/ | 合成输入、宿主锁、命令、评分及独立重算 |
| gpu-r1/ | 首次失败：解释器符号链接目标未挂载，尚未启动PyTorch |
| gpu-r2/ | 修复后完整命令、逐运行stdout/stderr、GPU结果与超时证据 |
| traffic-replay.json / test-selection.json | 共用验收脚本自检与本轮选择 |
| d01-contract-check.json / d01-schemas-v1.1.0.json | 已核对提交的契约快照与校验 |
| admission-r3/ | 更新后的准入结果，仍未启动正式训练 |
| validation-summary.json / evidence-manifest.json | 汇总与文件完整性清单 |

## 重跑命令

先进入上述工作区。D08 使用自己的 .venv，Python3.12；安装依据 PyTorch 官方历史版本页 https://pytorch.org/get-started/previous-versions/ 。环境安装命令及固定结果由install-report记录；重建使用：

```bash
.venv/bin/python -m pip install -r 开发区/paper2agent/experiments/dag_validation/requirements-gpu.txt
.venv/bin/python -m unittest discover -s 开发区/paper2agent/experiments/dag_validation -v
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/gpu_probe.py --output /tmp/d08-gpu-new
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/replay_traffic_case.py --output /tmp/d08-traffic-replay-new.json
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/admission.py --spec 开发区/paper2agent/experiments/dag_validation/formal-spec-draft-v1.1.0.json --output /tmp/d08-admission-new-r3
```

GPU检查需要宿主GPU设备与bwrap权限；输出目录须不存在。当前准入命令预期返回2（needs_input），其他成功命令返回0。/tmp仅用作可重建重跑，需保留的结果转存持久证据。独立评分完整命令在 known-answer/execution.json；输出路径换成新文件即可复跑，参数约定见SCORING。

## 仍未放行的部分

正式论文A/B=0，付费模型调用=0。还没有正式iTransformer训练实现及脚手架白名单、已冻结的实际Traffic scaler/样本清单、总预算与执行器。CUDA allocator fraction只是本进程分配限制，不是整卡硬配额；没有cgroup聚合预算。GPU设备和只读sysfs暴露给探针，未宣称能抵御GPU驱动攻击。实际预测生成和私有真值控制仍须在正式执行器复验。

本轮按任务的未准入路线完成评分器、正式框架环境检查和共用用例交付。不要把“基础框架已验证”改写成“正式实验环境全部就绪”。真实补料恢复和网页权限验收由对应开发/集成任务继续完成。
