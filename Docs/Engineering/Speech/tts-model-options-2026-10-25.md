# Breeze TTS 2 与 VoiceDock 当前千问的方案对比

核对日期：2026-10-25。对象：本机 M4、10 核 GPU、32GiB 统一内存的 MacBook Air。本文是资料调查和现有日志核对，未下载新模型权重、切换模型或运行 Breeze 推理。

**结论：Breeze 能本地克隆声音、流式生成，并在克隆时接受情绪和语气指令；不能据此保证本机低于 200ms、不会换人，或只占 4–5GB。** 优先评估标准 MLX 8bit/4bit；Gust 是质量与流式优化的另一条路径，现有公开实测约 8.9GB，适合较宽松的内存预算。保留千问作同机基线。

**比较口径**

- 本文 GB 为十进制，1GB = 1,000,000,000 字节；GiB 为二进制。原作者使用 GiB 的数据保留原单位。
- “权重大小”累计实际必需的权重文件，包含音频编解码器；不含 Python 环境、缓存、示例音频、几十 MB 的文字分词器和运行工作区。单文件 GGUF 的大小包括其自身打包内容。
- 运行占用需要区分：Mac 的进程 physical footprint、MLX 分配器 active/cache、NVIDIA 显存、CPU 内存。它们不能混用，也不能简单相加来制造“总内存”。
- TTFA 指首块音频就绪；不等于首个可闻声音，更不等于首次加载模型的冷启动。RTF 在本文指生成时间 ÷ 音频时长，低于 1 才能持续快于播放。
- 覆盖可查的主要权重与部署路线，合并同一路线的包装和镜像；不声称穷尽所有 fork。BreezeBlue 公开模型目录本次只返回 Breeze-TTS-2，未找到官方另训的 0.6B/1B Lite。4bit、8bit、Gust 是部署/量化变体。

