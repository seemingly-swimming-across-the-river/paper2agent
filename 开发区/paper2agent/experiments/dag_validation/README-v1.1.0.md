# D08 独立 DAG 验证入口

版本 v1.1.0 · 2026-11-28 · 第二轮部分交付，替代 v1.0.0

任务依据：D08 v1.0.0，设计 00、01、02、03、05、07、08 v1.0.0。基线 `5ff7343d3dd8bea0a777a4971a20bbf961d28f47`，分支 `codex/D08-dag-validation`，工作区 `/tmp/paper2agent-D08`。旧开发说明已从当前目录删除，历史正文与首轮提交 `64d7586` 保留在 Git。没有修改沟通区、共享设计或其他开发者工作区。

## 当前交付与证据边界

| 类别 | 实际完成 | 不代表什么 |
|---|---|---|
| 归档核验 | 14 个候选目录；TimeVAE 训练 NPZ 单独提取、只读保存、内容哈希及形状核验 | 未确认 13 篇论文身份或 14 项可验收任务 |
| 合成控制流 | 首轮 10 条 fixture，含缺规格暂停、修复/耗尽和锁定后评分 | 不代表真实代码修复或论文结果 |
| 真实数据 CPU 诊断 | 第二轮 4 次计算，2 个种子各 A/B；实际拟合回归基线、验证选优、锁定、预测、独立进程评分与标量重算 | 模型不是 TimeVAE，切分不是官方测试，不能计作 D08 两项论文复现 |
| 契约校验 | 对 D01 已提交 Schema 校验 1 份输入、28 条事件及引用；2 项非法输入拒绝 | 未做 API/Temporal 联调，真实来源枚举仍有阻塞 |
| 自动测试 | 16 项通过，含真实子进程超时终止、产物篡改拒绝、切分互斥 | 未测试容器权限隔离或不可信 Agent |

正式论文复现次数仍为 0。已实现可信本地进程的 CPU 诊断执行器；论文方法适配器、CodingAgent、操作系统强制隔离、正式评估协议、补料恢复及真实修复循环仍待实现。流水线按接口只把 train/validation 交给训练进程，holdout 标签交给评价进程，但它们使用同一系统账号；文件夹分开和哈希锁定不能视为安全隔离。

第二轮模型是单步岭回归：前一时刻所有特征预测下一时刻最后一个特征，使用逐时刻已观测输入，不是多步自由预测或生成模型。训练 NPZ 的 2000 条序列按种子分为 1600/200/200，后者只叫诊断留出集。不要拿诊断误差与 TimeVAE 论文比较。

## 初始化与重跑

从独立工作区执行；第二轮依赖锁为 requirements-diagnostic.txt，使用 Python 3.12。

```bash
cd /tmp/paper2agent-D08
python3.12 -m venv .venv
.venv/bin/python -m pip install -r 开发区/paper2agent/experiments/dag_validation/requirements-diagnostic.txt
.venv/bin/python -m unittest discover -s 开发区/paper2agent/experiments/dag_validation -v
```

本机建环境实际使用 `/home/heli/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12`。没有使用 D01 的虚拟环境。第一次需要从原归档取训练输入，目标目录须不存在：

```bash
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/prepare_diagnostic.py /home/heli/文档/ChatGPT/科研论文智能体二次开发/开发区/reproducebench.tar.gz /tmp/d08-replay-data
```

先核对提取结果哈希等于 `c22a76a4c28f6cf3456ec3ecc1bef806149b723b0336fe3e27025cc769054538`。以下命令重跑单次；A 改 B、seed 7 改 11 可重跑全部配对：

```bash
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/diagnostic.py --source /tmp/d08-replay-data/training_source.npz --condition A --seed 7 --budget-seconds 30 --output /tmp/d08-replay/runs
```

每次保存独立 ID、配置、数据/代码哈希、切分 ID、实际命令、步骤起止、日志、模型、预测、评估与清单。训练、预测和评估运行在独立子进程；超时杀进程组。30 秒预算从数据初次审计之后开始，前置归档扫描/审计不在该训练流程预算内，不能当作端到端总时长上限。

原始第二轮计划在看结果前保存为 `/tmp/d08-round2/plan.json`，副本在 evidence/round2-plan.json。核验首轮和第二轮已有记录：

```bash
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/report.py /tmp/d08-evidence/runs --output /tmp/d08-evidence/recomputed.json
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/diagnostic_report.py /tmp/d08-round2 --output /tmp/d08-round2/recomputed.json
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/check_contracts.py --schema /tmp/d08-round2/d01-schemas-v1.0.0.json --output /tmp/d08-round2/contracts-rechecked.json
```

诊断重跑的四个配置齐备后，将 evidence/round2-plan.json 复制为 `/tmp/d08-replay/plan.json`，再将 diagnostic_report.py 的目录参数改为 `/tmp/d08-replay`；它会核对源码、数据版本、条件、种子与预算，拒绝同种子同条件含多个运行的隐式覆盖。

首轮标准库 fixture 和候选预检入口继续保留（runner.py 的 --mode fixture/preflight）。preflight 是阻塞清单快照，不探测环境、不启动训练。当前 TimeVAE 预检配置已更新数据哈希，正式切分仍未冻结。旧运行中的旧阻塞保留为历史，不能用于描述当前状态。

## 结果与后续

第二轮 A/B 都成功，配对 MSE/MAE 一致，B 在两次观察中多用约 0.046/0.065 秒。仅每种子一组，且固定 A 后 B 顺序；不能推出一般耗时差异、成功率提升或更好论文效果。模型调用和外部 judge 均为 0，代码是本轮人为编写的诊断基线，不是模型自主生成。

流程建议见 [验证后的建议-v1.0.0.md](验证后的建议-v1.0.0.md)。完整记录见 [RUN_INDEX-v1.1.0.md](RUN_INDEX-v1.1.0.md)，正式实验缺口见 [CANDIDATES-v1.1.0.md](CANDIDATES-v1.1.0.md)，D01 建议与验收状态见 [INTEGRATION-v1.1.0.md](INTEGRATION-v1.1.0.md)。

原归档未修改、未入 Git；只提取一份已命名的训练输入，没有执行归档源码。完整产物在 `/tmp/d08-evidence` 和 `/tmp/d08-round2`，临时存储可能被清理，交接时须保存；仓库只保留小型计划/结果证据副本。metadata.json 中参考源码仅供核验，不得挂载给编码 Agent。
