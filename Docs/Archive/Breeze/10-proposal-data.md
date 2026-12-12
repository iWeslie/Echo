# 10 · Breeze 草稿模型、蒸馏与校准

[归档入口](README.md) · [下一步看核验与采样](11-speculative-verification.md)

**决策**　暂停。原模型依次生成一帧中的多个声音码。实验希望用较小的模型一次猜出后续几个码，再让完整模型并行核验。只有持续接受足够长的前缀，才能抵消预测、核验和回退成本。历史实验没有跨过这道门槛。这里的训练只改善预测器，不会为用户建立音色。

## 给接手 AI 的阅读顺序

先读[原报告的 10 月 27 日补测](../../Engineering/Speech/breeze-performance-2026-10-26.md)和 [Breeze 的正式解码循环](../../../Engine/echo/breeze_stream.py)中的 `_depth_frame`。下表文件名沿用 `1d706ce` 的 `Tools/` 路径。按问题选入口，避免直接跑完整训练。

| 想查的问题 | 先读哪些脚本 | 看什么 |
| --- | --- | --- |
| 缓存究竟对应哪套模型与音色 | `breeze_proposal_distill.py` | `origin` 先验证原声数据集，再绑定模型版本、音色、参考音频、适配器及数据集摘要。`slot` 在听写活跃或内存不足时中止后台工作。 |
| 教师样本如何生成 | `breeze_proposal_distill.py` | `prepare` 缓存原声编码、提示、主干状态和原模型分数。`features` 保存指定中间层。`train` 在独立拷贝中保留选定层、拟合轻量预测器。默认层索引为 0、3、7、11。 |
| 离线教师与线上逐步推理是否对齐 | `breeze_teacher_alignment_probe.py` | 按文本条件、主干状态、首帧声音码、深度状态、输出分数顺序定位首个分歧。检查单行和批量采样的区别。 |
| 能否增加预测器数据 | `breeze_on_policy_proposal_data.py`、`breeze_proposal_augment.py` | 先收集原模型自己采样的轨迹，再从训练侧隐藏状态重采样前缀。保留原始训练和验证划分。新增样本不得流入验证集。 |
| 少算几层能不能猜得准 | `breeze_pruned_proposal.py`、`breeze_early_calibration.py`、`breeze_transition_proposal.py` | 分别尝试跳层、从前层特征回归后层特征、从特征和偏移后的码预测下一步。重用早期层的执行逻辑见第 11 篇。 |
| 低位草稿能否降低带宽需求 | `breeze_distribution_probe.py`、`breeze_mse_quantization.py`、`breeze_draft_calibration.py` | 先测与完整模型的分布重叠，再按激活统计调整草稿的前馈层量化。任何低位表示均限于辅助分支。 |
| 如何修正量化误差与采样不匹配 | `breeze_proposal_qat.py`、`breeze_proposal_heads.py`、`breeze_cdf_calibration.py` | 分别做固定量化网格上的低秩修正、输出头修正、面向单行逆累积分布采样的区间校准。按码本拆开评估。 |
| 能否沿用上一帧预测 | `breeze_temporal_overlap.py` | 只读轨迹的 `manifest.json` 和张量，比较相邻帧、首码相同的帧、缓存命中的分布重叠，不生成波形。 |

## 已有证据

- 旧报告中，4 位草稿在已测位置的分布重叠约 0.70–0.97，8 位仿射草稿约 0.95–1.00，但后者没有明显计算优势。仅保留 6 层时，部分后续码本位置的重叠降到零。不要把第一个码本的命中率外推到整帧。
- 新增 8,192 个训练状态后，训练帧 11,141，保留验证帧 376。1,500 步校准把验证集单步概率重叠从 0.53585 提到 0.53925。该次隔离进程 MLX 峰值约 4,725 MiB，仅代表这轮训练。
- 上述两组数据用了不同评估对象。不能串成同一条学习曲线，也没有逐个脚本独立通过端到端验收的证据。以上均为历史记录，归档时未重新训练。

## 恢复条件和最小验证

1. 按[归档入口](README.md)还原到独立源码树。从仓库根执行，使用与该版本相符的引擎环境、MLX、mlx-audio、mlx-lm 及本地 Breeze 权重。设置 `ECHO_DATA` 指向隔离的 `Build/TestData/`，`HF_HOME` 指向其中的 `models/huggingface`。保持静音，一次只用一个 GPU 任务。
2. 只有已经核准的原声及其清单能作为输入。旧默认数据集路径、本机音色 ID、缓存与教师张量不随源码提供。先核对 `--dataset`、`--cache` 和 `identity.json`。绑定变化时新建缓存，禁止靠改摘要、跳过断言或接入日常数据来凑齐依赖。
3. 如要复现，先对少量样本核对 `--stage prepare` 输出的 `samples.json` 和各样本的 `*-teacher.safetensors`。需要中间特征才执行 `--stage features`。训练另给 `--output`，核对 `acceptance.json` 的验证轨迹。主蒸馏脚本退出码 75 表示本轮让位，应保留记录并稍后恢复。
4. 新方案先在留出集证明**每次核验能连续接受更多码**，再跑[核验与整句对照](11-speculative-verification.md)。若只提高单步平均值，停在离线分析阶段。

内部轨迹带有用途限制。保留 `prohibited_voice_training` 标记，禁止把缓存、预测器权重或合成输出交给音色微调接口、试听目录或生产模型。复现报告只共享脱敏统计。
