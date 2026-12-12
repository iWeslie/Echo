# 千问与通用合成探针

[归档入口](README.md) · 代码基线 `1d706ce` · 这一组与 Breeze 共用部分合成基础设施，结论要按模型分别记录。

## 先从保留的入口判断问题

- 朗读不连贯时，查 [QwenStream](../../../Engine/echo/qwen_stream.py)、[QwenPair](../../../Engine/echo/qwen_pair.py) 和 [server.py](../../../Engine/echo/server.py)。从当次启动参数和分句事件判断是否实际走了双句。千问双句有额外的显式配对条件，不能套用 Breeze 的默认连续三路。
- 直接调用模型、真实套接字、原生播放分三步查。`Tools/tts_pair_runtime_probe.py`、`Tools/tts_pair_socket_probe.py` 和 `Tools/tts_native_pair_probe.swift` 均保留在主树。另有 `tts_stream_acceptance.py` 看准备与流式输出，`tts_socket_quality.py` 核对逐句内容和声纹，`tts_readout_acceptance.py` 复查朗读一致性。
- 先跑 `Engine/tests/test_qwen_stream.py`、`test_qwen_pair.py`、`test_qwen_reference.py` 和 `test_pcm_bridge.py`。确认同一输入、参考、适配器、随机种子、语速与分包节奏后再启动真实模型。按[归档入口](README.md)隔离数据与进程，不用历史脚本默认的人名、目录或音色 ID。

## 哪些旧实验值得恢复

以下都是原 `Tools/` 下的存档源码。优先从对应的现有回归测试和引擎代码入手，再决定是否需要恢复实验。

| 现象 | 旧入口和边界 |
|---|---|
| 两个句子共享计算后速度或音色有变化 | `tts_batch_probe.py` 试验独立双路，`tts_pair_bridge_probe.py` 直接导入该原型并接入有界队列，`tts_candidate_quality.py` 用于复核候选。先比较两路各自的文本、参考、声学码和 PCM 顺序，再看总时长。 |
| 首包快但后续供不上 | `tts_server_probe.py` 走线程化服务与 PCM 桥，`tts_packet_probe.py` 对照分包调度，`tts_codec_device_probe.py` 比较原始声码器的 CPU 和 GPU 路径。固定音频帧数，独立记录生产和渲染时钟。 |
| 参考开头变音或冷准备过久 | `tts_full_prefix_probe.py` 调查不提前知道后续文本时复用完整参考前缀的可能性。检查提示、缓存和解码器状态，参考音频不能进入输出。 |
| 语气、身份或语言条件有漂移 | `tts_short_voice_probe.py`、`tts_voice_identity_probe.py` 复现短句问题。`tts_language_probe.py` 导入后者以变更语言条件，`tts_upstream_identity_probe.py` 与固定版本上游循环对照。保持原始参考与完整码本，按变量逐个排查。 |
| 中文断句生硬 | `tts_prosody_groups_probe.py` 比较独立短句与共享文本上下文。先读 [韵律实验](../../Engineering/Speech/tts-semantic-prosody.md) 中的人工试听记录。当时共享上下文的声纹得分更高，听者却更偏好逐句生成。该合句策略未采用。 |
| 想研究微调的可行性 | `tts_voice_adapter_probe.py` 只以一条已审核同说话人样本验证 LoRA 流程。正式训练集准备和多片段训练仍查 `tts_voice_dataset.py` 与 `tts_voice_dataset_train.py`，不得把单条实验输出作为可安装音色。 |

## 保留的反例

[韵律实验中的队列复核](../../Engineering/Speech/tts-semantic-prosody.md)曾测到 34 包、161280 个采样都按顺序送达，但仍有约 144 毫秒供音空档。[流式验收](../../Engineering/Speech/tts-streaming-acceptance.md)中某轮 11 句首包为 60–142 毫秒，同轮最大虚拟 PCM 空档却达 203.34 毫秒。两次测量条件不同，应分别引用。

只有能复现到具体分句、音色或设备后端的回归时才重开对应分支。报告中保留慢句、未完成项、取消后重试结果、回退路径和新的主观复核需求。上述数字是旧版本的记录，不能充当当前安装版的性能结果。
