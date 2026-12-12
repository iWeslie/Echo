# Tools

这里保留日常验收、基准测试、复核和通用训练工具。引擎和原生测试会按文件名加载其中一部分。普通用户无需运行这些脚本。

历史加速原型、旧合成实验和个人音色流程见 [Breeze 研究归档与 AI 交接](../Docs/Archive/Breeze/README.md)。按旧脚本名查 [研究清单](../Docs/Archive/Breeze/research.sha256) 或 [个案清单](../Docs/Archive/Breeze/legacy-voices.sha256)。不要把整包解压回此目录。

## 运行约定

- 从仓库根执行 `Engine/.venv/bin/python Tools/<脚本>.py …`。测试保持静音，只在 `Build/TestData/` 使用隔离模型与样本。输出放在 `Artifacts/qa/`，同一时间只跑一个 GPU 任务。
- 先读脚本和参数，确认数据根、音色和输出路径。部分历史默认值指向开发者的样本。评测用 `--centroid` 明确指定隔离样本，导入用 `--source` 指定获准素材。没有对应参数时检查常量，缺失夹具就停下。
- Breeze 的草稿、量化、Core ML、ANE 探索没有证明在保持原结果的同时获得持续提速。禁止自动启用到用户音色。历史证据见 [Breeze 性能复核](../Docs/Engineering/Speech/breeze-performance-2026-10-26.md)。

## 当前仍在使用的验收入口

| 脚本 | 用途 |
|---|---|
| `breeze_acceptance.py`、`breeze_lane_identity.py` | 静音检查流式分包、取消恢复、连续多句的声学码一致性 |
| `breeze_pair_supply.py` | Breeze 两句协同与原逐句声学码/波形对照，默认静音 |
| `breeze_socket_performance.py` | 真实 socket + 原生播放，分别记录准备、首包、首声与缺口 |
| `voice_review_generate.py` | 为 App“听感复核”页预生成整段复核音频（默认写入 `Build/TestData/voice-reviews`，静音）；预设与 App 共用 `Echo/Resources/VoiceReviewScripts.json` |
| `voice_metrics.py` | 离线评分（无引擎、不占合成）：CAM++ 声纹相似度（对参考与目标中心）、Qwen3-ASR 错字率、Silero 判定的停顿底噪与句尾静音 |
| `qwen_stream_bench.py` | 千问三档流式基准：真实 socket，首包、模拟播放器供音缺口（0/300/600 ms 起播缓冲）、实时系数、内存；多模型按预设交错运行抵消发热漂移；`model@voice` 可同时测带微调与零样本 |
| `breeze_adapter_eval.py` | Breeze 适配器前后对比：4 组固定预设 × 多种子，静音生成后用 `voice_metrics.py` 评分；`--variant bf16 --no-adapter` 只在一次性源码引擎里探测候选权重 |
| `breeze_filler_generate.py` | 按 `Echo/Resources/BreezeFillers.json`（情绪 × 语气词清单，与高级试听面板共用）批量生成 1–3 秒短句，写成“听感复核”网格运行（`source: grid`） |
| `import_confirmed_material.py` | 把用户已确认的外部原声写成音色的 `confirmed-material.json` 并归档，逐条校验 SHA256、用两遍 ASR 核对字幕 |
| `install_breeze_adapter.py` | 把 Build/TestData 上训练好的 Breeze 适配器一步装进另一个数据根（复制补充原声记录 + 引擎自己的 `install` 校验） |
| `remove_voice.py` | 删除音色（文件夹与数据库行移到废纸篓），先确认继承的人工排除已复制、删后复验继承者的适配器 |
| `speech_handoff_probe.py` | 合成 → ASR 交接，真实标注回放 |
| `dictation_pressure_probe.py` | 有上限的额外内存压力下的听写流式探针，结束后释放 |
| `asr_bench.py`、`asr_regression.py`、`asr_continuous_acceptance.py`、`asr_prompt_acceptance.py` | 识别准确率、长句连续出字与提示词验收 |
| `tts_stream_acceptance.py`、`tts_readout_acceptance.py`、`tts_residency_acceptance.py` | 流式合成、朗读稳定性与模型驻留 |
| `tts_pair_runtime_probe.py`、`tts_pair_socket_probe.py`、`tts_native_pair_probe.swift` | 千问双句运行时、套接字和原生端分层复核，见[适用条件](../Docs/Archive/Breeze/23-qwen-probes.md) |
| `native_mac_client.py` | 原生集成测试客户端，凭据只经 stdin 传入 |
| `offline_acceptance.py`、`offline_speech_acceptance.py`、`robot_acceptance.py` | 离线全链路、SDK PCM/Opus 回环 |
| `studio_*_acceptance.py`、`video_*` | 工作室导入、时间线、匹配与字幕 OCR 验收/基准 |
| `latency_bench.py`、`model_bench.py`、`memory_regression.py`、`timeline_bench.py` | 延迟、三档模型、内存与长素材压力 |
| `crash_audit.py`、`context_audit.py` | 本机崩溃报告汇总、拼写上下文审计 |

