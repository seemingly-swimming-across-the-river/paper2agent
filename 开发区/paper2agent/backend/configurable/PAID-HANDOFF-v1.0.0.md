# D08 真实付费全流程交接

版本 v1.0.0 · 2026-11-29 · D08 DeepSeek三节点后端验收v1.0.0、总表v2.6.0；设计00/09 v1.0.0、10 v1.1.0

基线 d87ba49ef616584253b41c2b8555a4fd29d297a1（继承指定集成基线b26b52b）；分支codex/D08-dag-validation。用户本轮明确要求全量流程付费测试并将上限设为20元。专属授权/账本为 D08-paid-full-20261129-01，实际请求共10次；全部HTTP200、模型报告deepseek-v4-pro、没有未知请求重发。每次预留0.5元，总预留5元；按官方高峰价保守估算0.045306元，实际账户账单尚未核实。价格依据 https://api-docs.deepseek.com/zh-cn/quick_start/pricing/ ，输入9元/百万、输出27元/百万；估算没有扣除缓存命中和低峰优惠。不是账户硬限额。

## 实际结果

| 实验/运行 | 状态 | 独立指标 |
|---|---|---|
| 累计平方和 6abedd183ca04d25bebe3667927bfa61 / revision1 | 完整三节点通过 | MSE=0、MAE=0，独立复算一致 |
| 分组均值 2d8813853ba3470892c331c450b184ab / revision1 | 完整三节点通过 | MSE=0、MAE=0，独立复算一致 |
| 初次失败 3161e0b664664c2dae414e9dc1a42294 / revision1→2 | blocked，机器评分通过但报告不合格式 | 失败和修复保留，不计入完整通过 |

两个成功任务均从真实HTTP入口提交，实际Temporal/Worker依次执行三节点。节点一从合成说明提取规格；节点二由模型生成不同程序并在真实bwrap执行；节点三先保存机器评分，再把允许指标摘要与评分摘要引用交模型解释。最终状态由宿主判定，模型评论无法改分。task/run/revision、源码/规格/清单/输入/预测冻结绑定；授权产物可下载，私有真值及其摘要不开放API。仅外发合成材料、模型生成的合成内容和指标摘要，没有外发真实论文、仓库源码、主机路径、凭证或真值。

## 实际暴露的问题及处理

1. 首次代码响应返回code字段且函数返回JSON字符串，不符source+原生结构的契约，未执行就阻断。明确提示后，同任务revision2生成正确源码并实际评分成功。
2. 随后报告回显输入而没有summary，故整任务仍blocked。再明确每节点精确JSON字段，使用新的不可变完整运行验证，两个都通过。没有强行改解析器把坏响应算成成功。
3. 修复脚本首次把Temporal类写在局部作用域，启动失败；发生在新增付费请求之前，账本核对仍2次。修正后继续；保存启动日志。
4. 初轮response包装的billed字段沿用本地替代通道的false，已修正后续记录；真实请求以provider账本及原始响应为准，原始文件保留不回写。移除公开真值哈希后，复算工具仍从公开评分读取旧字段，发生KeyError。改为读取私有state锁，不重发已成功模型请求，两个成功运行最终均复算一致。
5. Temporal开发服务关闭出现transport shutdown warning，发生于终态与历史落盘之后；逐项结果/指标/Activity历史均已保存，不将其当作未知付费请求。

## 审查修复及验证

修复集成审查指出的评分产物绑定缺口；评分新增manifest哈希，报告请求携带已保存evaluation哈希。逐项篡改source/spec/manifest/prediction拒绝。API以Idempotency-Key持久索引绑定稳定run，先落start_outcome_unknown再派发，启动确认丢失只查询稳定workflow身份，不创建第二run；付费提交必须携带键。运行中断后再次执行进入blocked，等待对账；请求持久化后不自动重发。

免费预检13passed；最终定向回归17passed，含真实HTTP/Temporal/Worker/bwrap、篡改、幂等、未知请求和超时。前轮28项是历史结果，本轮不把二者相加。共享令牌API仍为本地验收入口，未合入原网页/原任务API，不具备生产多用户权限。单进程rlimit不是进程树聚合硬额度；本轮批准范围是短小标准库合成计算，不能宣称适用于任意不可信研究程序。

## 证据和命令

持久根 `/home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-paid-full-20261129-01`：authorization.json、ledger.json、request/response-1..10.json、http-snapshots.json、group-http-snapshots.json、*-history.json、runs/、final-audit.json、evidence-manifest.json。原始provider响应与token均保存；凭证仅内存读取，不入账本和Git。失败revision1副本在对应run/revision-1。临时执行脚本已保存为repair-command/fresh-command/group-command.py供审计，不应直接再次运行。

在持久worktree的开发区/paper2agent目录执行免费回归：

```bash
../../.venv/bin/python -m pytest tests/test_configurable.py tests/test_configurable_paid.py tests/test_d10_sandbox.py -q --basetemp=/tmp/d08-paid-replay-new
../../.venv/bin/python -m backend.configurable.recompute --run /home/heli/文档/ChatGPT/paper2agent-data/evidence/D08-paid-full-20261129-01/runs/6abedd183ca04d25bebe3667927bfa61
```

paid_acceptance.py为一次性实跑入口，campaign已经消费，重跑明确拒绝；不能删marker或另换目录绕过账本。后续付费运行须另行登记并保持累计预算边界。本轮已达到两个样例完整后端验证目标，不继续消费剩余额度。源码变更集中backend/configurable、tests/test_configurable_paid.py及D08入口文档。候选SHA在对话中交接；完整证据保存在Git外，小型摘要可入Git。
