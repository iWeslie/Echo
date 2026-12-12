# Live dictation on Mac

[English README](../../README.md) · [中文首页](../../README.zh-CN.md) · [中文图表](live.zh-CN.svg)

**When can I press Return?** Echo can queue Return while it finishes a sentence. In our TextEdit test, 35 of 40 immediate Return trials produced the full transcript followed by one line break. Incomplete drafts also occurred in 4 of 40 trials without Return. Check the last words before sending a message. [Shortcut behavior and limits](../Dictation.md)

![Echo in TextEdit on M4, plus two independent Mac studies. Dots show medians and ticks show P95.](live.svg)

## Echo in TextEdit

**82 ms median, 338 ms P95** from simulated Globe release to stable text in a separate TextEdit process. These times cover the **36 of 40** release-only trials that matched the recognizer’s final text. In 12 of those, the last visible change came before release. Incomplete drafts have no completion time and stay in the denominator for the text checks.

| Action | Speech | Exact match | Already visible | Median | P95 | Longest |
|---|---|---:|---:|---:|---:|---:|
| Release only | All | 36 / 40 | 12 | 82 ms | 338 ms | 385 ms |
| Release only | Mandarin | 20 / 20 | 7 | 78 ms | 298 ms | 338 ms |
| Release only | English | 16 / 20 | 5 | 88 ms | 385 ms | 385 ms |
| Immediate Return | All | 35 / 40 | 10 | 91 ms | 398 ms | 531 ms |
| Immediate Return | Mandarin | 20 / 20 | 5 | 108 ms | 345 ms | 531 ms |
| Immediate Return | English | 15 / 20 | 5 | 51 ms | 398 ms | 398 ms |

**What happened to Return?** We queued a simulated Return within 0.15 ms of release. The test bridge posted it to TextEdit a median of **274 ms** after release (P95 **475 ms**). [Echo’s queue](../Dictation.md) waits for the recognizer even when the words look complete. This time measures key dispatch. No messages were sent.

**What went missing?** All 40 Return trials ended in a single newline. In five cases only part of the English transcript appeared before it. The writer reported a change or mismatch when it read back the text. Echo still had the complete recognition result. All 40 pairs had identical final recognizer output. One sentence was cut short only in the Return condition. A single pair cannot establish what caused the difference.

| Incomplete drafts | Prompt IDs |
|---|---|
| In both trials | `en03`, `en04`, `en06`, `en18` |
| Only with Return | `en08` |
| Only without Return | — |

