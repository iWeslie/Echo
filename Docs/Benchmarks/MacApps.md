# When does the last word appear?

[English README](../../README.md) · [中文首页](../../README.zh-CN.md) · [English models](README.md) · [Chinese models](Mandarin.md)

During live dictation you can see a word before you release the key. An app can still change it afterward. The charts distinguish three things you might want to know.

- **Model time** starts with a complete recording already in memory and ends when the warmed recognizer returns text. The blue bars show the median for each model in Echo. Total time adds up all the calls in that test.
- **Final insertion time** starts when you release the key and ends with the last edit in the destination app. The purple dots mark the median. The vertical ticks mark the 95th percentile, the time by which 95% of the samples had finished.
- **Live feedback** describes what you can see while speaking. A partially written sentence can change before it settles.

## Published Mac app measurements

The [SGLang Omni team’s Voxt evaluation](https://www.sglang.io/blog/voxt-dictation) from December 9, 2026 used 150 AASR-Bench recordings, 83 in Mandarin and 67 in English. The researchers replayed speech in real time and recorded the last editor write. The figures below pool the languages. The authors develop Voxt. They identify an M5 Max for Voxt, VoiceInk and Wispr Flow and describe a replay of the same set for Typeless.

| App | Configuration | Median | P95 |
|---|---|---:|---:|
| Voxt 2.1.4 | Local Qwen3 ASR 1.7B, recognition only | 0.13 s | 0.21 s |
| Wispr Flow | Cloud | 0.69 s | 1.08 s |
| Voxt 2.1.4 | Local Qwen3 ASR 1.7B and Qwen3-4B revision | 0.79 s | 1.52 s |
| VoiceInk | Local Whisper Large v3 Turbo and Qwen3-4B revision | 1.98 s | 2.92 s |
| Typeless | Cloud | 2.36 s | 5.15 s |

These selected configurations differ in how much they edit a transcript. For example, the two Voxt rows show the effect of adding a local revision pass. The times include any network waits during the measured interval. The study does not isolate network latency or include Echo or Doubao Input Method. You cannot subtract Echo’s model time from an app’s final insertion time to estimate a speed advantage.

## Chinese dictation while speaking

In a [June 2026 Mac comparison](https://www.leikeji.com/article/77175), Leikeji observed that Doubao’s live text trailed the speaker by about two Chinese characters during a passage. The reviewer did not time the last edit. Echo’s **Insert as You Speak** can also update earlier words. There is no shared timing measurement for these two live modes.

The [chart renderer](plot.py) contains the five published pairs of times. Running the local chart scripts redraws them alongside Echo’s CSV results. It does not rerun third-party apps.

## 中文读图指南

听写时，看到第一个字、松开地球键和最后一次文字修改常常发生在不同的时刻。

- **蓝色条形**显示 Echo 把整段录音交给已预热模型后，等到模型返回文字的耗时中位数。「累计」是这批录音每次模型调用的时间之和。
- **紫色圆点和竖线**分别表示松键到最后一次写入的中位数和第 95 百分位。以 Typeless 为例，这批样本有一半在 2.36 秒内完成，95% 在 5.15 秒内完成。
- **边说边输入**关注说话时已经能看到哪些文字。[雷科技的 Mac 评测](https://www.leikeji.com/article/77175)观察到，豆包输入法在一段口述中大约落后两个字，后文也会影响先前的识别结果。这个观察无法换算成松键后的毫秒数。

上表来自 [Voxt 开发团队的应用测试](https://www.sglang.io/blog/voxt-dictation)。他们实时回放了 83 段普通话和 67 段英文，合并统计最终写入时间。部分配置还会润色文字。测试期间的网络等待包含在总耗时里，无法单独推断网络延迟。该测试没有覆盖 Echo 和豆包输入法，两者都没有可直接加入该排名的数据。
