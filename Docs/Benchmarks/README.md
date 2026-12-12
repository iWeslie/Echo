# English transcription benchmark

[Back to Echo](../../README.md) · [Chinese benchmark](Mandarin.md)

**How much time does a loaded model spend transcribing a complete clip?** Echo measured three English options on the same 73 clips in the same order. These figures describe a single recorded run on December 11, 2026. They cannot predict when a word will appear in an editor.

| Model in Echo | Median per clip | 95th percentile | Normalized word errors | Word error rate |
|---|---:|---:|---:|---:|
| Parakeet TDT 0.6B v2 | 118 ms | 261 ms | 31 / 1,169 | 2.65% |
| Whisper Large v3 Turbo | 1,015 ms | 1,290 ms | 44 / 1,169 | 3.76% |
| Whisper Large v3 | 1,562 ms | 2,235 ms | 45 / 1,169 | 3.85% |

**Scope.** The [LibriSpeech sample](https://huggingface.co/datasets/hf-internal-testing/librispeech_asr_dummy) contains 481 seconds of clean read English from a single speaker across three chapters. The mean clip length was 6.59 seconds. This is a small sanity check. It says little about other accents, conversational speech, Mandarin, mixed languages or background noise. It does not measure a cloud service. The original reports did not record the host chip, memory or OS version. Compare models within this run only.

The model calls for all 73 recordings took 9.5 seconds in total for Parakeet, 75.8 seconds for Whisper Turbo and 117.5 seconds for Whisper Large. These totals exclude time between calls. The [Mac app comparison](MacApps.md) explains the separate study under the blue bars.

![Times and normalized word error rates for the three English models, followed by published app timings](english.svg)

## Measurement

- The [runner](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Tools/asr_english_check.py#L90-L131) loaded each model, warmed it with the first clip and timed one call to `models.transcribe` per complete 16 kHz mono clip using a monotonic clock. The first clip is included in the sample. The app’s default Qwen model was outside this comparison.
- Loading the model, recording, detecting the end of speech, moving data between processes and writing into an editor are outside the timer. The streaming runner’s first-text field measures how much audio has been supplied, not elapsed wall time.
- The [row data](english.csv) contains clip IDs, rounded durations, timing and edit counts. No audio or transcripts are included. Median and nearest-rank p95 use the reported millisecond values. Corpus word error rate sums word insertions, deletions and substitutions across clips, then divides by the total reference word count after applying Whisper’s English normalizer to both sides. The unnormalized word count in the source report differs.
- [LibriSpeech](https://www.openslr.org/12/) by Vassil Panayotov, Guoguo Chen, Daniel Povey and Sanjeev Khudanpur is published under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The CSV reports measurements derived from a subset.

## Check the numbers

Run this from the repository root with Python 3. It needs no models or third-party packages.

```sh
python3 Docs/Benchmarks/chart.py
```

To collect new timings, follow the [developer setup](../BUILDING.md). Use a Debug build to download the three recognition models in Settings → Models into the isolated data directory. Keep both the model cache and output in that directory. Run one model at a time. The first command downloads the public test clips.

```sh
export ECHO_DATA="$PWD/Build/TestData"
export HF_HOME="$ECHO_DATA/models/huggingface"
samples="$ECHO_DATA/bench/librispeech"
Engine/.venv/bin/python Tools/asr_english_check.py fetch "$samples"
for model in asr-parakeet-en asr-whisper-turbo asr-whisper-large
do
  Engine/.venv/bin/python Tools/asr_english_check.py run "$model" "$samples" "$ECHO_DATA/bench/$model.json"
done
```

Report the commit, chip, memory, OS, power mode and model revisions alongside any new results. Use the per-clip `rows` array for this chart. The separate `long` and `live` sections measure different workloads.
