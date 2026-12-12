# 从声学码到 PCM，再到模型交接

[归档入口](README.md) · 代码基线 `1d706ce` · 排查音频波形差异、工作线程卡住、内存压力或从合成切回听写时使用。

## 哪些设计进入了引擎

- [BreezeStream._prepare_cpu_codec](../../../Engine/echo/breeze_stream.py) 默认允许准备 CPU 声码器，具体取决于解码器类型和内存准入。可用内存未知、低于 2048 MiB 或压力等级为 4 时跳过。预热 1、2、3 帧形状，每种连续调用两次以覆盖有历史状态的分支。核对实际 `codec_route` 后再解释性能。
- [CPUCodec](../../../Engine/echo/breeze_cpu_codec.py) 用原权重做 Float32 解码。各路可共享只读张量，`fork` 和 `reset` 隔离卷积、注意力与流式历史。声学模型仍用原 8-bit 权重与全部 16 个码本。
- [CodecPipeline](../../../Engine/echo/codec_pipeline.py) 让 CPU 波形解码与 GPU 声学计算重叠。每路待处理队列容量为 2。提交时检查取消与线程异常，退出时结束消费者并重置状态。再看 [PCMBridge](../../../Engine/echo/pcm_bridge.py) 从计算线程到事件循环的交付。两处排队时间应独立记账。
- 准备已知文字时缓存条件，完整预览可延迟加载暂时闲置的文本编码器。查 [breeze_residency.py](../../../Engine/echo/breeze_residency.py)、`_plan_prefills` 和 `complete_preview` 的传入条件。预览截断、后续内容未知或取消时，不能把未完成准备算成命中。
- [scheduling.py](../../../Engine/echo/scheduling.py) 管理限时驻留与线程优先级。排查“合成结束后第一次听写慢”时，同时看 [server.py](../../../Engine/echo/server.py) 的识别模型准入、是否卸载和是否发生页入。

## 如何读原实验

表中以 `breeze_` 开头的研究脚本已归档。`tts_supply_comparison.py` 和 `speech_handoff_probe.py` 保留在主树。

| 原 `Tools/` 文件 | 问题与结论 |
|---|---|
| `breeze_cpu_wave.py`、`breeze_wave_pipeline.py`、`breeze_wave_supply.py` | 从 CPU 单步可行性，到队列重叠，再到基线、候选、候选、基线的交替测量。供音脚本依赖其他提案模块且包含固定音色选择。重放前要在隔离副本中改成已授权测试夹具，不能照搬默认值。 |
| `breeze_wave_coreml.py`、`breeze_codec_overlap_probe.py` | 分别试过 Core ML 波形导出和两个 GPU 流。前者有数值误差，后者虽然受测波形一致，实时系数两轮从 1.546、1.462 变为 1.408、1.505，收益不稳定。两者都没有替代现有 CPU 解码器。 |
| `breeze_acoustic_pipeline.py`、`breeze_frame_probe.py`、`breeze_burst_probe.py` | 分别试验容量边界回退、整帧 GPU 计算和连续几帧一起提交。检查 EOS 之后预计算的尾帧有没有被误发或带进下一句。仅有单帧对齐结果时，仍缺完整引导、长句扩容和取消恢复的证据。 |
| `breeze_encoder_residency_probe.py`、`breeze_prefix_probe.py` | 区分完整预览后释放文本编码器与复用因果参考前缀。前者有保留条件，后者在基线以 `ECHO_BREEZE_PREFIX_CACHE=1` 显式开启，默认关闭。 |
| `breeze_performance.py`、`breeze_gpu_profile.py`、`tts_supply_comparison.py` | 可分别定位计算阶段、采集进程追踪、交替比较两套模型。追踪本身有开销。对比不同模型要串行加载，并将各自的准备时间独立列出。 |
| `breeze_process_probe.swift` | 用 Foundation Process 对比启动和优先级，排除窗口与音频图干扰。它会执行传入的程序，需先审查参数和目标程序。 |
| `speech_handoff_probe.py` | 复核合成结束后识别模型是否重新初始化。保存首个部分结果、初始化、最终收尾三条时间，勿拿第一条代替跨应用上屏时间。 |

## 证据和复测顺序

1. [10 月 26 日历史记录](../../Engineering/Speech/breeze-performance-2026-10-26.md)中释放文本编码器让 MLX 活动分配约从 3853 降至 2584 MiB，实时系数 1.273 和 1.276 基本相同。复用因果参考前缀曾把预填从约 174–181 降到 40–46 毫秒，但波形改变，短句时长也变了。不要将这两个实验合并成一项加速。
2. [10 月 27 日交接](../../Handoff/HANDOFF.md)中 CPU 解码每 80 毫秒音频耗时中位数为 32.22 毫秒，对原 GPU 的信噪比为 108.95 dB。高信噪比只能说明该批样本接近。要复核逐点一致性，另报全量差异和最大偏差。
3. 先跑 `Engine/tests/test_codec_pipeline.py`、`test_pcm_bridge.py`、`test_breeze_residency.py` 与 `test_scheduling.py`。覆盖队列满时取消、回调报错、重试后无旧 PCM、后句不能越序以及旧定时器不干扰新任务。看清测试跳过项。
4. 只有出现可重现的回归或新的硬件条件才重开旧探针。固定同一批码流和分包方式，对照首包、稳态、跨包边界、取消恢复，再测多句。保留 CPU/GPU 路径、冷暖状态、系统压力、后台识别驻留与队列峰值。最后按[多句播放交接](20-breeze-lanes.md)核对原生静音队列。
5. 历史调度实验涉及前台任务角色和临时优先级，不能把这些改动带入系统和日常 App。系统真实警告和单纯增加内存占用分开标注。后续只在隔离进程复查，保持其他应用和系统设置原样。
