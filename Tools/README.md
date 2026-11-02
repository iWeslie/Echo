# Tools

真模型验收、基准测试与研究探针。脚本之间、以及 `Engine/tests` 会按文件名互相导入，因此保持平铺在本目录，不再分子目录。

运行约定：

- 用引擎虚拟环境运行：`Engine/.venv/bin/python Tools/<脚本>.py …`，从仓库根目录执行。
- 默认数据根是隔离的 `DevAssets/`；输出写到 `Artifacts/qa/…`。不要指向 `~/Library/Application Support/VoiceDock`。
- 合成类工具默认静音，只写 WAV/JSON；同一台机器不要同时起多个重模型进程。
- 研究探针（尤其 `breeze_*` 的草稿/量化/CoreML/ANE 实验）没有形成同时满足速度与原结果的方案，**禁止自动启用到用户音色**。先读 `Docs/Engineering/Speech/breeze-performance-2026-10-26.md` 与对应证据。

## 当前仍在使用的验收入口

| 脚本 | 用途 |
|---|---|
| `breeze_pair_supply.py` | Breeze 两句协同与原逐句声学码/波形对照，默认静音 |
| `breeze_socket_performance.py` | 真实 socket + 原生播放，分别记录准备、首包、首声与缺口 |
| `voice_review_generate.py` | 为 App“听感复核”页预生成整段复核音频（默认写入 `DevAssets/voice-reviews`，静音）；预设与 App 共用 `VoiceDock/Resources/VoiceReviewScripts.json` |
| `voice_metrics.py` | 离线评分（无引擎、不占合成）：CAM++ 声纹相似度（对参考与目标中心）、Qwen3-ASR 错字率、Silero 判定的停顿底噪与句尾静音 |
| `qwen_stream_bench.py` | 千问三档流式基准：真实 socket，首包、模拟播放器供音缺口（0/300/600 ms 起播缓冲）、实时系数、内存；多模型按预设交错运行抵消发热漂移；`model@voice` 可同时测带微调与零样本 |
| `breeze_adapter_eval.py` | Breeze 适配器前后对比：4 组固定预设 × 多种子，静音生成后用 `voice_metrics.py` 评分；`--variant bf16 --no-adapter` 只在一次性源码引擎里探测候选权重 |
| `breeze_filler_generate.py` | 按 `VoiceDock/Resources/BreezeFillers.json`（情绪 × 语气词清单，与高级试听面板共用）批量生成 1–3 秒短句，写成“听感复核”网格运行（`source: grid`） |
| `import_confirmed_material.py` | 把用户已确认的外部原声（如 weslie2-station-167）写成音色的 `confirmed-material.json` 并归档，逐条校验 SHA256、用两遍 ASR 核对字幕 |
| `install_breeze_adapter.py` | 把 DevAssets 上训练好的 Breeze 适配器一步装进另一个数据根（复制补充原声记录 + 引擎自己的 `install` 校验） |
| `remove_voice.py` | 删除音色（文件夹与数据库行移到废纸篓），先确认继承的人工排除已复制、删后复验继承者的适配器 |
| `speech_handoff_probe.py` | 合成 → ASR 交接，真实标注回放 |
| `dictation_pressure_probe.py` | 有上限的额外内存压力下的听写流式探针，结束后释放 |
| `asr_bench.py`、`asr_regression.py`、`asr_continuous_acceptance.py`、`asr_prompt_acceptance.py` | 识别准确率、长句连续出字与提示词验收 |
| `tts_stream_acceptance.py`、`tts_readout_acceptance.py`、`tts_residency_acceptance.py` | 流式合成、朗读稳定性与模型驻留 |
| `local_voice_synthesize.py` | 离线调用当前音色或已审核的宽候选（`--profile app-current` 固定走 Qwen） |
| `native_mac_client.py` | 原生集成测试客户端，凭据只经 stdin 传入 |
| `offline_acceptance.py`、`offline_speech_acceptance.py`、`robot_acceptance.py` | 离线全链路、SDK PCM/Opus 回环 |
| `studio_*_acceptance.py`、`video_*` | 工作室导入、时间线、匹配与字幕 OCR 验收/基准 |
| `latency_bench.py`、`model_bench.py`、`memory_regression.py`、`timeline_bench.py` | 延迟、三档模型、内存与长素材压力 |
| `crash_audit.py`、`context_audit.py` | 本机崩溃报告汇总、拼写上下文审计 |

## 音色数据（weslie2）

`prepare_weslie2_training.py`、`install_weslie2_adapter.py`、`weslie2_*`、`tts_voice_dataset*.py`：训练集快照、适配器安装与听感复核。保留用户审核与脏数据排除记录，不要把混角色或内部预测轨迹加回训练。

## 研究探针（不用于生产）

`breeze_*`（除上面两个验收入口）、`tts_*_probe.py`、`tts_pair_*`、`separation_batch_probe.py`、`*.swift` 探针：性能与数值实验，结论见 `Docs/Engineering/Speech/` 与 `Artifacts/qa/breeze-*`。
