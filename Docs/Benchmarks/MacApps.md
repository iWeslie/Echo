# Live dictation on Mac

[English README](../../README.md) · [中文首页](../../README.zh-CN.md) · [中文图表](live.zh-CN.svg)

**Did pressing Return immediately cut off the last words?** No words went missing in 40 TextEdit trials with immediate Return. Every sentence ended with one line break. TextEdit automatically capitalized the first letter of one English sentence. [How Echo queues Return](../Dictation.md)

![Echo in TextEdit on M4. Two red rows show stable text with and without immediate Return. Independent Mac studies follow.](live.svg)

## Echo in TextEdit

**87 ms median, 231 ms P95** from simulated Globe release to stable text in a separate TextEdit process. When we requested Return immediately, those figures were **83 ms** and **244 ms**. Both rows time the words on screen. We measured Return dispatch separately.

| Action | Speech | Complete | Exact match | Already visible | Median | P95 | Longest |
|---|---|---:|---:|---:|---:|---:|---:|
| Release only | All | 40 / 40 | 39 / 40 | 11 | 87 ms | 231 ms | 431 ms |
| Release only | Mandarin | 20 / 20 | 20 / 20 | 6 | 75 ms | 231 ms | 253 ms |
| Release only | English | 20 / 20 | 19 / 20 | 5 | 95 ms | 227 ms | 431 ms |
| Immediate Return | All | 40 / 40 | 39 / 40 | 13 | 83 ms | 244 ms | 483 ms |
| Immediate Return | Mandarin | 20 / 20 | 20 / 20 | 6 | 72 ms | 238 ms | 244 ms |
| Immediate Return | English | 20 / 20 | 19 / 20 | 7 | 83 ms | 251 ms | 483 ms |

**Where did the extra capital come from?** In both runs of `en06`, TextEdit turned “remind me” into “Remind me”. All other characters matched. Both timings include this sentence. Restricting the calculation to the 39 exact matches per group gives a median and P95 of 86 ms / 253 ms without Return and 83 ms / 251 ms with Return.

**When did Echo send Return?** The test requested Return within 0.07 ms of simulated release. Echo dispatched it to TextEdit a median of **232 ms** after release (P95 **352 ms**, maximum **412 ms**). [Echo’s queue](../Dictation.md) can wait for the recognizer after the text looks complete. We measured dispatch to the editor. No messages were sent.

**What was Echo waiting for?** In the Return trials, Echo requested a stop a median of 1 ms after release and received the final transcript at 226 ms. From that final result to Return dispatch, the median gap was 2 ms. The draft can look complete while the recognizer is still processing the last audio. We measured each interval separately.

**Why did an earlier test show 82 ms?** That was the median for the 36 trials that finished without Return. Four incomplete documents had no final frame. The same 36 prompts took a median of 80 ms in this run. Machine load and editor response times varied between runs. This comparison cannot isolate the cost of the capitalization fix.

