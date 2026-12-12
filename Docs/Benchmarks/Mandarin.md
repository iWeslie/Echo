# Chinese transcription benchmark

[English README](../../README.md) · [中文首页](../../README.zh-CN.md)

Echo transcribed the same 167 Chinese speech clips with two 8-bit Qwen3 ASR models. The November 2026 run covered 488.29 seconds of recorded speech, averaging 2.92 seconds per clip. Both models completed all 167 clips. We excluded 44 synthetic samples from a separate test.

| Model | Median per clip | 95th percentile |
|---|---:|---:|
| Qwen3 ASR 0.6B | 334.3 ms | 706.7 ms |
| Qwen3 ASR 1.7B | 608.9 ms | 1,195.4 ms |

![Chinese speech recognition times for the two Qwen3 ASR models](mandarin.svg)

Adding just the timed calls gives 65.3 seconds for the smaller model and 111.6 seconds for the larger one. The [app comparison](MacApps.md) explains the separate release-to-insertion study and [Leikeji’s live Doubao test](https://www.leikeji.com/article/77175).

The [benchmark runner](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Tools/asr_model_bench.py#L53-L80) loaded each model in a fresh process and warmed it up once with the first clip. It then timed one call to `models.transcribe` per complete 16 kHz clip, including the first. Microphone capture, model loading, silence detection and delivery to the editor are outside the timer.

The original reports did not record the chip, memory or OS version. Compare the two models only within this run. The [English test](README.md) used different audio. Neither test measures the time between releasing a key and seeing text in an editor.

The [CSV](mandarin.csv) contains only durations in milliseconds, sorted independently for each model. Each row represents a rank. The source recordings are private, so the script verifies the timing statistics and redraws both charts without rerunning recognition. Counting from one, the median is observation 84 and the nearest-rank p95 is observation 159.

## 中文测试方法

2026 年 11 月，Echo 用两个 8 位 Qwen3 ASR 模型分别转写同一批 167 段中文真人录音，总长 488.29 秒，平均每段约 2.92 秒。两个模型都完成了全部录音的转写。另测的 44 段合成语音未计入。

![两个千问模型的中文转写耗时中位数和第 95 百分位](mandarin.zh-CN.svg)

把每段录音的模型调用时间相加，0.6B 累计为 65.3 秒，1.7B 为 111.6 秒。[读图指南](MacApps.md)介绍了下方的应用上屏测试和[豆包实时出字评测](https://www.leikeji.com/article/77175)。

[测试脚本](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Tools/asr_model_bench.py#L53-L80)在两个独立进程中分别加载模型，用第一段录音预热一次，再从第一段开始逐段计时。计时范围仅限对每段完整的 16 kHz 音频调用一次 `models.transcribe`，不含录音、模型加载、静音检测或编辑器写入。

原报告没有记录芯片、内存或系统版本，数据只适合比较本次测试的两个模型。[英文测试](README.md)使用另一批录音，两组时间不能直接比较，也无法据此判断松开按键后多久能看到文字。

[CSV](mandarin.csv)只包含毫秒数。两列分别从小到大排序，同一行代表相同的名次。每列的第 84 个数是中位数，第 159 个数是按最近秩法计算的第 95 百分位。录音未公开。以下命令使用 Python 3 标准库，在仓库根目录复算统计值并重绘中英文图表。

```sh
python3 Docs/Benchmarks/mandarin.py
```
