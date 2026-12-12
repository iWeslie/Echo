# 音色实验交接 · 参考录音、训练与听感复核

[归档入口](README.md) · [用户创建音色的流程](../../Voices.zh-CN.md) · [当前工具](../../../Tools/README.md)

本文按归档前的 `1d706ce` 解释脚本行为。表内文件名均相对当时的 `Tools/`。先查归档清单确定去向。个人案例主要验证 Qwen 微调和跨音色隔离，Breeze 与 Qwen 共用部分素材审核及参考录音校验。日常创建音色只需参考录音与对应原文，听写也不依赖这些实验。

**先读源码，不要批量导入。** 多份旧脚本在模块顶层就会写文件或执行模型任务。旧安装器还可能替换已安装 App。运行 `--help` 对这类文件也有副作用。归档不提供个人素材、训练权重、数据库或原始验收报告。文件清单和源码能证明实验设计，不能证明某项测试今天仍会通过。

## 接手时从哪里查起

| 目标 | 先读的源码与判断依据 |
|---|---|
| 训练前发现素材不一致 | 在 `Engine/echo/voice_training_data.py` 中查审核是否就绪、片段是否重叠、哪些音频经人工确认。用 `confirmed_material.py` 核对补充原声，用 `assembled_reference.py` 核对拼接顺序、间隔和来源。参考录音本身及重叠片段不进入训练。 |
| 复查 Qwen 训练 | `tts_voice_dataset.py` 以工作室锚点建立训练集和验证集。已确认 WAV 要核对原文件摘要和采样，重新封装也可能改变摘要。`tts_voice_dataset_train.py` 也能读取经过 Breeze 管线校验的拼接参考数据集。它输出候选权重与 `acceptance.json`，启用另走 `install_qwen_adapter.py` 和引擎 `voice_lora.configuration`。 |
| 复查 Breeze 训练 | 在 `Engine/echo/breeze_training.py` 依次读 `prepare_dataset`、`validate_dataset`、`train`、`install`。单独训练和 App 的 `run_job` 行为有区别。后者在成功后再次核验数据集，并在当前数据根启用预览。跨根迁移用 `install_breeze_adapter.py`，它可能先复制补充素材，再校验和启用权重。 |
| 复查输出 | `voice_review_generate.py` 通过临时引擎写复核运行，`voice_metrics.py` 计算声纹、转写与停顿指标，`voice_review_reasons.py` 汇总人工剔除原因。合成文本正确、相似度高及验证损失改善，都不能代替说话人身份和自然度的人工评判。 |

训练器和安装器有不同的写入范围。安装适配器会修改目标音色。先核对模型与修订版、音色、参考音频与原文、审核摘要、补充素材摘要、权重摘要和 LoRA 配置。任何不匹配都应停下查明原因。不要修改清单强行通过。Breeze 保持原有 8-bit、16 个码本、音色、语速和流式输出。

## 个人音色实验逐项索引

历史流程先固定一份获准素材快照，再验证音色切换、复现异常句，最后比较较宽的候选适配器。每个阶段需要前序报告及配套文件。缺失时记录缺口，不要借用其他音色的数据补齐。