依据：[官方模型目录](https://huggingface.co/BreezeBlue)、[Breeze 官方能力说明](https://github.com/breezeblue-ai/breeze-tts)、本轮保存的 `outputs/qa/tts-model-research-2026-10-25/`。

**我们现在实际用什么**

| 项目 | 已核对结果 |
| --- | --- |
| 自定义音色 TTS | `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit`，设置 ID `tts-quality` |
| 固定模型版本 | `e7dd0585652209fa0d7783659aad4e8a324de11c` |
| 权重，包括声音编解码器 | 3.100GB |
| 推理方式 | MLX；项目自己的 Qwen 加载器及逐块 PCM 流式输出 |
| 当前语音识别 | Qwen3-ASR-1.7B-8bit；与 TTS 是两个模型 |
| 本地可选校对 | Qwen3-4B-Instruct-2507-4bit；不是 TTS 的一部分 |
| 本机依赖 | MLX 0.32.4、mlx-audio 0.5.7 |

来源：当前用户设置、安装包模型映射、`engine/voicedock/models.py:330`、`docs/HANDOFF.md`，以及[当前模型文件页](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit/tree/main)。

**本项目的实际内存证据**

| 证据范围 | 物理占用 | 可以说明什么 |
| --- | --- | --- |
| 最近 24 小时、8520 个样本，仅 ASR/VAD 常驻 | 空闲约 2.79–3.20GB；听写约 2.90–3.57GB | 最近常见的约 3GB 主要是听写模块，不是 TTS |
| 同一批日志中，ASR/VAD 加本地 LLM 校对 | 约 5.62–6.12GB | 约 6GB 不代表一个语音合成模型占用 |
| 10 月 21 日保存的同一千问 TTS 基座测试，ASR + TTS + VAD 同时加载 | 缓存收紧后两次样本约 7.58/7.49GB；此前最高样本约 8.48GB | 是 App 与引擎合计，含 ASR，不是千问 TTS 单独占用 |

最近 24 小时样本没有加载 TTS，因此本轮没有新的“当前安装版 TTS 单独占用”测量。历史 7.49GB 和社区 Breeze 独立服务 8.9GB 的范围不同，不能直接据此计算谁省多少。

本项目记录的是 `phys_footprint`。本轮末次样本中引擎 RSS 约 78MiB、物理占用约 2646MiB，说明只看 RSS 会严重漏算 Metal 等内存。原始 `_mb` 字段实际按 MiB 计算，表中已换算为 GB。

本地证据：`voicedock-live-memory-groups.json`、`qwen-historical-baseline.json`，均在本轮 QA 目录。历史原件为 `outputs/qa/tts-live-server-final-overlap-fused-gemv-full-v26d/memory.json`。

**Breeze：适合 Mac 的主要选择**

| 方案 | 必需权重/包大小 | 已知运行内存 | 实际流式音频 | 对本项目的判断 |
| --- | ---: | --- | --- | --- |
| 标准 MLX BF16 | 7.591GB | 无本机同口径实测 | 支持 | 可作为声音质量对照，内存预算较大 |
| 标准 MLX 8bit | 4.568GB | 社区不同配置约 7.0GB 或 13GB，见下一表 | 支持 | 先建立质量与速度基线的候选 |
| 标准 MLX 4bit | 3.008GB | 没有核实到本机可用的稳定/峰值数字 | 支持 | 最直接的省内存候选；不能把 3GB 权重说成 3GB 运行占用 |
| Gust / Shoof mixed | 7.276GB | M4 Pro 社区测试约 8.9GB | 支持 | 保留主干 BF16，仅深度解码器 int8，并优化逐帧执行与缓存；不是全模型 4bit |
| 独立 rishikksh20 MLX INT8 | 3.717GB | 未提供可比的 Mac footprint 结果 | 本轮未核实可直接消费的增量 PCM 接口 | 使用不同布局；codec 保持 FP32。不等同标准 MLX 8bit |
| 独立 MLX 自转换 BF16/INT8/INT4 | 取决于转换配置 | 未核实 | 需另验接口 | 属于替代实现，不能用标准 MLX 或 Gust 的跑分代替 |
| audio.cpp / Metal BF16 | 7.343GB | 无可比的本机实测 | 支持增量 PCM | 可单独集成 C++ 后端 |
| audio.cpp / Metal Q8_0 | 5.080GB | 未核实 | 支持增量 PCM | 该实现默认推荐包；不是 Hoppou 的 Q8 |
| audio.cpp / Metal Q4_K | 4.460GB | 未核实 | 支持增量 PCM | 另一条较保守的压缩路线，质量需听测 |
| audio.cpp / Metal Q4_0 | 3.795GB | 未核实 | 支持增量 PCM | 权重较小，但不能据此保证全程 4–5GB |
| mlx-audio-swift 原生 Swift | 与标准 MLX 三种权重相同 | 未核实 | 当前最终才给整段波形 | API 名为 `generateStream`，当前主要流出 token/计时事件；不满足我们边生成边播放的要求 |
| xzf-thu Mac Streaming 优化分支 | 复用 MLX 4bit 等权重 | 未核实 | 有增量路径 | 旧依赖上的 KV/逐帧编译优化；尚无足够的同机性能证据，不直接套进现有 0.5.7 环境 |

权重依据：[标准 MLX BF16](https://huggingface.co/mlx-community/Breeze-TTS-2-mlx/tree/main)、[8bit](https://huggingface.co/mlx-community/Breeze-TTS-2-mlx-8bit/tree/main)、[4bit](https://huggingface.co/mlx-community/Breeze-TTS-2-mlx-4bit/tree/main)、[Gust](https://huggingface.co/Shoof/Gust-MLX/tree/main)、[独立 MLX](https://huggingface.co/rishikksh20/Breeze-TTS-2-mlx/tree/main)、[audio.cpp 四种包](https://huggingface.co/audio-cpp/audio.cpp-gguf/tree/main/Breeze-TTS-2-GGUF)。本轮通过公开文件元数据逐项相加，没有下载权重。

实现依据：[MLX-Audio Breeze 文档](https://blaizzy.github.io/mlx-audio/models/tts/breeze-tts/)、[独立 MLX 源码说明](https://github.com/rishikksh20/breeze-tts-mlx)、[Swift 模型说明](https://github.com/Blaizzy/mlx-audio-swift/blob/main/Sources/MLXAudioTTS/Models/BreezeTTS/README.md)、[Mac Streaming 分支](https://github.com/xzf-thu/BreezeTTS2_Mac_Streaming)。

audio.cpp 有 Metal 发布包，但该后端默认没有启用与官方相同的 BF16 激活舍入。作者记录在 M4 上开启它会增加 AR 计算时间；关闭时部分提示可能误读或重复。评估时需要同时检查精度路径，不能把速度提升自动算成无损。其近期长文一致性修复主要针对“无参考音频时，首块作为后续参考”，没有证明已经解决我们自定义参考音色的漂移。依据：[Metal 精度说明](https://github.com/0xShug0/audio.cpp/blob/main/docs/models/breeze_tts.md#metal-and-the-reference-bf16-path)、[流式与一致性改动](https://github.com/0xShug0/audio.cpp/pull/858)。

**公开 Mac 跑分：8.9GB 到底是什么**

以下是社区实现作者的测试，不是这台 Air 的测试。三项 M4 Pro 数据来自同一组 24 条英文材料，约三分之二带语气指令；参考音频 24 秒，模型已预热。首音列为作者的“无断续起播等待”中位数，普通/带指令分别列出。

| 测试机器 / 实现 | 首音或起播等待 | RTF | 服务内存 |
| --- | --- | ---: | ---: |
| M4 Pro，20 核 GPU，48GB，MLX 8bit | 212 / 297ms | 0.58 | 13GB |
| 同一 M4 Pro，MLX BF16，小块输出 | 380 / 456ms | 0.86 | 15GB |
| 同一 M4 Pro，Gust mixed | 139 / 206ms | 0.62 | 8.9GB |
| M5、16GB，MLX 8bit，另一组测试 | 首音 320–410ms | 0.84–0.88 | 7.0GB |
| 同一 M5，MLX BF16 | 首音 490–550ms | 1.47–1.50 | 9.7GB |

来源：[实现者的 Mac 对照](https://github.com/Shoofio/breeze-tts2-fast-streaming-api#real-time-on-apple-silicon---precision-mixed)、[M5 详细测法](https://github.com/Shoofio/breeze-tts2-fast-streaming-api/blob/main/specs/005-mlx-mac-inference/research/live-perf.md)。M5 数据为各测试用例的中位数范围，不是百分位上限；内存为请求后采样的服务 physical footprint。

M4 Pro 的 8bit/BF16 缓存没有限制，mixed 限制为 1GB，因此 13GB→8.9GB 不能全部归功于量化。Gust 也不是一个参数少一半的新模型。我们的普通 M4 只有 10 核 GPU，不能套用 20 核 GPU 的速度。139ms 是预热后的特定材料中位数，不能解释成每一句、中文长文、冷启动、扬声器开口都低于 200ms。

**其余压缩和部署方案**

| 路线 | 权重或包大小 | 作者的内存证据 | 为什么目前不优先选 |
| --- | --- | --- | --- |
| 官方 PyTorch BF16 / CUDA | 7.649GB | eager 约 7.7GiB 显存；fast-all 约 14.4GiB | 官方针对 Linux/NVIDIA；H100 的低延迟不是 Air 结果 |
| Hoppou C++ F16 / Q8_0 / Q6_K / Q4_K | 6.280 / 3.569 / 3.070 / 2.539GB | 文档估计约 7/4/3.5/3GB 显存，单位沿用原文 | Vulkan/Windows/Linux 是已展示路径，没有核实到可直接采用的 Apple Metal 后端；不能把估计显存当 Mac 总内存 |
| Hoppou Q8_0-dd4 / Q8_0-dd2 / Q4_K-dd2 | 3.401 / 3.322 / 2.460GB | 未核实 | 激进压缩深度解码器；作者明确提示连续长文会逐渐发闷、变薄，不符合我们的保真目标 |
| Hoppou 自转换 Q3_K / Q2_K | 未核实成品大小 | 未核实 | 工具接受这些类型，但作者提示可闻退化；不作为优先候选 |
| CUDA int4（alimpfard） | 4.199GB，含 codec | RTX 3080 Laptop 约 2.91GB 显存；另把约 1.7GB embedding 放主内存 | tinygemm/CUDA 专用；不到 3GB 显存不是总占用，也不是 Mac 支持 |
| HQQ int4（mesmertech） | 5.144GB，含 codec | RTX 4090 预热后约 5.20GiB 显存 | 只量化部分组件，需要专用 CUDA 加载器；卡片许可证表述与当前上游不一致，不能据此当成 Apache 权重 |
| torchao INT8 / MPS（smcleod） | 5.907GB，含 codec | 未给可比 footprint；M5 Max 暖机生成 RTF 约 4.5 | MPS 缺少相应融合 int8 矩阵核，作者实测比 BF16 更慢；不适合实时对话 |
| ComfyUI BF16 / INT8全投影 / INT8混合 / 仅文字编码器INT8 | 7.649 / 5.214 / 5.546 / 6.953GB，均含 codec | RTX 5090 文档分别约 7.51/5.21/5.53/6.82GiB 显存 | 离线工作流和 NVIDIA 跑分，不证明 Mac 实时；全 INT8 在该实现还变慢 |
| Rust GGUF BF16 / F16 / Q8_0 / Q4_0 | 含必需独立 codec，约 7.682 / 7.682 / 4.537 / 2.859GB | 作者 CPU 测试 Q8 约 4.3GB、Q4 约 3.4GB；非本机证据 | 当前验证 CPU、单次 WAV，无真正音频流；Q4 有明显退化，参考音色加指令也未完整路由 |
| Rust GGUF Q4_MIXED | 含 codec 约 4.514GB | 无可比实测 | 文件已存在，当前卡片没有充分解释/验证，不把它当已通过的升级 |
| 官方托管 API | 本地不用常驻该模型 | 模型在服务端 | 属于云服务，不满足本项目全本地要求 |

来源：[官方要求](https://huggingface.co/BreezeBlue/Breeze-TTS-2)、[Hoppou 模型/精度说明](https://github.com/HoppouAI/Breeze-TTS-2.cpp/blob/main/docs/models.md)、[Hoppou 实际文件](https://huggingface.co/HoppouAI/Breeze-TTS-2.cpp/tree/main)、[CUDA int4](https://huggingface.co/alimpfard/breeze-tts-2-int4)、[HQQ int4](https://huggingface.co/mesmertech/Breeze-TTS-2-int4-hqq-g64)、[MPS INT8](https://huggingface.co/smcleod/Breeze-TTS-2-int8)、[ComfyUI](https://huggingface.co/drbaph/Breeze-TTS-2-comfyui)、[Rust GGUF](https://huggingface.co/EvoAwaken-Workshop/Breeze-TTS-2-gguf)。

打包差异：Hoppou 转换器把 `audio_tokenizer/` 的 codec 张量写进 GGUF；该目录是转换时需要的源数据，不应再给成品重复加一份 0.682GB。Rust 的 mmproj codec 则是独立必需文件，已计入本表。audio.cpp、Hoppou 和 Rust 三套 GGUF 布局不同，不能因为后缀相同就互换加载器。依据：[Hoppou 转换源码](https://github.com/HoppouAI/Breeze-TTS-2.cpp/blob/main/scripts/convert_hf_to_gguf.py)、[audio.cpp GGUF 规则](https://github.com/0xShug0/audio.cpp/blob/main/docs/gguf.md)、Rust 模型卡。

**与当前千问的功能差异**

| 需求 | 当前 Qwen3-TTS 1.7B Base | Breeze TTS 2 |
| --- | --- | --- |
| 中文、英文和中英混说 | 支持；本项目已有实际使用 | 支持中文和英文，仍需实际混说对照 |
| 自定义参考音色 | 支持；已有本地参考与绑定 LoRA | 支持干净参考音频加准确原文的克隆 |
| 克隆时用指令控制情绪、语速、表演方式 | 当前 Base 没有官方 instruction-control 能力；项目做了文本、停顿等处理 | 原生 Voice Direction 是主要新增能力 |
| 根据内容自动安排每句情绪 | 现有规则不等于完整语义表演 | 有控制能力；App 仍需选择/传入合适指令，不能据此承诺自动表演总是正确 |
| 边生成边播放 | 当前已接入增量 PCM | Python MLX/Gust/audio.cpp 有可用路线；Swift/Rust 分支需分别看待 |
| 跨句完全不换人 | 仍有未完全解决的听感问题 | 也有跨句漂移公开报告，尚无保证 |
| 继承现有 weslie2 LoRA | 当前固定版本及加载器可使用相应窄适配器 | 不兼容，需要重新建立参考条件；训练权重不能直接搬过去 |
| 本地许可 | Apache 2.0 | 官方权重、衍生物及自托管输出为研究和非商业许可 |

Qwen 的 CustomVoice/VoiceDesign 型号具备不同能力，不能把它们的 instruction 支持写到我们正在用的 Base 上。依据：[Qwen 官方型号表](https://github.com/QwenLM/Qwen3-TTS#model-introduction)、[Breeze 模式说明](https://huggingface.co/BreezeBlue/Breeze-TTS-2)。

“换人”必须单独验收：[Breeze issue #25](https://github.com/breezeblue-ai/breeze-tts/issues/25) 记录相同参考、固定 seed、分段调用仍有音色差异。维护者建议清洁参考、匹配原文、归一化和更完整的段落，也明确表示没有确认问题已彻底解决。固定 seed 只能复现相同输入的随机路径，不保证不同台词都是同一人。不能用排行榜、声纹分数或一个短句替代人工长段试听。

**如果主要目标是进一步省内存，千问本身的选项**

| 千问选项 | 权重含 codec | 相对当前权重减少 | 代价与适用性 |
| --- | ---: | ---: | --- |
| 1.7B Base 8bit，当前 | 3.100GB | — | 保留当前基座与微调绑定 |
| 1.7B Base 4bit | 2.332GB | 约 25% | 同尺寸进一步量化；现有加载器、适配器兼容和听感需重验 |
| 0.6B Base 8bit | 1.987GB | 约 36% | 项目已有 `tts-standard` 档，但当前 1.7B LoRA 不能套用 |
| 0.6B Base 4bit | 1.707GB | 约 45% | 项目已有 `tts-light` 档；省权重最多，也需重验准确率和角色 |

依据：[1.7B 4bit](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-4bit/tree/main)、[0.6B 8bit](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit/tree/main)、[0.6B 4bit](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit/tree/main)。这是文件大小的变化，不能承诺运行占用也同比减少。

Breeze MLX 4bit 相对它自己的 BF16 权重少约 60%；相对我们当前千问 8bit 只少约 3%。因此它可以把 Breeze 原版的权重“打对折”，却不是把当前 VoiceDock 的内存再打对折。

**针对这台 Air 的选择建议**

1. 想提升可控情绪、语气与自然度：先拿标准 MLX 8bit 作声音对照，再与 4bit、Gust 对照。Gust 有较强的公开流式证据，但约 8.9GB 的测试占用不符合严格 4–5GB 预算。
2. 想把 TTS 单独控制在约 4–5GB：MLX 4bit 是首要测量对象，audio.cpp Q4 是另一条路线；目前没有足够证据承诺这些方案一定能达标并保持音色。不能靠少算 codec、缓存或 CPU offload 来达标。
3. 想把整个 App，包括 ASR、TTS、本地 LLM 都压在 4–5GB：现有日志表明仅 ASR 加本地校对就可能超过；需要按任务卸载/让路，和“TTS 单独占用”分开制定预算。
4. 内存容量上，32GiB 足以容纳这些主要 Mac 候选；真正未确定的是本机长文中文吞吐、并发听写争用和音色稳定性。不能仅凭能加载就判定适合实时对话。

**接到当前项目的工作量与后续验收**

安装的 mlx-audio 0.5.7 已包含 Breeze 实现，输出采样率也适配现有 24kHz 单声道音频通道。但当前 `models.py` 的 TTS 分支固定进入 `qwen_loader` 和 `QwenStream`，所以不是改一下模型名称就能正确使用 Breeze。应增加独立后端、模型与参考缓存标识，沿用流式播放及 Fn 优先调度；保留原模型便于同机对照。原始干净素材和转写可复用，Qwen LoRA 不可直接复用。

接入候选需分别测：冷加载、预热首包、首个可闻信号、扬声器起播；长段平均与最慢窗口 RTF；实际播放缺包/断续；本机 physical footprint 稳态与峰值；同时 Fn 听写时的让路和恢复。至少保留 60–120 秒带编号的中文、中英混说、情绪变化材料，与目标原声逐句核对。音色换人、错字或吞词不能因更快而通过；4bit 与 8bit 也必须独立核验。

本轮仅增加这份调查及 QA 资料，没有替换安装版、重新训练音色、修改设置或启动新的 GPU 推理。

**证据索引**

- `outputs/qa/tts-model-research-2026-10-25/public-model-metadata.json`：主要模型公开文件大小、固定 revision。
- `additional-model-metadata.json`：CUDA、MPS、ComfyUI、Rust 等补充包。
- `audio-cpp-breeze-package-files.json`：Metal 路线各 GGUF 的实际字节数。
- `voicedock-live-memory-groups.json`：只读汇总最近 24 小时的模型组合与内存。
- `qwen-historical-baseline.json`：10 月 21 日同一千问基座、ASR 同时加载的历史样本。
- `official-model-catalog.json`：本次 BreezeBlue 公开目录结果。
- 同目录的原作者文档快照与 `audio-cpp-tree.json`：便于核对调查时的实现状态；引用网页可能随上游更新变化。
