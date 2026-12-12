# Live dictation on Mac

[English README](../../README.md) · [中文首页](../../README.zh-CN.md) · [中文图表](live.zh-CN.svg)

**When can I press Return?** With Echo’s default hold shortcut, release Globe and press Return straight away. While the last words are still changing, Echo can queue Return and subsequent keys for up to about a second. Your app handles the keystroke. [See the shortcut behavior and limits](../Dictation.md).

![Echo on M4, two separate Mac studies and a mobile example. Dots show medians and ticks show P95.](live.svg)

## Echo on M4

**The median wait for the last edit was 83 ms when we simulated Globe release at the end of speech.** In 13 of 40 trials the text was already complete. With 120 ms of silence before release, 29 sentences were already complete. A zero means the editor needed no further changes after release. Echo can still be checking the sentence at that point.

| Pause before release | Speech | Already complete | Median | P95 | Longest |
|---:|---|---:|---:|---:|---:|
| 0 ms | All | 13 / 40 | 83 ms | 337 ms | 474 ms |
| 0 ms | Mandarin | 5 / 20 | 117 ms | 307 ms | 337 ms |
| 0 ms | English | 8 / 20 | 54 ms | 359 ms | 474 ms |
| 120 ms | All | 29 / 40 | 0 ms | 109 ms | 216 ms |
| 120 ms | Mandarin | 14 / 20 | 0 ms | 109 ms | 134 ms |
| 120 ms | English | 15 / 20 | 0 ms | 68 ms | 216 ms |

**What we timed.** We measured the time from a simulated Globe release to the last change in a real, in-process AppKit text view. This includes late corrections and punctuation. It excludes a physical keyboard, microphone, system event delivery, the trip to a different app through Accessibility and display refresh. Your editor can add delay. The test did not press Return or time delivery of a message.

**Why a message can take longer.** The last change can come from an interim result. Echo can keep working after that, even if the final result matches exactly. In the immediate-release run, the median time until Echo left the recording state was 334 ms. We checked this state about every 2 ms. The [Return queue](../Dictation.md) can hold a keystroke during that interval.

[80 trial measurements](editor.csv) · [Test sentences and warmups](prompts.csv) · [Chart code](plot.py)

### Test setup