**Why did the writer stop?** In a separate diagnostic replay, TextEdit changed `move the` to `Move the` between two reads. The same capitalization change occurred with `did you` and `remind me`. [Echo’s writer](https://github.com/iWeslie/Echo/blob/11d1cc5037e8ca8f6e086cadd127c6f7918575ed/Echo/Features/Dictation/LiveDictation.swift#L973-L984) stopped when the document differed from the text it expected. All three phrases reproduced this behavior with and without Return. Both replays of `en08` completed, so the cause of that original failure remains open. These diagnostic runs are outside the 80 trials.

**Recognition and insertion are different checks.** A match requires the exact text that Echo recognized, including punctuation, with one trailing newline only in the Return condition. In both runs, `en02` began with “我” instead of “I”. That recognition error remains in the timing sample. We ignored punctuation, spacing and case only when comparing speech recognition with the prompt.

[80 trials in 40 pairs](textedit.csv) · [Sentences and warmups](prompts.csv) · [Chart code](plot.py)

### How we timed the window

- **Test setup.** Apple M4, 32 GB, macOS 27.2.1, December 12, 2026. A temporary Debug host used [Echo source 11d1cc5](https://github.com/iWeslie/Echo/tree/11d1cc5037e8ca8f6e086cadd127c6f7918575ed) and the local models described below. An isolated background TextEdit instance opened a blank plain-text document. The test cleared and verified it between trials.
- **Audio and keys.** After two warmups, we replayed each of the 40 synthetic prompts twice at speech speed, in 20 ms frames, with no added pause at the end. Odd-numbered prompts ran without Return first. Even-numbered prompts ran with Return first. The largest scheduling delay for a chunk was 158 ms. The longest replay overran the audio duration by 57 ms. Timing began at simulated release, after the last audio chunk. We supplied Return down and up directly to [Echo’s key queue](https://github.com/iWeslie/Echo/blob/11d1cc5037e8ca8f6e086cadd127c6f7918575ed/Echo/Services/System/SystemServices.swift#L446-L520).
- **Cross-app writes.** Echo’s streaming writer sent Unicode events, corrections and any queued Return through a helper targeted to the TextEdit process. The writer checked the test document’s text through Accessibility. We compared the document with the final transcript about 350 and 500 ms after Echo left the recording state. The verification time is outside the latency measurement.
- **Visible text.** ScreenCaptureKit sampled only the test window at up to 60 frames per second. We used the frame display timestamp and the release timestamp on the same monotonic clock. We compared dark pixels in the text area, including punctuation, with the final frame. We counted the first frame that stayed within eight pixels of that final mask, allowing for slight differences in font rendering. Window frames have about 17 ms resolution at best.
- **Limits.** The helper adds overhead and bypasses foreground app selection and global key delivery. The recording measures the composited window. Physical switch travel, microphone capture, panel response and the installed Release build were outside this test. Results can vary with editor settings, language, machine load and speech.
- **CSV.** `signed_final_frame_ms` is the frame timestamp minus release time. A negative value means writing finished early. `wait_ms` is the remaining wait, bounded below by zero. Both fields are blank on incomplete trials. The median averages the middle pair for even counts. P95 uses nearest rank among complete trials. Fewer than 95% of attempts completed in either group, so an all-attempt completion P95 is unavailable. `return_posted_ms` records dispatch to TextEdit, including when a draft was incomplete.

## Earlier in-process measurements

An earlier run used an AppKit text view inside the test process and did not press Return. It excludes cross-app delivery and display refresh. **83 ms** was the median remaining wait for the last edit with no added pause. With 120 ms of silence, **29 of 40** sentences were already written at release. The last edit occurred a median of **58 ms before release**. The other 11 sentences took a median of **68 ms after release**.

| Pause before release | Already complete | P95 remaining wait | Longest wait |
|---|---:|---:|---:|
| None | 13 / 40 | 337 ms | 474 ms |
| 120 ms | 29 / 40 | 109 ms | 216 ms |

[80 in-process measurements](editor.csv)

### Earlier test setup

- **Mac and software.** Apple M4, 32 GB, macOS 27.2.1, December 12, 2026. A temporary Debug test host used Echo [source snapshot e1c9f12](https://github.com/iWeslie/Echo/tree/e1c9f12a1e64b328d908f27d382167520dd89885) and its local Python 3.12.16 engine, MLX 0.32.4 and mlx-qwen3-asr 0.4.4. The test adapters ran only in the isolated host.
- **Recognition.** Qwen3 ASR 1.7B, 8-bit, and Silero VAD. Both languages ran with the default Chinese and mixed English setting. We used live insertion, the default bounded second pass, no custom words, and no separate language model for rewriting.
- **Input.** macOS `say` generated each line at rate 175. We converted it to mono 16 kHz signed 16-bit PCM, trimmed the ends at an absolute sample value of 184 and prepended 100 ms of silence. The immediate-release inputs ran from 1.56 to 4.74 seconds. The other run appended exactly 120 ms of silence to each input. We ran that condition first. Each run began with two excluded warmup sentences, then alternated 20 Mandarin and 20 English prompts.
- **Replay.** A test capture backend supplied frames at 20 ms intervals, with a shorter final frame as needed. The timer started immediately before [releasing the held session](https://github.com/iWeslie/Echo/blob/e1c9f12a1e64b328d908f27d382167520dd89885/Echo/Features/Dictation/HeldDictationRecorder.swift#L179-L187). We dispatched the key-code 63 release inside Echo. The CSV includes both the audio duration and the actual replay duration. Scheduling added up to 46 ms to a replay. The clock for the last edit starts at release after the final frame. The normal [stop path](https://github.com/iWeslie/Echo/blob/e1c9f12a1e64b328d908f27d382167520dd89885/Echo/App/AppState.swift#L918-L947), loopback WebSocket and streaming recognizer handled the rest.
- **Editor.** We connected Echo’s [live writer](https://github.com/iWeslie/Echo/blob/e1c9f12a1e64b328d908f27d382167520dd89885/Echo/Features/Dictation/LiveDictation.swift#L799-L840) to an empty `NSTextView` for each trial, substituting direct reads, `insertText` and `deleteBackward` for external focus checks and simulated typing. We timestamped each distinct string in `didChangeText()` with the same monotonic clock as release. All 80 fields matched the engine’s final text and remained unchanged for 240 ms after completion. This verification period is outside the measurement.
- **Statistics.** Subtract release time from the last change and keep the signed result. For waiting time use `max(0, signed_last_edit_ms)`. The median averages the two middle observations. P95 uses nearest rank, observation 38 of 40. We retained recognition errors. Ignoring punctuation, spacing and case, the same English sentence (en02) differed from the script in both runs. This small synthetic sample cannot predict accuracy for other speakers.

The chart uses a square-root axis to separate short waits. Read the dots for medians and the ticks for P95.

Run `python3 Docs/Benchmarks/plot.py` from the repository root to check the paired TextEdit records and redraw both charts. The command uses the recorded CSV and published numbers without running the apps.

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

**「文本编辑」跨应用实测。** M4 Mac 上，模拟松开地球键后不按回车，36/40 句完整写入。其中 12 句在松手前已经写完，完整样本等待文字稳定的中位数为 **82 毫秒**，P95 为 **338 毫秒**。截断的句子没有完整上屏时间，明细表里保留空值。

**松手马上按回车。** 同一批合成语音再测一次，普通话 20/20 句、英文 15/20 句与最终识别结果完全一致。40 次都有一次末尾换行，5 句英文只写出了一部分。不按回车时也有 4 句截断，不能只凭这轮结果把截断归因于回车。程序在松键后 0.15 毫秒内模拟按下回车，Echo 将回车交给「文本编辑」的中位耗时为 **274 毫秒**，P95 为 **475 毫秒**。[回车暂存机制](../Dictation.zh-CN.md)

**英文为什么会截断？** 另做诊断时，「文本编辑」在两次回读之间把 `move the` 改成了 `Move the`。Echo 发现文稿和预期文字不一致，停止了后续写入。另两句也复现了首字母变大写的问题，按不按回车都会发生。仅在回车组截断的 `en08` 在复测时两次都写完了，原始失败仍计入统计。

**怎么测。** 20 句普通话、20 句英文，每句各测两次，交替安排先后顺序。测试宿主用本机模型实时识别，向独立运行的「文本编辑」后台窗口发送文字、退格和暂存的回车。两轮的识别结果逐句相同，其中一句英文的首词识别有误，已保留在统计中。通过辅助功能核对测试文稿，按每秒最多 60 帧记录文字区域，取最后一次改字后保持稳定的首帧。容许最多 8 个像素的字形渲染差异。计时包括测试转发开销，未测实体按键、麦克风、全局事件监听和显示面板响应。正式安装版的前台操作仍需另测。

**为什么旧图出现过零毫秒？** 旧实验在同一进程测输入框改字。说完停 120 毫秒再松键，40 句中有 29 句提前完成，最后一次改字的中位时间在松键前约 58 毫秒。剩下的 11 句，松键后等待的中位数约 68 毫秒。旧图把提前完成的样本按剩余等待为零计算。

**微信和豆包。** [Founder Park 团队](https://hub.baai.ac.cn/view/50742)在手机上测了从语音结束到文字稳定的单个样例，微信输入法约 1.08 秒，豆包输入法约 2.05 秒。未找到两者在 Mac 上从松键到文字稳定的同口径数据。

**Mac 参考数据。** [Voxt 团队](https://www.sglang.io/blog/voxt-dictation)使用 150 段中英文语音，[Talkify 团队](https://github.com/tornikegomareli/talkify-latency-bench/blob/main/RESULTS.md)用同一句英文测了 20 次。设备、音频和操作方式不同，请在各自组内比较。

[中文对比图](live.zh-CN.svg) · [跨应用明细](textedit.csv) · [同进程明细](editor.csv) · [测试用句](prompts.csv) · [中文模型测试](Mandarin.md)
