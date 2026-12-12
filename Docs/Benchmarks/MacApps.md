# Live dictation on Mac

[English README](../../README.md) · [中文首页](../../README.zh-CN.md) · [中文图表](live.zh-CN.svg)

**When can I press Return?** With Echo’s default hold shortcut, release Globe and press Return straight away. While the last words are still changing, Echo can queue Return and subsequent keys for up to about a second. Your app handles the keystroke. [See the shortcut behavior and limits](../Dictation.md).

![Echo returns partial text while you speak. The purple bars show a separate study of final editor writes in four other apps.](live.svg)

## When does Echo return text?

The [October 20, 2026 engineering run](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Docs/Engineering/Dictation/continuous-word-latency.md#L18-L52) used a warmed, local 8-bit Qwen3 ASR 1.7B model. Seven synthetic Mandarin and mixed Mandarin–English inputs lasted 6.76 to 81.91 seconds. The [runner](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Tools/asr_continuous_acceptance.py#L112-L150) delivered 20 ms frames at speech speed.

| What the engine reported | How we measured it | Result |
|---|---|---:|
| Text while speaking | Trials with at least one nonempty partial before the stop signal | 7 of 7 |
| First partial | Stream start to first nonempty text, which can still change | 379 ms median |
| Final text | Stop signal to final engine result | 378 ms median, 190–480 ms range |

The two intervals start at different points in the sentence. Do not add them. This small, earlier test excludes the microphone, physical key events, editor writes and Return handling. It has no recorded hardware profile. It cannot tell you when a message will be sent.

[Download the seven rows](streaming.csv). Each row contains audio length in seconds, two elapsed times in milliseconds and the number of partial responses before stop. The file contains no speech or transcript. Run `python3 Docs/Benchmarks/plot.py` from the repository root to regenerate both charts from these rows and the published figures below.

## When does the last edit land?

The [Voxt developers’ Mac study](https://www.sglang.io/blog/voxt-dictation) of December 9, 2026 measured **key release to final write in the editor**. It pooled 83 Mandarin and 67 English utterances from AASR-Bench. The team replayed them through a virtual microphone on an M5 Max for Voxt, Wispr Flow and VoiceInk. Typeless received the same set. P95 is the time by which 95% of trials had finished.

| App | Configuration | Median | P95 |
|---|---|---:|---:|
| Voxt 2.1.4 | Local Qwen3 ASR 1.7B, recognition only | 0.13 s | 0.21 s |
| Wispr Flow | Cloud | 0.69 s | 1.08 s |
| Voxt 2.1.4 | Local Qwen3 ASR 1.7B and Qwen3-4B revision | 0.79 s | 1.52 s |
| VoiceInk | Local Whisper Large v3 Turbo and Qwen3-4B revision | 1.98 s | 2.92 s |
| Typeless | Cloud | 2.36 s | 5.15 s |

The two Voxt configurations illustrate the cost of a separate editing pass. Network requests during the measured interval contribute to the total. The study does not isolate network time. Echo, WeChat Input and Doubao did not participate. Their dashes mean no matched result is available.

## Which modes work offline?

The chart describes the selected dictation modes. Setup, model downloads, updates and optional cloud features may need a connection.

| Product | Evidence for the mode shown |
|---|---|
| **Echo** | [Download recognition and voice detection once](../Dictation.md). Both run on the Mac. |
| WeChat Input | [Section 1.6 of Tencent’s input method policy](https://wxkeyboardcms-1258476243.file.myqcloud.com/page/article/index/11.html) describes server processing. A [Mac review](https://finance.sina.com.cn/wm/2026-03-24/doc-inhsarqu1739856.shtml) shows text appearing while the speaker talks. |
| Doubao IME | [Mac features](https://shurufa.doubao.com/pc) include dialects. [Sections 1.2 and 2.3](https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/wave_ime/ime_privacy_policy.html) describe an optional offline pack and cloud processing. Check your version for the pack. [Leikeji](https://www.leikeji.com/article/77175) observed live revisions, without timing the last edit. |
| Typeless and Wispr Flow | [Typeless data controls](https://www.typeless.com/data-controls) and [Wispr Flow’s connectivity guide](https://docs.wisprflow.ai/articles/4048537120) describe cloud recognition. |
| Voxt and VoiceInk | The [study](https://www.sglang.io/blog/voxt-dictation) used local recognition and, where indicated, a local revision model. |
| Aqua Voice | [Realtime Mode](https://aquavoice.com/realtime) provides live feedback. The [Mac download page](https://aquavoice.com/download) describes its connection requirement. |
| Apple Dictation | [Apple’s Mac guide](https://support.apple.com/en-gb/guide/mac-help/mh40584/mac) explains how to check the language and whether the device can process speech locally. |
| Superwhisper and FluidVoice | [Superwhisper](https://superwhisper.com/models) and [FluidVoice](https://github.com/altic-dev/FluidVoice) offer downloadable local models. |
| Qwen IME | [The input method policy](https://terms.alicdn.com/legal-agreement/terms/privacy_policy_full/20260616185525912/20260616185525912.html) describes server processing for voice input and editing. Echo runs the Qwen3 ASR model locally. |
| Sogou IME | [Mac release notes](https://pinyin.sogou.com/mac/update_log.php) document voice input. We could not verify offline availability. |

For a different question, the [English](README.md) and [Chinese](Mandarin.md) developer tests compare how long local models take to process complete audio clips. Those times do not measure live input.

## 中文读图指南

**松手后能不能马上按回车？** 默认长按地球键听写时可以。即使最后几个字还在处理，Echo 也能暂存回车和后续按键，最多约一秒。[查看生效条件和超时处理](../Dictation.zh-CN.md)。

- **说话时多久能得到文字？** 2026 年 10 月的 7 组测试按正常语速每 20 毫秒送入一帧合成语音。每组都在停止前返回了文字，首次返回的中位耗时为 379 毫秒。后面的内容可能改变前面的字。
- **说完后引擎还要多久？** 从停止输入到最终文字，中位数为 378 毫秒，范围约 190 至 480 毫秒。两项数据起点不同，不能相加。该测试只测引擎，没有测实际按键、编辑器写入或消息发送。
- **松手后多久写完？** 紫色条形来自 [Voxt 团队的 Mac 测试](https://www.sglang.io/blog/voxt-dictation)。他们合并统计 83 段普通话和 67 段英文。Typeless 的中位数为 2.36 秒，95% 的样本在 5.15 秒内完成。该测试没有覆盖 Echo、微信输入法或豆包，无法用上面的引擎时间直接排名。
- **断网后还能用吗？** Echo 下载模型后在本机识别。[微信输入法隐私政策第 1.6 节](https://wxkeyboardcms-1258476243.file.myqcloud.com/page/article/index/11.html)说明语音会上传服务器实时处理。[豆包输入法](https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/wave_ime/ime_privacy_policy.html)区分云端识别和离线语音包，后者需确认所用版本支持并已启用。

[查看中文对比图](live.zh-CN.svg) · [下载 7 组测试数据](streaming.csv) · [中文模型测试](Mandarin.md)