- **Mac and software.** Apple M4, 32 GB, macOS 27.2.1, December 12, 2026. A temporary Debug test host used Echo [source snapshot e1c9f12](https://github.com/iWeslie/Echo/tree/e1c9f12a1e64b328d908f27d382167520dd89885) and its local Python 3.12.16 engine, MLX 0.32.4 and mlx-qwen3-asr 0.4.4. The test adapters ran only in the isolated host.
- **Recognition.** Qwen3 ASR 1.7B, 8-bit, and Silero VAD. Both languages ran with the default Chinese and mixed English setting. We used live insertion, the default bounded second pass, no custom words, and no separate language model for rewriting.
- **Input.** macOS `say` generated each line at rate 175. We converted it to mono 16 kHz signed 16-bit PCM, trimmed the ends at an absolute sample value of 184 and prepended 100 ms of silence. The immediate-release inputs ran from 1.56 to 4.74 seconds. The other run appended exactly 120 ms of silence to each input. We ran that condition first. Each run began with two excluded warmup sentences, then alternated 20 Mandarin and 20 English prompts.
- **Replay.** A test capture backend supplied frames at 20 ms intervals, with a shorter final frame as needed. The timer started immediately before [releasing the held session](https://github.com/iWeslie/Echo/blob/e1c9f12a1e64b328d908f27d382167520dd89885/Echo/Features/Dictation/HeldDictationRecorder.swift#L179-L187). We dispatched the key-code 63 release inside Echo. The CSV includes both the audio duration and the actual replay duration. Scheduling added up to 46 ms to a replay. The clock for the last edit starts at release after the final frame. The normal [stop path](https://github.com/iWeslie/Echo/blob/e1c9f12a1e64b328d908f27d382167520dd89885/Echo/App/AppState.swift#L918-L947), loopback WebSocket and streaming recognizer handled the rest.
- **Editor.** We connected Echo’s [live writer](https://github.com/iWeslie/Echo/blob/e1c9f12a1e64b328d908f27d382167520dd89885/Echo/Features/Dictation/LiveDictation.swift#L799-L840) to an empty `NSTextView` for each trial, substituting direct reads, `insertText` and `deleteBackward` for external focus checks and simulated typing. We timestamped each distinct string in `didChangeText()` with the same monotonic clock as release. All 80 fields matched the engine’s final text and remained unchanged for 240 ms after completion. This verification period is outside the measurement.
- **Statistics.** Subtract release time from the last change and keep the signed result. For waiting time use `max(0, signed_last_edit_ms)`. The median averages the two middle observations. P95 uses nearest rank, observation 38 of 40. We retained recognition errors. Ignoring punctuation, spacing and case, the same English sentence (en02) differed from the script in both runs. This small synthetic sample cannot predict accuracy for other speakers.

The chart uses a square-root axis to separate short waits. Read the dots for medians and the ticks for P95.

Run `python3 Docs/Benchmarks/plot.py` from the repository root to verify the sample counts and redraw the two language versions from the CSV and published numbers. This step does not run the apps.

## Published Mac results

### Voxt study

The [Voxt developers’ Mac study](https://www.sglang.io/blog/voxt-dictation) of December 9, 2026 measured **key release to final write in the editor**. It pooled 83 Mandarin and 67 English utterances from AASR-Bench. The team replayed them through a virtual microphone on an M5 Max for Voxt, Wispr Flow and VoiceInk. Typeless received the same set. P95 is the time by which 95% of trials had finished.

| App | Configuration | Median | P95 |
|---|---|---:|---:|
| Voxt 2.1.4 | Local Qwen3 ASR 1.7B, recognition only | 0.13 s | 0.21 s |
| Wispr Flow | Cloud | 0.69 s | 1.08 s |
| Voxt 2.1.4 | Local Qwen3 ASR 1.7B and Qwen3-4B revision | 0.79 s | 1.52 s |
| VoiceInk | Local Whisper Large v3 Turbo and Qwen3-4B revision | 1.98 s | 2.92 s |
| Typeless | Cloud | 2.36 s | 5.15 s |

The two Voxt configurations illustrate the cost of a separate editing pass. Network requests during the measured interval contribute to the total. The study does not isolate network time. Echo, WeChat Input and Doubao did not participate.

### Talkify study

The [Talkify benchmark](https://github.com/tornikegomareli/talkify-latency-bench) used one short English sentence on a MacBook Pro with M4 Max and macOS 26 in August 2026. Each app had one warmup, then 20 measured trials. The harness waited 300 ms after playback before stopping. Timing ran from the stop action to the last visible text change. Its 350 ms stability check was outside the timer. These [published results](https://github.com/tornikegomareli/talkify-latency-bench/blob/main/RESULTS.md) use different audio and settings from the Voxt study.

| App | Configuration | Median | P95 |
|---|---|---:|---:|
| Talkify development build | Apple SpeechAnalyzer | 123 ms | 140 ms |
| Spokenly 2.27.16 | Parakeet TDT 0.6B V3 | 189 ms | 209 ms |
| superwhisper 2.16.1 | Standard EN | 216 ms | 247 ms |
| VoiceInk 2.11 | Parakeet V3 | 324 ms | 351 ms |
| Wispr Flow 1.6.492 | Default cloud | 587 ms | 693 ms |
| Aqua Voice 0.18.22 | Avalon v1.1 cloud | 630 ms | 872 ms |
| MacWhisper 14.7 | Large v3 Turbo | 1,149 ms | 1,226 ms |

For Apple Dictation, the [Typd team](https://gettypd.app/blog/typd-benchmarks-autumn-2026/) reported about 30 ms to final text after stop in a separate 40-clip run. With a 300 ms pause before stop, they also reported frequent missing final words. A short wait on its own says little about completeness.

## WeChat Input and Doubao on mobile

[Founder Park’s comparison](https://hub.baai.ac.cn/view/50742) in November 2025 timed a mixed-language example from the end of the audio waveform until the text stopped changing. It reported approximately **1.08 s for WeChat Input** and **2.05 s for Doubao IME**. These are single mobile observations. We found no comparable Mac key-release study for those two apps. The source does not give a P95.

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

## Earlier engine measurements

The [October 20, 2026 engineering run](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Docs/Engineering/Dictation/continuous-word-latency.md#L18-L52) used a warmed, local 8-bit Qwen3 ASR 1.7B model. Seven synthetic Mandarin and mixed Mandarin–English inputs lasted 6.76 to 81.91 seconds. The [runner](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Tools/asr_continuous_acceptance.py#L112-L150) delivered 20 ms frames at speech speed.

| What the engine reported | How we measured it | Result |
|---|---|---:|
| Text while speaking | Trials with at least one nonempty partial before the stop signal | 7 of 7 |
| First partial | Stream start to first nonempty text, which can still change | 379 ms median |
| Final text | Stop signal to final engine result | 378 ms median, 190–480 ms range |

The two intervals start at different points in the sentence. Do not add them. This small, earlier test excludes the microphone, physical key events, editor writes and Return handling. It has no recorded hardware profile. It cannot tell you when a message will be sent.

[Download the seven rows](streaming.csv). Each row contains audio length in seconds, two elapsed times in milliseconds and the number of partial responses before stop. The file contains no speech or transcript.

## 中文读图指南

**说完就松开地球键，文字多久写完？** 在 M4、32 GB、macOS 27.2.1 上，用 20 句普通话、20 句英文测试，松键后等待的中位数为 **83 毫秒**，P95 为 **337 毫秒**。有 13 句在松键前已经写完。相同语音停 120 毫秒再松键，有 29 句提前写完，中位数为 **0 毫秒**，P95 为 **109 毫秒**。

- **计时范围**。用程序模拟松开地球键，记录同一进程中 AppKit 输入框最后一次实际改字的时间，包括修改标点。提前完成的样本，松键后等待按 0 计。未计入实体按键、跨应用写入和显示器刷新。应用还可能继续检查句尾，立即松键时，退出听写状态的中位耗时为 334 毫秒。[回车暂存的工作方式](../Dictation.zh-CN.md)。
- **测试条件**。两组都使用 8 位 Qwen3 ASR 1.7B 和 Silero VAD。将中英文合成语音按正常速度每 20 毫秒送入一次。每轮预热两句，正式测试共 80 次。每次输入框最终文字都与引擎输出一致，两轮都识别错了一句英文（en02），已保留在统计中。
- **Mac 参考数据**。紫色圆点和竖线分别代表中位数和 P95。[Voxt 团队](https://www.sglang.io/blog/voxt-dictation)使用 150 段中英文语音，[Talkify 团队](https://github.com/tornikegomareli/talkify-latency-bench/blob/main/RESULTS.md)用同一句英文测了 20 次。三组设备、音频和操作方式不同，请在各自组内比较。
- **微信和豆包**。[Founder Park](https://hub.baai.ac.cn/view/50742)测的是手机上从语音结束到文字稳定的一个例子，微信输入法约 1.08 秒，豆包约 2.05 秒。未找到两者在 Mac 上从松键到最后一次写入的同口径数据。

[中文对比图](live.zh-CN.svg) · [80 次测试明细](editor.csv) · [测试用句](prompts.csv) · [中文模型测试](Mandarin.md)