**What changed?** The [run before the capitalization fix](https://github.com/iWeslie/Echo/blob/365d7a7b4f557e0e61adb0ca1bab543eb7b9ea25/Docs/Benchmarks/textedit.csv) had four truncated drafts without Return and five with Return. The [updated writer](https://github.com/iWeslie/Echo/blob/4ff5a3564a702bc79f126bda5a132fbb5f7493d1/Echo/Features/Dictation/LiveDictation.swift) accepts a single lowercase ASCII initial becoming uppercase inside the text Echo just wrote. It keeps that capital while the same word remains. User input, focus changes and other edits still stop the writer. We used the same audio files and order for both versions. System load varied, so a change in timing alone cannot establish a speedup or slowdown.

**Engine changes.** The [streaming decoder](https://github.com/iWeslie/Echo/blob/4ff5a3564a702bc79f126bda5a132fbb5f7493d1/Engine/echo/asr_acceleration.py) can check a new word and the previous punctuation in one pass. It reuses the punctuation only if the model predicts it again. The engine keeps all remaining audio when the key is released. The one-second Return timeout is unchanged.

**Recognition workload.** The test requested two-pass recognition. Echo’s existing real-time guard skipped optional refinement in all 80 trials. macOS reported elevated memory pressure during testing. The streaming model processed the entire audio in every trial.

**Transcription accuracy.** The reference for the insertion check is the recognizer’s output. The recognizer produced the same result for each pair. In both `en02` trials, it heard “我” instead of “I”. That recognition error remains in the sample. We ignored punctuation, spacing and case only when comparing speech recognition with the prompt.

[80 trials in 40 pairs](textedit.csv) · [Sentences and warmups](prompts.csv) · [Chart code](plot.py)

### How we timed the window

- **Test setup.** Apple M4, 32 GB, macOS 27.2.1, December 12, 2026. A temporary Debug host used [Echo source 4ff5a35](https://github.com/iWeslie/Echo/tree/4ff5a3564a702bc79f126bda5a132fbb5f7493d1) and the local models described below. An isolated background TextEdit instance opened a blank plain-text document. The test cleared and verified it between trials.
- **Audio and keys.** After two warmups, we replayed each of the 40 synthetic prompts twice at speech speed, in 20 ms frames, with no added pause at the end. Odd-numbered prompts ran without Return first. Even-numbered prompts ran with Return first. The largest scheduling delay for a chunk was 30 ms. The longest replay overran the audio duration by 19 ms. Timing began at simulated release, after the last audio chunk. We supplied Return down and up directly to [Echo’s key queue](https://github.com/iWeslie/Echo/blob/4ff5a3564a702bc79f126bda5a132fbb5f7493d1/Echo/Services/System/SystemServices.swift#L446-L520).
- **Cross-app writes.** Echo’s streaming writer sent Unicode events, corrections and any queued Return through a helper targeted to the TextEdit process. The writer checked the test document’s text through Accessibility. We compared the document with the final transcript about 350 and 500 ms after Echo left the recording state. The verification time is outside the latency measurement.
- **Visible text.** ScreenCaptureKit sampled only the test window at up to 60 frames per second. We used the frame display timestamp and the release timestamp on the same monotonic clock. We compared dark pixels in the text area, including punctuation, with the final frame. We counted the first frame that stayed within eight pixels of that final mask, allowing for slight differences in font rendering. Window frames have about 17 ms resolution at best.
- **Limits.** The helper adds overhead and bypasses foreground app selection and global key delivery. The recording measures the composited window. Physical switch travel, microphone capture, panel response and the installed Release build were outside this test. Results can vary with editor settings, language, machine load and speech.
- **CSV.** `signed_final_frame_ms` is the frame timestamp minus release time. A negative value means writing finished early. `wait_ms` is the remaining wait, bounded below by zero. A complete trial requires the full transcript and the expected number of line breaks. The CSV separates exact matches (`document_match`) from a single initial changing from lowercase to uppercase (`initial_capital_only`). Both fields are zero for any other difference, and such trials have no completion time. The median averages the middle pair for even counts. P95 uses nearest rank among complete trials. `return_posted_ms` records dispatch to TextEdit, measured from release.
- **Timing fields.** `stop_request_ms` and `final_received_ms` use the simulated release as zero. `engine_tail_ms` starts after the engine drains its audio queue. It includes `second_pass_ms`. A value of 1 in `refinement_skipped` indicates that the real-time guard skipped optional review.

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

**松手马上按回车。** 40 句都完整写入，每句末尾换行一次。模拟松开地球键到「文本编辑」窗口文字稳定，中位数为 **83 毫秒**，P95 为 **244 毫秒**。只松键、不按回车时，也有 40 句完整写入，中位数为 **87 毫秒**，P95 为 **231 毫秒**。

**回车什么时候生效？** 测试程序在松键后 0.07 毫秒内模拟按下回车。Echo 暂存回车，再交给「文本编辑」，从松键算起中位耗时 **232 毫秒**，P95 为 **352 毫秒**，最长 **412 毫秒**。窗口里的文字可能更早就稳定了。测试只在空白文档换行，没有发送消息。[回车暂存机制](../Dictation.zh-CN.md)

**识别引擎改了什么？** 松键后的最后一批音频合并处理，保留全部采样。新词顶替原来的句尾标点时，模型可以在一轮计算里同时检查新词和标点。只有预测一致才沿用原标点。回车暂存的超时上限仍为一秒。

**回车在等什么？** 在回车组中，松键后到请求停止识别的中位耗时为 1 毫秒，到收到最终识别结果为 226 毫秒。从接收最终结果到发出回车，中位耗时为 2 毫秒。草稿看起来已经写完时，模型可能仍在处理最后一段声音。测试期间 macOS 报告内存压力偏高，原有的实时保护机制在全部 80 次测试中都跳过了可选的二次校正。流式模型仍然处理了全部音频。

**之前的 82 毫秒怎么来的？** 旧版只松键组有 4 句没写完，无法确定最终画面，82 毫秒取自写完的 36 句。新版单看同样的 36 句，中位数为 80 毫秒。两轮的机器负载和编辑器响应耗时都不同，不能只凭差值判断修复大写问题的成本。

**漏字和大小写分开核对。** [修复前](https://github.com/iWeslie/Echo/blob/365d7a7b4f557e0e61adb0ca1bab543eb7b9ea25/Docs/Benchmarks/textedit.csv)，只松键组有 4 句英文截断，立即回车组有 5 句。修复后，两组都未观察到截断。每组 39 句与识别结果逐字相同，另 1 句 `en06` 中的 `remind me` 被编辑器改成了 `Remind me`，耗时计入统计。两组的 `en02` 都把英文的 “I” 识别成了“我”，该错误也保留在样本里。

**测试方法。** 在 M4 Mac 上，用同一批 20 句普通话、20 句英文合成语音，每句各测两次，交替安排先后顺序。本机模型实时识别，测试宿主向单独运行的「文本编辑」后台窗口发送文字、退格和暂存的回车。通过辅助功能核对测试文稿，每秒最多采集 60 帧，取文字区域与最终画面保持一致的首帧。容许最多 8 个像素的字形渲染差异。计时包括测试转发开销，未测实体按键、麦克风、全局事件监听和显示面板响应。正式安装版前台操作仍需另测。

**为什么旧图出现过零毫秒？** 旧实验在同一进程测输入框改字。说完停 120 毫秒再松键，40 句中有 29 句提前完成，最后一次改字的中位时间在松键前约 58 毫秒。剩下的 11 句，松键后等待的中位数约 68 毫秒。旧图把提前完成的样本按剩余等待为零计算。

**微信和豆包。** [Founder Park 团队](https://hub.baai.ac.cn/view/50742)在手机上测了从语音结束到文字稳定的单个样例，微信输入法约 1.08 秒，豆包输入法约 2.05 秒。未找到两者在 Mac 上从松键到文字稳定的同口径数据。

**Mac 参考数据。** [Voxt 团队](https://www.sglang.io/blog/voxt-dictation)使用 150 段中英文语音，[Talkify 团队](https://github.com/tornikegomareli/talkify-latency-bench/blob/main/RESULTS.md)用同一句英文测了 20 次。设备、音频和操作方式不同，请在各自组内比较。

[中文对比图](live.zh-CN.svg) · [跨应用明细](textedit.csv) · [同进程明细](editor.csv) · [测试用句](prompts.csv) · [中文模型测试](Mandarin.md)
