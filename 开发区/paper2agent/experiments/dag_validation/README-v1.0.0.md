# D08 独立 DAG 验证入口

版本 v1.0.0 · 2026-11-28 · 开发者 3 号首轮部分交付

任务依据：D08 v1.0.0，设计 00、01、02、03、05、07、08 v1.0.0。基线 `5ff7343d3dd8bea0a777a4971a20bbf961d28f47`，分支 `codex/D08-dag-validation`，工作区 `/tmp/paper2agent-D08`。本目录仅使用 Python 标准库，不导入归档代码、不调用模型、不读正式测试标签。

已实现归档只读清点、候选预检、合成门槛 fixture、事件和产物引用、预算及修复上限、候选产物哈希锁定、重新读取指标和清单校验。未实现真实 CodingAgent、训练执行器、容器隔离、模型成本计费、补料恢复及真实评估适配器。合成候选锁定是完整性检查，不能替代权限隔离或可信第三方签名。fixture 在一个进程中持有公开合成标签，不宣称真实数据隔离。

## 运行

从工作区根执行：

```bash
cd /tmp/paper2agent-D08
python3 -m unittest discover -s 开发区/paper2agent/experiments/dag_validation -v
python3 开发区/paper2agent/experiments/dag_validation/runner.py --config 开发区/paper2agent/experiments/dag_validation/configs/fixture_repair.json --condition B --seed 7 --budget-seconds 30 --output /tmp/d08-evidence/replay
python3 开发区/paper2agent/experiments/dag_validation/report.py /tmp/d08-evidence/replay --output /tmp/d08-evidence/replay-comparison.json
```

退出码 0 表示 fixture 成功；2 表示失败或 needs_input，详情见 result.json。每次生成独立运行目录，失败也保留配置、部分产物、事件和清单。预算仅在合成步骤边界检查，不是生产级子进程超时控制。seed 记录供配对核查，合成固定数组不因 seed 改变；不支持用此入口运行真实模型。

候选的独立预检重跑命令（将 A 改为 B 可重跑另一条件）：

```bash
python3 开发区/paper2agent/experiments/dag_validation/runner.py --mode preflight --config 开发区/paper2agent/experiments/dag_validation/configs/timevae.json --condition A --seed 7 --budget-seconds 30 --output /tmp/d08-evidence/replay
python3 开发区/paper2agent/experiments/dag_validation/runner.py --mode preflight --config 开发区/paper2agent/experiments/dag_validation/configs/itransformer.json --condition A --seed 7 --budget-seconds 30 --output /tmp/d08-evidence/replay
```

两条均应 needs_input。预检只记录已核验的阻塞，不会重新探测环境，也不会发起训练。完整归档清点可重跑：

```bash
python3 开发区/paper2agent/experiments/dag_validation/inventory.py /home/heli/文档/ChatGPT/科研论文智能体二次开发/开发区/reproducebench.tar.gz /tmp/d08-evidence/inventory-replay
```

原压缩包未修改、未加入 Git；数据未解压。metadata.json 存少量参考源码用于本角色只读核验，不得挂载给编码 Agent。清单及日志在独立目录 `/tmp/d08-evidence`，属于临时存储，机器清理 /tmp 前需由集成方归档。源码清单是成员哈希，未计算整个 36.7 GB 压缩包或数据文件内容哈希。

## 当前证据

- 12 个 unittest 通过；日志 `/tmp/d08-evidence/tests.txt`。
- 10 个 fixture 运行：8 成功、1 冒烟修复耗尽、1 needs_input。全部成功分数重新读取计算为合成 MSE 0.5。
- 4 个真实候选预检：均 needs_input；**真实实验尝试 0，不能充当至少四次正式运行**。
- 所有 14 条记录已校验产物大小和 SHA-256，见 `RUN_INDEX-v1.0.0.md`；汇总 `/tmp/d08-evidence/comparison.json`。
- 没有真实性能差距、完成率收益、时间或模型成本节省结论；两条门槛组合的因果收益也待验。

## 实例 DAG

```mermaid
flowchart TD
  G[领域缺口核验] --> S{B:规格完整?}
  S -->|否| N[needs_input:待新输入版本]
  S -->|是| M0[smoke_0]
  M0 -->|失败且有预算| R1[repair_1:代码版本2]
  R1 --> M1[smoke_1]
  M1 -->|失败| X[修复耗尽:归档部分产物]
  M0 -->|通过| T[合成 train]
  M1 -->|通过| T
  G -->|A:不启用两道门槛| T
  T --> V[合成 validation]
  V --> L[候选与评估协议哈希锁定]
  L --> E[重新读取合成预测和标签计算 MSE]
```

每次修复是不同节点，dag.json 显式保存前驱；新运行生成新 ID。真实补料后 revision 递增和断点恢复尚未实现。三前端节点分别映射 intake、coding、evaluation。
