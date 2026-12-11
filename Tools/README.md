# Tools

真模型验收、基准测试与研究探针。脚本之间、以及 `Engine/tests` 会按文件名互相导入，因此保持平铺在本目录，不再分子目录。

运行约定：

- 用引擎虚拟环境运行：`Engine/.venv/bin/python Tools/<脚本>.py …`，从仓库根目录执行。
- 默认数据根是隔离的 `Build/TestData/`；输出写到 `Artifacts/qa/…`。不要指向 `~/Library/Application Support/Echo`。
- 合成类工具默认静音，只写 WAV/JSON；同一台机器不要同时起多个重模型进程。
- 研究探针（尤其 `breeze_*` 的草稿/量化/CoreML/ANE 实验）没有形成同时满足速度与原结果的方案，**禁止自动启用到用户音色**。先读 `Docs/Engineering/Speech/breeze-performance-2026-10-26.md` 与对应证据。

## 当前仍在使用的验收入口

| 脚本 | 用途 |
|---|---|
| `breeze_pair_supply.py` | Breeze 两句协同与原逐句声学码/波形对照，默认静音 |
| `breeze_socket_performance.py` | 真实 socket + 原生播放，分别记录准备、首包、首声与缺口 |
| `voice_review_generate.py` | 为 App“听感复核”页预生成整段复核音频（默认写入 `Build/TestData/voice-reviews`，静音）；预设与 App 共用 `Echo/Resources/VoiceReviewScripts.json` |
| `voice_metrics.py` | 离线评分（无引擎、不占合成）：CAM++ 声纹相似度（对参考与目标中心）、Qwen3-ASR 错字率、Silero 判定的停顿底噪与句尾静音 |
| `qwen_stream_bench.py` | 千问三档流式基准：真实 socket，首包、模拟播放器供音缺口（0/300/600 ms 起播缓冲）、实时系数、内存；多模型按预设交错运行抵消发热漂移；`model@voice` 可同时测带微调与零样本 |
| `breeze_adapter_eval.py` | Breeze 适配器前后对比：4 组固定预设 × 多种子，静音生成后用 `voice_metrics.py` 评分；`--variant bf16 --no-adapter` 只在一次性源码引擎里探测候选权重 |
| `breeze_filler_generate.py` | 按 `Echo/Resources/BreezeFillers.json`（情绪 × 语气词清单，与高级试听面板共用）批量生成 1–3 秒短句，写成“听感复核”网格运行（`source: grid`） |
| `import_confirmed_material.py` | 把用户已确认的外部原声（如 weslie2-station-167）写成音色的 `confirmed-material.json` 并归档，逐条校验 SHA256、用两遍 ASR 核对字幕 |
| `install_breeze_adapter.py` | 把 Build/TestData 上训练好的 Breeze 适配器一步装进另一个数据根（复制补充原声记录 + 引擎自己的 `install` 校验） |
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

## 音色数据（weslie2）

`prepare_weslie2_training.py`、`install_weslie2_adapter.py`、`weslie2_*`、`tts_voice_dataset*.py`：训练集快照、适配器安装与听感复核。保留用户审核与脏数据排除记录，不要把混角色或内部预测轨迹加回训练。

## 研究探针（不用于生产）

`breeze_*`（除上面两个验收入口）、`tts_*_probe.py`、`tts_pair_*`、`separation_batch_probe.py`、`*.swift` 探针：性能与数值实验，结论见 `Docs/Engineering/Speech/` 与 `Artifacts/qa/breeze-*`。

## 参考录音（2026-11-03）

| 工具 | 用途 |
|---|---|
| `reference_denoise.py` | 对一个音色的参考录音做局部去噪，并输出候选文件和对比数据。候选有三种：人声分离；按区间的 Wiener 去噪；在 `--core` 段按基频保留谐波、压低谐波之间的噪声。区间外样本不变。同时输出频谱图，以及谐波间噪声、声纹相似度和听写结果的对比 |
| `reference_install.py` | 把选定的候选作为新的参考录音加进音色，带名称和来源记录，原来那条保留并标为旧版。`--make-default` 会把它设为第 1 条，这会让绑定在第 1 条上的两套微调停用，需要重新训练 |
| `reference_candidates.py` | 从用户确认过的原声里挑新的参考录音候选，形式有单段、相邻几句、同场景两句。每段按相似度、底噪、谐波与间隙之比、听写和削波打分，设硬门槛，并生成听感复核网格 |
| `reference_rebind.py` | 用户有意更换参考录音后，把 `source-review.json` 和 `confirmed-material.json` 改绑到新参考录音。只改 `reference_sha256`，旧值记入 `reference_history`；同时补上合成参考录音每段的 `material_id`，并核对它的来源 |
| `install_qwen_adapter.py` | 安装 `tts_voice_dataset_train.py` 训练出的千问微调：旧的微调目录保留，安装后用引擎自己的校验检查，不通过就自动回滚 |


## 语音识别模型对比（2026-11-26）
| 工具 | 用途 |
|---|---|
| `asr_english_check.py` | 静音用真人英文朗读（73 段 LibriSpeech，首次用 `fetch` 取到指定目录，约 9 MB）跑一款已下载的英文识别模型，走引擎自己的 `models.transcribe` 和听写解码器：逐句、长录音、分段听写的词错率（原样和归一化后各一个）、速度、内存，以及输出里大写字母、标点和撇号的个数。用法见文件开头 |
| `asr_model_bench.py` | 静音对比本地识别模型（默认 `asr-standard` 1.7B 和 `asr-light` 0.6B）：每个模型单独一个进程，走引擎的 `models.transcribe`，在 167 段真人确认原声（参考是字幕）和 4 组 Breeze 预设（44 句，含中英混说）上统计错字率、每段耗时、实时系数、加载后内存和峰值内存。结果在 `Artifacts/qa/asr-model-compare-2026-11/` |
