# D08 开发与验证入口

当前任务为配置化三节点后端验收（总表v2.6.0），见 [后端交接](../../backend/configurable/README-v1.1.0.md)。下文保留前轮Traffic/评分/GPU证据，真实DeepSeek本轮合成后端三节点已通过，详见后端交接。

版本 v1.5.0 · 2026-11-29 · D08 开发者 3 号；替代 v1.4.0，历史由 Git 保留。

依据：当前开发任务 v1.9.0、D08 任务 v1.4.0；新增设计 09 v1.0.0；设计 00/05/08 及并行开发规范 07 v1.1.1。分支 `codex/D08-dag-validation`，工作区 `/home/heli/文档/ChatGPT/paper2agent-workspaces/D08-dag-validation`。本轮选择 iTransformer Traffic 96→96，交付任务允许的“正式准入阻塞与解除条件”，没有启动正式 A/B。

- 新增 `admission.py`：核对十类必需条件与证据哈希；未冻结或有缺口即退出 2，不启动训练。
- 新增 `traffic_audit.py`：实际核对完整 Traffic 数据的时间、形状、有限值与窗口边界。
- 新增 `isolation_probe.py`：真实执行最小 bwrap 隔离与资源限制探针，9 项通过。尚未验证正式框架、GPU 和进程树总预算。
- 保留此前 10 条合成 fixture、4 条预检和 4 次真实数据 CPU 回归诊断；它们都不是论文复现。

正式复现次数仍为 **0**。GPU 实际存在；旧“CUDA 不可用”来自受限环境，已从当前说明删除。当前 D08 已安装固定 torch 2.7.1+cu128，并通过隔离内 GPU 前向、反向、Adam 更新及超时停止检查。正式 iTransformer 方法和资源总额度尚未准入。

## 验证与重跑

```bash
cd /home/heli/文档/ChatGPT/paper2agent-workspaces/D08-dag-validation
.venv/bin/python -m unittest discover -s 开发区/paper2agent/experiments/dag_validation -v
.venv/bin/python 开发区/paper2agent/experiments/dag_validation/admission.py --spec 开发区/paper2agent/experiments/dag_validation/formal-spec-draft-v1.1.0.json --output /tmp/d08-admission-new
```

输出目录须不存在；当前规格预期退出 2（needs_input）。规格中的 file URI 指向持久证据，移机须重新绑定并核对哈希。准入程序仅核对证据完整性和人工确认的状态，不自动证明声明正确，也不提供安全执行服务。依赖见 requirements-diagnostic.txt。

当前完整证据：`/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-admission-20261129`。历史证据已迁至 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/migration-20261128/D08/`，本轮逐项复核 136+86 个产物。旧记录内部 /tmp URI 保持原样，可按 d08-evidence/d08-round2 同名目录映射，未回写历史哈希。

入口：[正式准入](ADMISSION-v1.1.0.md)、[候选](CANDIDATES-v1.3.0.md)、[D01 对接](INTEGRATION-v1.3.0.md)、[运行索引](RUN_INDEX-v1.3.0.md)、[流程建议](验证后的建议-v1.2.0.md)。原归档不修改、不提交；论文、完整数据和参考分数只放独立证据存储，不提交给编码 Agent。

本轮新增：[评分器及 Traffic 补料用例](SCORING-v1.0.0.md)、[GPU 与本轮交接](HANDOFF-v1.0.0.md)。26 项测试通过；真实 GPU 探针通过；当前规格为 v1.1.0 revision3。当前证据目录 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-scoring-gpu-20261129`。上文 20261129 admission 目录为前轮历史，保留不改写。