## Breeze 超长音（2026-11）

| 工具 | 用途 |
|---|---|
| `breeze_long_eval.py` | 静音复现：4 组预设 + “原来是这样”句组，按种子走真实 `/v1/tts/stream`；`--single` 每句单独一条流（单句路径），`--emotion` 加情绪，`--dump-codes` 记录码本帧；环境变量原样传给引擎，用来对比修复 |
| `breeze_long_detect.py` | 检测器：句尾静音 > 1 s、单音节能量平稳 > 0.9 s、语音时长远超字数估计；在 167 段真人原声上 0 误报 |
| `breeze_long_compare.py` | 多次运行并排汇总（发生率、实时系数，有 metrics.json 时含声纹与错字率） |
| `breeze_sentence_playback_sim.py` | 高级试听播放方式对比（静音）：按 App 的 `final=true` 走真实 `/v1/tts/stream`，记录每个 PCM 包和事件的到达时间，在同一条时间线上回放“边生成边播”（统计句内卡顿）和“每句生成完整再播”（只统计句间等待） |

## 语气词网格与剔除原因（2026-11-03）

| 工具 | 用途 |
|---|---|
| `breeze_filler_generate.py` | 按 `BreezeFillers.json` 生成网格复核（现每组 12–14 句；`--seeds 42 7 1` 每组 36–42 条），完成后自动跑 `voice_metrics.py` |
| `breeze_grid_autoscore.py` | 机评：声纹相似度、整段/半段换人、听写错字、动作被念成字、开头/结尾咔哒声与尾部嗡声、尾部过长、削波；标记名与 App 的剔除原因 id 相同；结果放在 `Artifacts/qa/breeze-fillers-2026-11/<run>-autoscore.{json,md}`，不在 App 里显示 |
| `voice_review_reasons.py` | 汇总用户在网格里写的剔除原因（`marks.json` 的 `reasons`/`severity`/`note`）：按原因、情绪组、种子、语气词统计，和机评对照，输出 `<run>-reasons.{json,md}` |

## 音色训练

先读[创建音色](../Docs/Voices.zh-CN.md)和[训练与复核交接](../Docs/Archive/Breeze/30-voice-workflows.md)。`tts_voice_dataset.py` 只提取已审核素材，`tts_voice_dataset_train.py` 用于千问训练。Breeze 走[引擎训练模块](../Engine/echo/breeze_training.py)。保留人工确认与排除记录，内部预测轨迹不能进入音色训练集。

## 参考录音（2026-11-03）

| 工具 | 用途 |
|---|---|
| `reference_install.py` | 把选定的候选作为新的参考录音加进音色，带名称和来源记录，原来那条保留并标为旧版。`--make-default` 会把它设为第 1 条，这会让绑定在第 1 条上的两套微调停用，需要重新训练 |
| `reference_rebind.py` | 用户有意更换参考录音后，把 `source-review.json` 和 `confirmed-material.json` 改绑到新参考录音。只改 `reference_sha256`，旧值记入 `reference_history`；同时补上合成参考录音每段的 `material_id`，并核对它的来源 |
| `install_qwen_adapter.py` | 安装 `tts_voice_dataset_train.py` 训练出的千问微调：旧的微调目录保留，安装后用引擎自己的校验检查，不通过就自动回滚 |


## 语音识别模型对比

历史中文样本对比保留[测量方法与固定版本脚本链接](../Docs/Benchmarks/Mandarin.md)。新的评测请用 `asr_bench.py` 和明确指定的有标注音频。

| 工具 | 用途 |
|---|---|
| `asr_english_check.py` | 静音用真人英文朗读（73 段 LibriSpeech，首次用 `fetch` 取到指定目录，约 9 MB）跑一款已下载的英文识别模型，走引擎自己的 `models.transcribe` 和听写解码器：逐句、长录音、分段听写的词错率（原样和归一化后各一个）、速度、内存，以及输出里大写字母、标点和撇号的个数。用法见文件开头 |
