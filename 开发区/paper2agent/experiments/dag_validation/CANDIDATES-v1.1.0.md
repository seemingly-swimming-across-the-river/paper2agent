# 候选核验、领域缺口与后续条件

版本 v1.1.0 · 2026-11-28 · 替代 v1.0.0；旧版保留在 Git

清点证据：`source_inventory.json`，完整成员列表 `/tmp/d08-evidence/inventory/members.jsonl`，源文本 `/tmp/d08-evidence/inventory/metadata.json`。本次完整遍历确认 14 个一级候选目录；未确认 13 篇论文身份，也未宣布 14 个可验收任务。

| 项目 | TimeVAE（低数据体积候选，未确认低算力） | iTransformer（领域协议候选） | BSPM（备选） |
|---|---|---|---|
| 暂定任务键 | timevae-candidate | itransformer-candidate | bspm-candidate |
| 数据成员 | source/sine_subsampled_train_perc_20.npz，1,836,431 字节；已提取并核验为 float64 [2000,24,5]，均为有限值、无重复完整序列 | source/traffic.csv，136,478,119 字节 | source/gowalla/train.txt 4,633,414 字节，test.txt 1,372,559 字节 |
| 论文材料 | 本目录无论文文件，身份和页码待补 | architecture.pdf 198,519 字节，内容与身份未读验 | 本目录无论文文件 |
| 脚手架 | run_timevae.py/dataloader.py 存在，白名单未发布 | run_itransformer.py/dataloader.py 存在，白名单未发布 | run_bspm.py/dataloader.py 存在，白名单未发布 |
| 静态资源线索 | TensorFlow；VAE最多1000 epochs；评估网络5000 iterations | PyTorch；显式 CUDA；10 epochs | PyTorch/torchdiffeq；有 CUDA Event；稠密邻接转换 |
| 独立评估 | 未发现独立入口；现有评分含义需确认 | MSE/MAE嵌于训练脚本；需拆分隔离 | Recall/NDCG嵌于脚本；需独立环境及划分 |
| 预计耗时 | TimeVAE 训练未测；回归诊断实测约 0.20–0.26 秒，不可外推 | 未测，当前 GPU 不可用 | 未测，不作为已就绪 CPU 替代 |
| 当前状态 | CPU 数据诊断 4 次已完成；论文复现仍 needs_input，未冻结正式 A/B | needs_input，未冻结正式 A/B | 未运行、未正式选定 |

D08 独立 Python 3.12 环境已安装 NumPy 2.3.5 和 JSON Schema 校验依赖，未安装 torch/tensorflow；nvidia-smi 报无法与驱动通信。docker 实际转向 Podman，docker info 在当前沙箱中因 `/run/user/1000/libpod` 只读失败。因此“容器隔离不可用”仅指本次验证没有成功，不断言宿主机永远不能运行。未做付费调用。安装范围仅为独立 D08 环境，未部署深度学习训练栈。

## 真实领域缺口登记

两条对应规格 revision=1，发现阶段 intake。处理证据是带源哈希的静态核验和 preflight needs_input 运行，不是已完成领域修复。

| 缺口 | 已查来源与定位 | 决策与置信依据 | 影响与后续 |
|---|---|---|---|
| TimeVAE 评价对象及独立测试定义 | run_timevae.py:53–66 以 seed=123 划 train/valid；662 调用该划分；683–689 对训练数据重构后将 x_decoded 和 new_x_decoded 传入 predictive_score_metrics；572–654 定义预测网络评分 | 高置信识别该调用的数据流；无法从当前材料确认它是否是目标论文评价，转 needs_input | 需要论文目标表格、正式指标、合法测试划分及独立 evaluator；不得把这个数字称为论文复现成绩 |
| iTransformer 测试反馈与选优定义 | run_itransformer.py:517–521 每个 epoch 计算并输出 val/test loss；525–527 保存最后一轮为 checkpoint.pth 并重载 | 高置信识别脚本行为；文件名 best_model_path 不证明按验证集选优 | A/B 都必须移除训练期测试反馈，明确验证集选优规则后锁定候选；不能只在 B 组修正而让 A 组泄露测试 |
| BSPM 路径/CPU可执行性 | run_bspm.py:661 数据路径为 reproducebench/source/gowalla，与真实成员 reproducebench/bspm/source/gowalla 不同；274/286 使用 CUDA Event/synchronize | 静态可确认，尚未运行 | 即使 device 有 CPU fallback，也不保证完整路径可 CPU 运行；暂不替换为“已就绪低资源任务” |

可复用检查清单：确认模型评价对象；确认训练/验证/测试身份；确认 scaler 仅拟合训练集；确认窗口边界与样本 ID；检查训练日志是否含测试反馈；验证候选选择来自验证集；冻结指标 reduction、单位及方向；核验实际保存的 checkpoint；确认 CPU 分支未残留 CUDA 调用；独立验证数据版本、白名单、预算和评估环境。

## 三条补足路径的证据边界

`resolve_gap` 和测试覆盖：材料证据补足、限候选数的验证集裁决、不可裁决转 needs_input。验证裁决强制 split=validation，拒绝 test 和超预算候选。材料 fixture 中的页码是合成输入，不能当作真实论文证据；真实两项仍处于第三条路径。此轮没有将参考答案或正式测试分数用于假设选择。

## A/B 正式冻结前置条件

两组保持同一论文/实验变体、数据内容版本和切分、模型/提示版本、合法脚手架、种子、总预算、修复上限、评估协议和环境；只有 B 启用阻断规格和冒烟门槛。两组都保持数据隔离及候选锁定。当前 configs 仅登记论文配对意图（seed=7），TimeVAE 训练数据内容哈希已补齐，正式预算与官方切分仍待定，protocol_frozen=false，不能宣称已冻结正式试验。第二轮单独冻结的是回归工程诊断计划，与论文试验严格区分。最终测试结果不用于补足歧义、选优或修复。材料补齐后还需实现真实执行适配器，重新冻结配置，至少运行两任务各 A/B 一次。

## 第二轮新增事实

TimeVAE 训练 NPZ 内容 SHA-256：`c22a76a4c28f6cf3456ec3ecc1bef806149b723b0336fe3e27025cc769054538`，数值范围约 [-0.9991,1.9997]。这证明这份训练输入可供小型 CPU 数值程序读取，不证明论文材料齐全。人为定义的诊断 80/10/10 切分只使用该训练输入；官方测试没有接入。两次配对实际命令、模型快照、预测和分数见 RUN_INDEX-v1.1.0.md。