| 历史脚本 | 操作与复查要点 |
|---|---|
| `prepare_weslie2_training.py` | 从已接受的工作室片段制作快照，剔除与参考重叠、旧审核已排除或待核验片段。会写入新的审核记录。脚本里的历史授权仅适用于当时的个案，不能沿用到新样本。 |
| `weslie2_stream_acceptance.py` | 在复制出的数据里按旧音色、新音色、旧音色的顺序合成，再复跑新音色。核对权重恢复、声学码、波形误差和多包输出，定位跨音色污染。 |
| `weslie2_listening_quality.py` | 读取上一轮实际输出，核对转写与诊断指标。检查目录是否对应相同一轮，脚本默认目录并不完全一致。 |
| `install_weslie2_adapter.py` | 一次性安装器。会写入音色和数据库，并尝试替换已安装 App。**只读历史逻辑，禁止执行或导入。** |
| `weslie2_long_audition.py` | 从隔离副本生成编号长句集，记录每句音频、流式分块与适配器摘要，并核验源文件未改变。 |
| `weslie2_identity_repro.py` | 从长句集选择待复现句，倒序并用全新运行时合成，比对声学码和时长，区分内容问题与上一句状态残留。 |
| `weslie2_data_audit.py` | 计算片段与参考录音之间及片段两两之间的声纹相似度，用于安排复核顺序。不能自动批准或删除片段。 |
| `weslie2_wide_listening.py` | 使用独立加载器对照宽版候选和基线，核验权重与参考绑定。宽版只供实验，不能改写元数据让正式加载器接受。 |
| `weslie2_wide_quality.py` | 按句子编号配对基线和候选，检查转写及声纹差异。只有本轮报告完整且句子逐一匹配时才可比较。 |
| `asr_model_bench.py` | 在独立进程中对比两套识别模型的离线整段转写。脚本绑定个人标注及特定复核目录。公开结果与方法见[中文识别记录](../../Benchmarks/Mandarin.md)，不能据此推算松键上屏延迟。 |
| `local_voice_synthesize.py` | 旧版默认使用实验宽版，`app-current` 才走当前 Qwen 音色。两条路径都使用训练调度检查，宽版额外引用 `tts_voice_identity_probe.py`。写 WAV 的耗时不能用作 App 首声延迟。 |
| `tts_voice_identity_probe.py`、`tts_voice_adapter_probe.py` | 前者在独立进程里比较短句音色变化和候选条件，并提供宽版加载器。后者用单条已审核片段验证 LoRA 训练可行性。单条样本不足以证明泛化效果。 |

## 参考录音的旧路线与迁移风险

局部去噪路线曾尝试移除风声，但听感仍有残留或异常。后续改用经确认的同场景原声拼接，并重新训练绑定新参考的适配器。这个决定仅适用于当时的参考录音。若问题出现在合成停顿中，先比较同一文本、同一种子、不同参考下的停顿，避免误把模型生成的底噪当成参考底噪。

| 脚本 | 行为与风险 |
|---|---|
| `reference_denoise.py` | 对照人声分离、局部自适应去噪及谐波间噪声估计。考察处理区间内的伪影和区间外的保真度。旧版数据参数默认指向正式数据。 |
| `reference_candidates.py` | 比较单段、连续多句和同场景两句，按底噪、声纹、转写误差、削波等排序，默认还会写试听网格。旧版使用固定的声纹质心来源，单独改变片段目录不足以隔离。 |
| `reference_install.py` | 添加带标签和来源的参考录音。设为默认会移动到首位，并停用原先绑定的两套微调。移出列表后音频文件仍可能留在磁盘。 |
| `reference_rebind.py` | 显式更换参考后，保存旧摘要与变更原因，补齐素材来源并重新校验。部分写入发生在末尾校验前，旧备份也可能已存在，不能假设失败会完整回滚。 |

## 最小复查流程

1. 按[归档入口](README.md)校验源文件。先阅读代码及所有被导入模块，尤其是顶层副作用、硬编码目录、软链接、子进程和隐式音色选择。对旧脚本优先提取可测试的纯逻辑。
2. 在仓库根执行下列静音检查。使用已准备好的开发环境和独立测试目录，不要把该目录链接到正式数据。

   ```bash
   export ECHO_DATA="$PWD/Build/TestData"
   export HF_HOME="$ECHO_DATA/models/huggingface"
   export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
   (
     cd Engine &&
     .venv/bin/python -m pytest -q -p no:cacheprovider \
       tests/test_reviewed_audio.py tests/test_training_priority.py \
       tests/test_voice_training_data.py tests/test_confirmed_material.py \
       tests/test_assembled_reference.py tests/test_voice_lora.py
   )
   ```

3. 需要实测时，只用已获许可的独立样本。显式核对数据根、音色 ID、素材目录、质心与输出目录，命令行参数及脚本常量可能覆盖环境变量。一次只跑一个 GPU 任务，遇到听写占用或内存压力时让出资源。保持静音，只在本地隔离区保存输出。
4. 新报告按实验写明基线版本、配置、输入是否相同、失败项、跳过项和人工复核状态。不要公开录音、逐句文字、声纹向量、个人审核记录、训练权重、数据库或本地绝对路径。单元测试、模型实测、人工听感和部署是四项独立结论。
