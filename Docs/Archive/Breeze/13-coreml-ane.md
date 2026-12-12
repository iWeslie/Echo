# 13 · Core ML 与 Apple Neural Engine 辅助计算

[归档入口](README.md) · [草稿数据和身份绑定](10-proposal-data.md) · [核验规则](11-speculative-verification.md)

**决策**　没有采用这两个后端实验。保持正式 Breeze 计算和运行依赖不变。先判断要复现的是合成矩阵的可行性，还是依赖真实模型的辅助特征预测。CPU 波形解码属于另一条链路，不能由这里的结果推断其启用状态。

## 实验 A · 人工矩阵的 Core ML 前馈层

原脚本 `Tools/breeze_coreml_probe.py` 使用固定随机输入，在 MIL 中构造门控前馈层。默认二维线性层，`--conv` 切到四维卷积表示，`--palette` 对照查表布局。它不加载用户声音。转换后的 `MLP.mlpackage` 分别用 CPU、CPU 与 GPU、CPU 与神经网络引擎组合运行。每组单独记录加载时间，预热 4 次，再记录 15 次预测和中位数到 `performance.json`。

[原报告的“已排除的实验”](../../Engineering/Speech/breeze-performance-2026-10-26.md)记录了二维、四维及无损查表布局都未显示足够收益。报告没有为每种布局提供可独立引用的整句速度。这个脚本只适合判断是否值得继续研究算子映射。

## 实验 B · 真实深度模型的辅助特征

原脚本 `Tools/breeze_ane_proposal.py` 读取本地已核准的模型与适配器，生成 FP16 辅助图。输入包含位置、掩码、旋转位置编码及各层 KV 状态。原 MLX 模型保留最终核验权。该辅助图不得单独接到声码器。

1. 先追踪 `breeze_proposal_distill.origin` 和缓存中的 `identity.json`。再看 `breeze_quantized_rejection.py`、`breeze_native_prefix.py` 与 `breeze_rejection_frame.filtered` 如何准备状态和计算参考概率。
2. 基线脚本从首个训练样本取一帧，在固定的 `head=8` 位置比较。它分别允许 `CPU_ONLY` 与 `CPU_AND_NE`，每组运行 20 次，统计末 16 次的中位数和最大值，另存加载时间、最大特征误差和概率重叠。计算单元选项本身不能证明所有算子都运行在 ANE 上。
3. 核对 `recipe.json` 的模型绑定、调色板选项和输出用途，再核对 `acceptance.json` 的每个分组。`complete` 只说明流程走完。单个位置的特征比对无法证明整帧速度、连续前缀接受率、语音质量或播放流畅性。公开交接没有提供本实验的完整逐句通过记录。

## 复现前的实际限制

两个脚本都优先搜索 `Artifacts/qa/breeze-performance-2026-10-26/coreml-deps` 中的 `coremltools`。那是当时的独立环境，源码归档不提供该环境。先检查 Python、macOS、MLX、Core ML 转换工具及目标系统版本，依赖留在独立实验环境。第一个脚本在模块顶层解析参数并执行转换，静态阅读时避免直接导入。第二个脚本需要已绑定的数据集和教师缓存，见[第 10 篇](10-proposal-data.md)。

每次用新的隔离输出目录，尤其要防止 `--reuse` 混入旧图。仅保存脱敏的参数和结果。导出的模型、`inputs.npz`、特征缓存和音色绑定信息留在本地。

**重启条件**　有新硬件、转换器或算子切分方式，且能解释如何减少跨设备拷贝和等待时，再做相同输入的对照。单列转换、加载、预热、传输、预测、原模型核验及回退成本。多个文本、码本位置和留出样本验证通过后，才能进入整句静音对照。保留完整 8 位目标模型、16 个码本和原语速。
