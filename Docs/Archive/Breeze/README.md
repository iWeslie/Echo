# Breeze 研究归档 · AI 交接入口

**2026-12-12** · [源码基线 `1d706ce`](https://github.com/iWeslie/Echo/tree/1d706ce7127439c4842c89792d007180d8b6d467) · [按原文件名查 86 个脚本](INDEX.md) · [当前验收入口](../../../Tools/README.md)

遇到合成问题时，先查当前 [Breeze 引擎](../../../Engine/echo/breeze_stream.py) 和 [测试](../../../Engine/tests/)。归档覆盖已停止的实验、已被正式实现取代的原型、依赖特定素材的个案。**源码能完整恢复，不代表实验环境、模型或测量结果能随之恢复。** 下面的计时均来自各篇链接的历史记录。

## 给接手 AI 的阅读顺序

1. 先读 [AGENTS.md](../../../AGENTS.md) 和[这次交接](../../Handoff/PROGRESS-2026-12-12.md)。旧记录中的 VoiceDock 指 Echo，路径及环境变量用[改名对照](../../Handoff/PROGRESS-2026-12-11.md)。
2. 按下表找到一篇对应的交接稿，先看结论、正式代码和失败过的条件。若旧笔记引用的 `Tools/` 文件不存在，从[脚本索引](INDEX.md)查去向、直接依赖和关联文章。
3. 需要重现实验时先检查文件与输入是否齐全，只在全新的隔离目录还原。旧脚本有顶层代码，导入或传 `--help` 都可能触发计算、写入或安装。静态阅读优先。
4. 新实验另写带日期的记录，列明基线、变量、实际运行过的验证、未通过和未覆盖的部分。保存原始归档，避免把整包恢复到主线。

| 要查什么 | 先读 | 已知边界 |
|---|---|---|
| 草稿模型如何训练、什么数据能用 | [10 · 蒸馏与校准](10-proposal-data.md) | 教师轨迹只供预测器实验，严禁作为音色素材 |
| 为什么投机解码没有上线 | [11 · 前缀核验和拒绝采样](11-speculative-verification.md) | 部分候选生成了更长的语音，实时系数下降却花了更多时间 |
| 权重带宽、算子融合、GPU 调优 | [12 · Metal 矩阵内核](12-metal-kernels.md) | 保留正式的投影合并和多向量计算，替换内核缺少持续收益 |
| 能否迁移到神经网络引擎 | [13 · Core ML 和 ANE](13-coreml-ane.md) | 算子或特征实验未证明整句提速 |
| 多句抢占、首句等待与句间卡顿 | [20 · 连续补句与逐句播放](20-breeze-lanes.md) | 已采用连续补句和按句释放，固定批处理只留作对照 |
| CPU 波形、GPU 声学、进程优先级 | [21 · 波形与调度](21-wave-and-scheduling.md) | 正式 CPU 解码和队列仍在，历史调度探针单独保存 |
| 句尾拖音、停顿、短字被裁 | [22 · 时长和音质](22-duration-and-quality.md) | 保留现有保护及复核工具，复测要包含耳语和短语气词 |
| 与千问共享的流式合成问题 | [23 · 千问与通用合成](23-qwen-probes.md) | 保留真实运行时、套接字和原生端的分层验收 |
| 参考录音、音色训练、个案迁移 | [30 · 音色流程](30-voice-workflows.md) | 旧安装脚本可能覆盖正式应用。当前训练保留完整审核链 |

## 包含哪些文件

- [research-1d706ce.zip](research-1d706ce.zip) 保存该提交的 60 个 Breeze 研究文件和 13 个通用合成探针，合计 72 份 Python、1 份 Swift，未压缩 540,381 字节。ZIP 只含原 `Tools/` 相对路径下的源码。校验见[整包摘要](SHA256SUMS)与[逐文件摘要](research.sha256)。
- `legacy-voices-1d706ce.zip` 在归档机器的 `Artifacts/qa/Breeze-archive-2026-12-12/` 单独保存。13 份脚本共 80,856 字节，涉及特定音色、样本路径与旧安装流程。当前仓库只提供[清单与摘要](legacy-voices.sha256)，仍可从原 Git 提交取回源码。此举没有清除公开的历史版本。
- 包里没有录音、审核记录、用户数据库、模型、训练权重、缓存、签名材料和安装包。文章以当时可查的源码和报告为依据。检查 `Artifacts/qa/breeze-performance-2026-10-26/experiments/` 时尤其注意，`breeze_kernels.py`、`breeze_fma.py`、`breeze_cfg_kernel.py`、`breeze_speculative.py`、`breeze_codec_overlap.py`、`breeze_pipeline.py` 和 `breeze_sentence_pair.py` 未纳入基线。缺件时记录缺口，不要运行替代实现并沿用旧成绩。

## 只读恢复与校验

在仓库根执行。下列操作只核对源码，不运行任何归档脚本。每次恢复都创建新目录，任一校验失败即可停止。

```bash
(
  set -eu
  archive="$PWD/Docs/Archive/Breeze"
  mkdir -p Artifacts/qa
  review="$(mktemp -d "$PWD/Artifacts/qa/breeze-review.XXXXXX")"
  printf 'Review directory %s\n' "$review"
  (cd "$archive" && shasum -a 256 -c SHA256SUMS)
  unzip -q "$archive/research-1d706ce.zip" -d "$review"
  (cd "$review" && shasum -a 256 -c "$archive/research.sha256")
)
```

若需查看个案脚本，先确认本地 Git 有下列基线对象。下面的命令只读取清单里列出的源文件，恢复后不自动导入。

```bash
(
  set -eu
  base=1d706ce7127439c4842c89792d007180d8b6d467
  archive="$PWD/Docs/Archive/Breeze"
  git cat-file -e "$base^{commit}"
  mkdir -p Artifacts/qa
  review="$(mktemp -d "$PWD/Artifacts/qa/voice-review.XXXXXX")"
  printf 'Review directory %s\n' "$review"
  awk '{print $2}' "$archive/legacy-voices.sha256" |
    xargs git archive --format=zip -9 -o "$review/legacy-voices-1d706ce.zip" "$base" --
  unzip -q "$review/legacy-voices-1d706ce.zip" -d "$review"
  (cd "$review" && shasum -a 256 -c "$archive/legacy-voices.sha256")
)
```

若要追踪跨目录调用，使用同一基线的 `Engine/`、`Tools/` 和 `Contracts/`，按原目录关系在独立副本中阅读。可以用 `git show 1d706ce:Tools/breeze_pair_supply.py` 查看单个文件。历史版本从蒸馏器导入 `slot`，当前验收脚本改在本地检查听写占用和内存余量。

## 重新实验前

- 保持正式版与正式数据不变。将 `ECHO_DATA` 指向独立的 `Build/TestData/`，`HF_HOME` 指向其中的 `models/huggingface`。检查显式参数、固定路径、音色 ID、符号链接和所有子进程。环境变量无法覆盖每个旧脚本的默认值。
- 全程静音，同一时间只跑一个 GPU 任务。固定参考音频、审核摘要、适配器、文本、种子和负载。维持 8-bit 权重、16 个码本、原语速、音色和流式输出。
- 对照基线、候选、候选、基线四轮，分别保存绝对耗时、生成时长、首包、首句、缺口、错误与取消恢复。原生测量和模拟播放单独标明。涉及身份或自然度时，记录人工复核是否完成。
