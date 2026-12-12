# 超长音、停顿与音色复核

[归档入口](README.md) · 代码基线 `1d706ce` · 排查拖长音、吞掉末字、停顿里有杂声时使用。

## 先按症状定位

| 现象 | 读哪一层 | 继续保留的行为 |
|---|---|---|
| 有声元音拖长或静音码循环，迟迟不结束 | [HoldGuard](../../../Engine/echo/breeze_guard.py) | 用汉字、数字和拉丁词估计音节数。默认按每音节 0.21 秒、每秒 12.5 帧推算，预算为估计时长的 1.5 倍另加 1.5 秒。从预算边界开始，每多一帧再给结束符增加 0.5 的 logit 偏置，最终由模型采到结束符才停。 |
| 句尾长静音或句间突发短噪声 | [SilenceCap](../../../Engine/echo/sentence_pcm.py) 与 [服务端参数](../../../Engine/echo/server.py) | 在 Breeze 的 24 kHz PCM 上按 10 毫秒窗口判断。默认先留 350 毫秒，后续恢复说话时将句中停顿限制在 1000 毫秒。句尾还有标点停顿逻辑。 |
| 感叹词单独成句，下一句之前停太久 | [SpeechSplitter](../../../Engine/echo/tts.py) | 先查 `BREEZE_INTERJECTIONS` 与换行边界。只有符合条件的语气词才并到下一句。 |
| 有音频包但播放中途断掉 | [逐句播放交接](20-breeze-lanes.md) | 同步记录 PCM 到达与渲染队列。不能把等待新包的空档记成模型生成的静音。 |

## 已经走过的弯路

- 为了处理重复，曾强制重抽重复的声音码。[代码中的实验记录](../../../Engine/echo/breeze_guard.py)指出模型能在几种静音码之间交替，重抽还改变了 280 句正常样本中的 52 句。
- [11 月 24 日复查](../../Handoff/PROGRESS-2026-11-24.md)发现，停顿后的声音若同时要求够长、够响，会删掉约 150 毫秒的正常短字、轻叹气和耳语。当前判别允许足够响且至少 30 毫秒的短字通过，也允许累计至少 180 毫秒的较弱发声通过。把不足 30 毫秒的点击、100–120 毫秒弱噪声作为负例一起测。
- 同一轮还撤回了语气词网格独有的清洗步骤。只在离线复核里删掉较弱的短音，会让试听样本与 App 的实际输出不同。保存原始输出，试听裁切只处理两端的静音，不私自去掉中间的语气词。

## 从脚本恢复证据

本节的长音、复核和评测工具均保留在主树，可直接查阅。

1. 用 `Engine/tests/test_breeze_guard.py`、`test_sentence_pcm_cap.py`、`test_sentence_pcm.py` 和 `test_tts.py` 做静音回归。复现窗口跨包和句尾刷新，比较样本值与顺序，不能只断言时长变短。
2. 有隔离样本时先用 `Tools/breeze_long_detect.py`，可读单独的 WAV 或带句子、起止时间的 `metrics-input.json`。默认标记超过 0.9 秒的稳定有声段、超过 1 秒的静音尾巴，以及有声总时长超过估计值 2.2 倍再加 0.6 秒的句子。三个标记分别统计。它们是复核线索，笑声、叹气和刻意拖腔需人工确认。
3. 新生成实验依赖 `Tools/breeze_long_eval.py`、`breeze_long_detect.py` 和 `qwen_stream_bench.py`。准备授权测试音色、隔离模型和全新的输出目录。明确传入 `--data`、`--voice-id`、`--label`、`--output`。同一组种子跑 `daily`、`long`、`mixed`、`emotion` 和 `yuanlai`，将默认多句与 `--single` 分开记录。需要分析结束帧时才启用 `--dump-codes`。若加 `--metrics`，先检查 `voice_metrics.py` 的模型和 `--centroid` 指向的隔离样本。
4. 基线默认启用两层保护。只在一次性子进程中分别用 `ECHO_BREEZE_HOLD_GUARD=0` 或 `ECHO_BREEZE_SILENCE_CAP=0` 排查因果，每次改变一个变量。用 `Tools/breeze_long_compare.py` 合并各组 `long.json`、`stream.json` 和可选的 `metrics.json`。先核对句数变化与错配，再看异常率、语速和错字率。
5. `Tools/breeze_filler_generate.py`、`breeze_grid_autoscore.py` 与 `voice_review_reasons.py` 用于生成、筛查和整理人工反馈。短句声纹相似度会波动，机评只能决定先复核哪一句。参考与微调要分别固定，不能在同一轮换掉参考、语速和保护策略后给单项改动归功。

[11 月 3 日历史评测](../../Handoff/PROGRESS-2026-11-03.md)里特定新参考与新适配器组合的 88 句没有测到长尾。该记录不能单独证明哪层保护产生了效果，也没有覆盖任意新音色和主观听感。只有出现可重复的新反例或明确的试听反馈时，才重新调整门槛。
