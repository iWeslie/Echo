# VoiceDock 项目与本地语音模型交接

2026-10-27后续静音供音复核：8192组辅助数据与1500步校准后，11k训练帧的辅助器仍不足。整句ABBA原路径10.8秒音频用时13.8–14.1秒，候选12.08秒音频用时15.0–15.1秒；各自重复波形相同，两路径不同。语音时长增加不能当作加速，约3秒累计供音缺口仍在，全部未通过，候选未安装。单行inverse-CDF与批量Gumbel的同key接受度不同，旧训练代理值不能冒充实测。完整证据见`docs/breeze-performance-2026-10-26.md`和`outputs/qa/speech-residency-2026-10-26/augmented-continuous-supply/`。当前安装版仍为下述20261027.1，只含已验证的ASR驻留策略修复；最后已重新核对原参考、两份适配器与本机就绪，所有自动测试静音。

更新日期：2026 年 10 月 27 日。此交接面向继续维护项目、在其他本地项目复用语音识别或调用自定义音色的 agent。新增 Breeze TTS 2 MLX 8bit 与独立本地适配器，详见下节。千问原有 weslie2 窄微调，与用户此前试听基本认可的宽候选仍是不同权重；宽候选尚未安装，不能直接覆盖。

最新安装为build `20261027.1`，修正TTS在正常及warning档余量足够时无条件卸载已预热ASR。先释放可选LLM/对齐/重叠检测，再重新测量内存；ready-TTS要求至少4GiB，cold-TTS要求模型估算体积+2GiB；critical和竞争分支中未知/不足读数仍撤销保留。924项完整引擎测试通过。真实warning档2、合成前5039–5642MiB可用余量的ABBA中，旧build .14合成后首字3.25–3.75秒，新策略0.42–0.43秒；标注文字一致、完整float32合成波形相同，原参考/适配器SHA保持。此前正常档对照为0.48–0.57秒。这里只通过受测预算下声学启动，不代表任意真实录音、最终收尾或所有压力均通过；本轮最终收尾0.71–1.35秒仍有波动。已核对62个嵌入引擎文件、固定签名、三项权限、Fn监听和本机就绪，并让出焦点保持后台运行；原生视觉/声音权重未改。证据在 `outputs/qa/speech-residency-2026-10-26/`，旧 .13/.14备份保留。原算术并行核验、私有提案训练及早期层复用仅在QA工具，未启用；Breeze本轮RTF2.29–3.29，持续供音仍未通过。内部模型轨迹禁止混入音色身份训练。

前一版为build `20261026.13`。解锁后build .12完整原生回归241项、2项压力条件跳过、零失败；此前锁屏失败的两项Siri时序另复测通过，87项Release音频回归保持。19:09的24/48kHz录音异常修复仍在：硬件输入格式、同ID格式变化失效缓存、Objective-C异常边界、Fn不预热闲置旧图、明确路由错误只重建一次。之后23:01实机复现了另一条崩溃：流式播放停止后收起声音设置触发窗口约束无限更新。build .13把试听检查器放入同一原生可调分栏；明暗布局专项2项通过，空闲/停止播放后各8次展开收起均通过。正常退出重启后Breeze/weslie2/104字原稿/80%音量、三项权限和Fn监听已核对；播放后真实收音与识别也成功，但非标注语料，不能据此说准确率通过。原参考、两套适配器、62个引擎文件与固定签名保持。物理音频设备热插拔未实测，不能宣称所有崩溃已清零。Breeze供音仍未追平千问；新GPU分块虽波形一致但无稳定收益，未启用。先读 `docs/breeze-performance-2026-10-26.md`，证据在 `outputs/qa/breeze-throughput-2026-10-26/`。

此前性能交付为 build `20261026.11`，优先阅读 `docs/breeze-performance-2026-10-26.md`。909项引擎回归通过，固定签名与62个嵌入引擎文件、原参考和两份适配器复核一致。保留此前编译单步等优化，新增后续试听句子的原算法上下文准备，以及完整试听稿的闲置文本编码器释放；相同进程的Breeze内存约减少1.2GiB，新文字重新读取原权重，开放式对话不主动执行该释放。快照仍有64/128/192MiB上限，没有目标音频预生成。持续实时目标仍未通过：独立原生23.15秒稿件累计缺音约9.66秒，最近整段界面复测（build .10）同稿仍RTF2.12–2.22、累计缺音约26.18秒；播放内存约3.5GiB、全部291缓冲播完、四句原声音码一致且上下文全命中，仍不能代替连续供音通过。最终build .11另补超过4000字时不能声明完整预览的原生边界，启动和完整预览准备已核对；没有将build .10的完整播放记录改标为 .11。多句、无损7bit存储、改写GPU指令、启动前前台角色等候选没有纳入正式路径；部分参考前缀复用改变了生成结果，也已排除。

听写故障历史先读 `docs/dictation-recurrence-2026-10-25.md`，上午失败记录仍在 `docs/dictation-focus-2026-10-25.md`。10 月 25 日修复版为 build `20261025.4`；当时 143 项原生专项、854 项引擎回归通过。v2 已恢复 QQ/Codex 焦点，但 12 轮采集全零；v4 补默认设备变化重建、一次零信号恢复、原始收音诊断及浮层不随主 App 隐藏。两轮同后端真实麦克风预览非零且有字，收尾约 123ms / 1419ms。22:11 用户确认有光效、完整持续出字；数值日志确认 Codex 真实 Fn、10 字符和逐次写入读回，首次有字约 638ms、首次确认约 708ms、收尾约 315ms。提问针对 QQ，但对应窗口没有新 QQ 日志，不能把 Codex 数值当 QQ；长期/高压仍未全部验收。正常内存下 55 秒空闲短样本首次出字约 384ms、收尾约 177ms；数小时空闲或高压后的 7–11 秒首次解码仍未全面验收。不能只看历史文字、短样本或旧测试说问题彻底解决。

## 10 月 26 日：Breeze 接入与独立训练

用户明确选择 `mlx-community/Breeze-TTS-2-mlx-8bit`，引擎 ID `tts-breeze`，固定版本 `c6e4a2ff6ab9afba68b7853de802273ffe23fb49`。13 个必要文件共 4,602,693,560 字节，已逐文件校验；不使用云服务，不升级现有 MLX 依赖。千问的三个档位继续保留。许可证副本在 `docs/licenses/BreezeBlue-Research-and-Non-Commercial.txt`。

“试听 → 声音设置”提供原音色克隆、原音色情绪控制、文字设计新声音、中文/英文、自由表达指令、CFG 强度、笑/叹气/咳嗽/清嗓子、随机性、Top P/K、重复抑制、种子、音频块和单段时长上限。语速与音量继续使用现有控制；语言与声音动作使用 Breeze 原生能力，情绪没有另接云端分析器。模型、控制参数持久化；一轮流式请求开始后固定其设置。

weslie2 的 Breeze 适配器与千问权重完全隔离：

- 数据：43 段训练、3 段独立验证，共 120.539 秒，沿用当前人工审核与排除结果。原声精确归档在该音色的 `reviewed-originals/`；WAV 的 PEAK 时间戳不能冒充内容变化。
- 配方：主声学模型末 8 层、深度模型末 2 层 q/v，rank 4、scale 2，256000 个参数，完整监督 16 码本。
- 最新权重 SHA：`5cc96167305d4031d2386a662c1264a9df2257e5be0ae01c3f85e666771a6b6d`。
- 路径：用户数据下 `voices/voice_8aac2ca47ee940c0/breeze/adapters/<SHA>/adapter.safetensors`，配套 `manifest.json`；数据库单独使用 `breeze_fine_tune` 字段。
- 3 轮、129 次更新，独立验证损失 2.507105 → 2.412167；约 150.28 秒，峰值 MLX 2639.90 MiB。原参考和冻结基座校验一致。`human_identity_accepted=false`，损失改善不等于用户已认可音色。
- 训练先保留编码器与音频编码，再释放它们加载声学训练部分，逐层梯度检查点降低峰值。后台训练给 Fn 让路；关键内存压力与不足余量会暂停并释放模型。不能删除保护强跑。

推理修正保持原 8bit 权重：去除未被使用的旧文本嵌入驻留；按检查点的声学原生 dtype 传递激活；只拼接完整量化行来减少提交，不重新量化。深度解码保留全部 16 码本，缓存最多 4 组编译变体。参考/文本缓存有界，取消后重置解码器。训练与推理用 `activation_policy=native-acoustic-dtype-v2` 严格绑定。

读音 A/B 发现：将千问的不可见连接词提示直接用于已训练 Breeze，会让“先生成”多读词；适配器路径因此使用审核原文的相同预处理，基础克隆保留其单独读音提示。可见文本保持原样。证据在 `outputs/qa/breeze-integration-2026-10-25/word-cues-ab/`。不要把某一个文本的回文正确当成所有多音字通过。

真实供给速度仍是开放项：独立脚本短句准备后首包约 0.25–0.70 秒，生成一秒音频约需 1.6–2.3 秒；安装版本次桌面负载下更慢，实测约 3.79–4.65 秒，最大供给间隙约 0.68–1.37 秒。不能拿脚本成绩当安装版成绩，也不能说实时供给或 200ms 已通过。流式协议与播放器保持增量处理，没有改回整段生成。音色身份、情绪自然度仍需用户试听。安装版复测播放器音量设为 0，验收结束后恢复原 80% 供用户手动试听。

此前接入阶段安装 build `20261026.2`，当时883项引擎回归通过，原生常规回归执行231项、2项可选压力用例跳过、0失败。历史真实SDK播放用例首次整套运行提前退出，隔离并固定静音后复跑通过（43.8秒）；不要抹去首次失败记录。当时安装版实测参考克隆、温柔表达、无参考声音设计与笑声、停止操作；千问高质量 ↔ Breeze切换和重启持久化已核对，三项授权与Fn监听有效。这些是接入阶段证据；本日最新安装、性能和测试以本文件开头及性能专题为准。

实际安装版克隆的 16 码本摘要与已回文正确的离线样本一致，PCM 相关系数 0.999999983，对应“现在先生成草稿，再继续修改。”。这只确认该句及处理链路，不能替代任意文本和角色听感验收。证据在 `outputs/qa/breeze-integration-2026-10-25/`：`installed-final.json`、`engine-model-handoff.log`、`native-regression-silent.log`、`native-sdk-muted.log`、`installed-playback/acceptance.json`、`breeze-installed.png`、`permissions-installed.png`。

离线静音验收入口（新输出目录不得已存在）：

```sh
VOICEDOCK_DATA='/Users/iweslie/Library/Application Support/VoiceDock' \
HF_HOME='/Users/iweslie/Library/Application Support/VoiceDock/models/huggingface' \
engine/.venv/bin/python tools/breeze_acceptance.py \
  --voice-id voice_8aac2ca47ee940c0 --output outputs/your-breeze-check
```

生产复用继续走常驻本地引擎。先用受鉴权的 `POST /v1/config` 设置 `tts_model=tts-breeze`，再调用 SDK：`prepare_voice(..., breeze={...})`、`stream_say(..., breeze={...})` 或 `converse(..., breeze={...})`。Breeze 参数见 `contracts/breeze-options.schema.json`。`mode=design` 可省略音色，其他模式需要真实参考与准确文字。后台微调通过 `POST /v1/voices/{vid}/breeze/train`，轮数 1–3；运行中拒绝并发 TTS/模型切换，Fn ASR 不受此限制。不要重复起一个读同一数据的重模型进程。

下文 `tools/local_voice_synthesize.py --profile app-current` 为兼容保留的“既有千问窄微调”入口，并不自动追随现在的 Breeze 模型选择。

## 项目位置与当前状态

| 项目 | 位置或状态 |
| --- | --- |
| 源码根目录 | `/Users/iweslie/.codex/.chatgpt-projects/g-p-68a01b08745081918ee4d61e4834217f/VoiceDock` |
| 当前安装版 | `/Applications/VoiceDock.app`，build `20261027.1`，当前 Breeze / weslie2 |
| 用户数据根目录 | `/Users/iweslie/Library/Application Support/VoiceDock` |
| 已有 Python 环境 | 源码根目录下 `engine/.venv/bin/python`，Python 3.12，Apple Silicon |
| 完整依赖 | `engine/pyproject.toml` 与 `engine/uv.lock`，不要随意升级 |
| 本地模型缓存 | 用户数据下 `models/huggingface/hub` |
| 工程审核项目 | `project_40b3e8c6ea104c68`，项目名 weslie |
| 最新源码与安装版差异 | 最终嵌入引擎与源码逐文件一致，含 Breeze、独立训练与预热/模型切换串行交接。固定权限身份不变 |
| 最近完整引擎回归 | 924项通过；见 `outputs/qa/speech-residency-2026-10-26/warning-engine-regressions.log`。918、909、896、883及854为此前阶段历史记录 |
| 最新听感反馈 | Breeze 尚待用户试听。此前用户认可的是千问宽候选的 42.52 秒十句样本，不得迁移为对 Breeze 的认可 |

项目有大量未提交修改和未跟踪实现，交接时保留整个当前工作区，不能只按 Git HEAD 恢复。父目录的 `sources/` 是同步参考，只读，不编辑、移动或删除。历史验收文档按日期保留，旧的“待安装”“未启用权重”等描述不代表现在；先看本文件，再查对应专题证据。

## 用户确认的范围与不能回退的要求

- ASR、开源本地 LLM、TTS、人声分离、OCR、微调都在 Mac 本机运行。不需要 Claude API Key、云端推理、SSH 或远端 CUDA 主机。附件里的云端/远程训练描述已被用户直接说明覆盖。
- 不向剪贴板写入听写结果，不借剪贴板粘贴；不遍历第三方输入框或窗口结构。允许使用当前焦点和正常写入所需属性，以及本应用诊断。不得把“发出按键”“识别结果在历史里”当作“宿主输入框已经写入”。
- 物理 Fn 按下开始当前音频采集，松手停止新增采集；此前已捕获音频可以排队收尾。短时间连续按松不能丢段、错序或把上一段识别稿写入下一段光标。
- 中文、英文及中英混说；不应幻觉出泰文等其他文字或把 Qwen、MLX 等提示词输出为听写内容。默认清理明显的“呃、嗯、啊”等口头填充词，避免误删有实际语义的词。
- 边说边持续出字，后文可回改前面的识别稿；避免蓝色选中文字。所有宿主均有完整输入法下划线合成态尚未确认，不能把普通字符串回改说成已实现通用 marked text。
- 优先实时吐词和 Siri 动画，后台界面、LLM 校对、视频分析、训练可以让路。不能靠削弱准确率、减少声音码本、降低模型精度、删除模糊或辉光来达标。
- 保留用户提供的 SiriGlass 视觉。使用预建隐藏浮层减少首次展示等待；后续动效要求是按下渐显、松手频谱归线再渐隐。收音边界与视觉渐隐独立，不因渐隐继续收音。普通 SDR 屏幕不强开 HDR/EDR；用户已暂时确认 Air 不再出现整体暗闪。
- UI 偏好 macOS 系统 App、系统设置与剪辑软件的原生分栏、工具栏、表格和时间线。保持现有项目选区、播放位置、审核接受/拒绝/移除、音色参考及旧音色。
- VoxCPM2 已由用户明确 pending，不要自行接入。上游“haiku5.5 extrahigh”是用户未来接入计划中的称呼，未核实具体模型标识或中文速度，不能编造其 tokens/s。

## 模型与版本

| 用途 | 引擎 ID | 本地模型与固定版本 |
| --- | --- | --- |
| 当前识别 | `asr-standard` | `mlx-community/Qwen3-ASR-1.7B-8bit`，`a8379a2e2f9e313c9292cdf1af4055ab56d50d55` |
| 当前合成 | `tts-breeze` | `mlx-community/Breeze-TTS-2-mlx-8bit`，`c6e4a2ff6ab9afba68b7853de802273ffe23fb49` |
| 可切回的千问合成 | `tts-quality` | `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit`，`e7dd0585652209fa0d7783659aad4e8a324de11c` |
| 本地对话与可选校对 | `llm-local` | `mlx-community/Qwen3-4B-Instruct-2507-4bit`，`50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b` |
| 辅助分析 | 设置中管理 | Silero VAD、CAM++、词级对齐、重叠检测、Mel-Band RoFormer；见模型目录与 `docs/THIRD_PARTY.md` |

ASR 1.7B 的 ID 是 `asr-standard`，不是 `asr-quality`。千问 TTS 另有 `tts-standard`（0.6B 8bit）、`tts-light`（0.6B 4bit），但千问绑定微调需要 `tts-quality`，不能跨档位套用。Breeze 使用独立适配器。核心运行依赖为 MLX 0.32.4、mlx-audio 0.5.7、mlx-qwen3-asr 0.4.4；以锁文件为准。

## 两个音色与两份微调

| 名称 | Voice ID | 当前实际状态 |
| --- | --- | --- |
| weslie | `voice_a52c36d55dfd4c54` | 原零样本参考克隆；未启用那些已被用户否决的旧实验权重 |
| weslie2 | `voice_8aac2ca47ee940c0` | 当前 Breeze 独立微调预览；千问窄范围 `local_lora_preview` 保留。两者的 `human_identity_accepted` 仍为 false |

两者当前参考均是原始 7.212 秒 `ref/calm.wav`，原文必须逐字对应：

> 所以说，就在十五年前的那一晚，我们追击神秘人，却不小心来到了现在这个时空。

参考 WAV SHA-256：`7ed14f17d5d2b4e9a746bde7ce794407a750cd81546a4e3d7747bb2c26ecc972`。不要仅凭名称或共用参考就认为两个音色的运行状态相同。

### App 当前启用的窄微调

- 目录：`/Users/iweslie/Library/Application Support/VoiceDock/voices/voice_8aac2ca47ee940c0/adapter/`。
- 文件：`adapter.safetensors`、`manifest.json`；该 manifest 来自训练 `acceptance.json`。
- 权重 SHA-256：`bff4e6059bb2be4e5bbaf11e3be88484df3762f1b87d6a78ce125514c4f146c8`。
- 主模型末 4 层 q/v LoRA，rank 4、scale 2；114688 个参数。
- 43 段训练、3 段独立验证，共 120.539 秒；3 轮 / 129 次更新，验证损失 4.394953 → 2.980700。
- 后续 24 句试听被用户指出 4、7、9、13、14、22、24 换人、11 略偏，因此这份启用状态不能写成已通过角色一致性。

### 用户最新试听基本认可的宽微调候选

- 目录：源码根目录下 `outputs/qa/weslie2-wide-v30/training-retry1/`。
- 必需文件：`adapter.safetensors`、`acceptance.json`。
- 权重 SHA-256：`ae65d91b560af61b5c9e81d385c14e2f9774d657ba05bdfecdc6e6e5697614a3`。
- 同一组真实训练/验证素材，同一原参考，原基座不变；主模型 28 层及残差预测器 5 层 q/v LoRA，rank 4、scale 2，905216 个参数。
- 3 轮 / 129 次更新，验证损失 4.394953 → 2.690946；峰值 MLX 4354.74 MiB，训练约 145.32 秒。
- 听音文件：`outputs/qa/weslie2-wide-v30/listening/wide-adapter-10-lines.wav`，42.52 秒；原编号 1、2、4、7、9、11、13、14、22、24。整体听感最新反馈见同目录 `human-review-v31.json`。
- 文字回文 9/10 归一化匹配，第 4 句“太好啦”被 ASR 转为“太好了”，仍是读音疑点。utility 调度和 1GiB 常驻上限下估算实时比约 0.92–1.43，不能宣称任意负载不断续。
- **尚未安装。正式 `voice_lora.py` 只接受原窄配方，直接复制宽权重到 App 音色目录会被拒绝。** 调用宽候选应使用下述独立 QA 加载器；未来产品化需新增严格的布局校验、音色隔离、取消恢复、内容与播放验收，不能把它改名伪装成窄配方。

## 最短的本地合成方式

先复用现有 Python 环境和下载好的模型，不重新安装整套依赖。第一次接手先只读检查：

```sh
cd '/Users/iweslie/.codex/.chatgpt-projects/g-p-68a01b08745081918ee4d61e4834217f/VoiceDock'
engine/.venv/bin/python tools/local_voice_synthesize.py --profile weslie2-wide --inspect
engine/.venv/bin/python tools/local_voice_synthesize.py --profile app-current --inspect
```

合成用户最新认可方向的宽候选：

```sh
engine/.venv/bin/python tools/local_voice_synthesize.py \
  --profile weslie2-wide \
  --text '请先生成一份草稿，再根据反馈逐句修改。' \
  --output outputs/handoff/my-wide-test.wav
```

复现 App 当前启用的窄微调，只换 profile，使用新的输出文件名：

```sh
engine/.venv/bin/python tools/local_voice_synthesize.py \
  --profile app-current \
  --text '请先生成一份草稿，再根据反馈逐句修改。' \
  --output outputs/handoff/my-current-test.wav
```

要用原 weslie 零样本参考，采用 `--profile app-current --voice-id voice_a52c36d55dfd4c54`。支持 `--text-file /绝对路径/短段文本.txt`，本示例限制 500 字；其他数据根目录用 `--data-root`，未来同绑定类型的 QA 权重用 `--checkpoint`。不要覆盖用户参考 WAV 或既有输出。

示例会在 `outputs/handoff/runs/` 建独立音色数据库副本，设置离线 HF 缓存，逐块写入单声道 24kHz PCM16 WAV，成功后写出同名 JSON，记录权重身份、参考 SHA、块数和诊断。原 App 音色、审核标签、项目及基座不改；不下载模型、不录麦、不操作剪贴板、不自动播放、不安装候选。它是短段导出示例，不等同于实时播放客户端或正式延迟基准。宽候选的 `synthesis.voice_adapter_sha256` 为 null，因为使用显式 QA 加载器；以外层 `adapter_sha256` 及已校验 manifest 确认，不要误判为没有加载宽权重。

不要让 App 的闲置 TTS 与独立脚本重复占用 GPU 内存。实际做法是切离“试听”到“听写”，在“设置 → 本地模型”卸载闲置 TTS，保留 ASR。只卸载而停留试听页，周期预热可能又加载 TTS。脚本用较低调度优先级，检测真实 Fn 和内存压力；活动时等待，警告或余量不足会停止，不应删掉保护强跑。完成后可回到试听页，原草稿保持不变。

## 在另一个本地项目中持续调用

生产接口使用常驻引擎与 `sdk/python/voicedock_client`。每次调用都新建进程、重新加载 1.7B 模型会增加冷启动和内存成本；长连接复用并调用 `prepare_voice()` 预热，但不提前伪造未来目标文本。

### 启动本机引擎

开发环境的等效入口如下。正式 App 已自行启动引擎，独立复用时应由调用方通过私有管道启动并持有自己的握手，不猜端口、不扫描 App 内存找 token，也不把握手写入公开日志。

```sh
cd '/Users/iweslie/.codex/.chatgpt-projects/g-p-68a01b08745081918ee4d61e4834217f/VoiceDock/engine'
VOICEDOCK_DATA='/Users/iweslie/Library/Application Support/VoiceDock' \
HF_HOME='/Users/iweslie/Library/Application Support/VoiceDock/models/huggingface' \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
.venv/bin/python -m voicedock --port 0
```

此命令第一行 stdout 含 `engine_ready`、随机 loopback 端口和本次私有 token，应该由父进程捕获，不粘到聊天。服务仅绑定 `127.0.0.1`，HTTP 与 WebSocket 都需 `Authorization: Bearer <本次握手token>`。不要启用 `--robot-port` 来绕过本地鉴权，它是另一个网络暴露功能，默认关闭。

| 接口 | 用途 |
| --- | --- |
| `GET /v1/health` | 检查引擎、模型与内存 |
| `GET /v1/voices` | 查询真实 voice ID；显示名不是 ID |
| `GET /v1/config` 与 `POST /v1/config` | 核对配置；在自己管理的引擎中用 `{ "tts_model": "tts-quality" }` 明确选择合成档位，写入该引擎数据根的配置，勿顺手改用户正在运行的 App |
| `POST /v1/models/tts-quality/load` | 启动加载任务，返回 job，不等于已经加载完成 |
| `POST /v1/tts/prepare` | `{ "voice_id": "voice_8aac2ca47ee940c0", "reference_index": 0 }`，预热参考/内核 |
| `WS /v1/tts/stream` | 发送 start、连续 text delta、end，接收 JSON 事件与 PCM16 二进制包 |
| `WS /v1/asr/stream` | 16kHz PCM16 输入的本地识别；详见 SDK `listen()` 与合约 |

源码 `server.py` 从 `settings.json` 读取当前模型配置；当前保存为 `tts-quality`。独立新数据根的缺省是 `tts-standard`，不能假定 load 某个模型就自动切换 active 模型。使用 API 前核对 active 配置；本交接脚本显式设为 `tts-quality`。

现有 SDK 的增量消费示例，`local_port`、`local_token` 来自调用方捕获的私有握手：

```python
import sys
sys.path.insert(0, '/Users/iweslie/.codex/.chatgpt-projects/g-p-68a01b08745081918ee4d61e4834217f/VoiceDock/sdk/python')
from voicedock_client import VoiceDock

async def speak(local_port, local_token, audio_queue):
    client = VoiceDock(f'http://127.0.0.1:{local_port}', local_token,
                       voice_id='voice_8aac2ca47ee940c0')
    await client.prepare_voice()

    async def deltas():
        yield '请先生成一份草稿。'
        yield '然后根据反馈逐句修改。'

    async for pcm16 in client.stream_say(deltas()):
        audio_queue.put_nowait(pcm16)  # 下游及时消费：24000Hz，单声道，little endian int16
```

本地 TTS WebSocket 返回音频数据，接收方负责排程到设备；不要误以为收包会自动在扬声器播放。`say()` 会把结果拼成完整 bytes，真正实时接入使用 `stream_say()`，不要等整段才播。正确处理 `segment`、`segment_done`、`done`、`cancelled`、`error`，取消后不能自动重发已经播过的文本；`paired` 仍是可选实验，不默认启用。**这条普通 API 当前调用的是 App 窄适配器，不是宽候选。**

## 加载与线程约束

`engine/voicedock/models.py` 管理固定版本下载、加载和全局实例；`EXECUTOR` 是串行 Metal 所有者。调用 `models.synthesize(text, reference_path, reference_text, callback, cancelled_event)`、`models.prepare_tts(...)`、卸载模型都应在该所有者上运行。不要从多个请求线程同时调用 MLX、重建/销毁 decoder 或跨线程修改全局模型。

`voice_lora.py` 在正式路径核对 voice ID、基座版本、原参考 SHA、审核摘要、适配器 SHA 和形状；切换音色恢复原投影并清除旧编译/提示状态。原 weslie 与 weslie2 虽共用参考，缓存仍按适配器身份隔离。不要绕过校验、把文件改名混装，或用重新量化融合权重当作“完全相同”。

宽候选示例复用 `tools/tts_voice_identity_probe.py::load_probe_adapter` 的严格 QA 校验，在独立进程中加载 28+5 层布局，避免正式窄适配器再叠加。新的训练使用 `_tts_runtime(..., base_only=True)`，明确恢复原基座；不能以已启用预览继续嵌套 LoRA。CPU 回归与本轮真实宽训练均覆盖这一边界。

环境变量须在 import `voicedock`、HF 和 MLX 相关库之前设置。`VOICEDOCK_DATA` 缺省是用户 Application Support；原生开发版可能改用仓库 `runtime/`，而安装版使用 Application Support。目录选错会看不到真实音色和模型，不能因此重新创建同名音色覆盖用户数据。

## 训练素材与再次微调

新音色来自工作室的真实已审核片段。原有 52 段接受素材约 146.689 秒，继承已确认的 11 项脏源排除，去掉其中仍接受的重叠副本及原参考重叠，保留 46 段 / 120.539 秒，43 训练、3 独立验证。新搜索片段从准确的局部分离缓存读取，不用原混音替代。

- 数据集：`outputs/qa/weslie2-finetune-v1/dataset/dataset.json` 与同目录 46 个 WAV。
- 审核来源：实际音色目录 `source-review.json`；旧 weslie 的延期训练记录仍保留，不能拿新音色授权去重训旧音色。
- 严格排除用户指出的混声/脏源及其重叠区间。单凭自动聚类或 CAM++ 低分不能推翻人工标签；不能把当前生成得“像”的音频当作真实训练目标。
- 训练前后复核参考、源区间、逐字文本、审核摘要与 WAV SHA，训练/验证按源分离，保留独立验证。新增音频后应重新核对/准备数据，而不是修改旧 manifest 来冒充绑定未变。
- 训练脚本 `tools/tts_voice_dataset_train.py`；准备脚本 `tools/prepare_weslie2_training.py` 是一次性快照，包含“已有审核不覆盖”的保护，不应盲目重跑。
- 宽训练采用隔离 `VOICEDOCK_DATA`，见 `outputs/qa/weslie2-wide-v30/preparation.json`。其中项目路径是指向本机原项目的链接，迁移后不能假定仍有效。声学推理不需要把整部视频重新分析，重训则需要对应真实素材与当前数据库。

## 识别与视觉的已知状态

全局 Fn、真实录音、中文/英文混说、连续按松三段、输入法稳定、QQ 非空选区兼容、Claude 初始焦点无值后的自主恢复都有修复及用户/受控实测。焦点恢复要求原应用、原光标代次、安全输入关闭，不能把旧识别稿重定向写进后来打开的输入框。无写入确认时完整结果留在本 App，不能用剪贴板或盲打隐藏失败。

ASR 的主要优化是实时包合并、编码/解码缓存、上下文窗口与复查调度、语言限制和填充词清理；没有宣称已训练新的识别模型权重。长句最终 20% 出字慢、极低内存与任意宿主输入延迟仍要按真实会话观察，不能保证所有场景一秒内完成。诊断区分采集、识别、收到的 partial、发字、读回确认、焦点恢复与松手收尾，日志历史不等于宿主输入成功。

关键文件：`app/Sources/VoiceDock/LiveDictation.swift`、`SystemServices.swift`、`DictationDiagnostics.swift`；引擎 `asr.py`、`asr_acceleration.py`、`asr_language.py`、`dictation_cleanup.py`、`context_worker_client.py`。视觉位于 `app/Sources/VoiceDock/SiriGlass/`，浮层控制在 `SystemServices.swift` 的 `HUDController`。不要恢复旧 SiriWave 占位效果替代用户的 SiriGlass。

## 视频工作室的工作流与性能边界

用户要求剪辑软件式流程：导入一系列视频，看到原生视频画面与可调整大小的预览；时间线上选多个短参考，对所有视频匹配同一目标角色；只把高概率候选切出、高亮，再审核声音、转写和内嵌字幕。背景音乐、杂音、混声、错误字幕要标记并允许拒绝；未完成核对不能直接用于训练。不限制为 3–15 秒，短到 1–2 秒的完整对白也有效。

- 时间线上方视频帧/刻度只移动红色播放线，下方声音区域才圈选；拖动同步画面。
- 空格播放/暂停，左右键逐帧，I/O 标记起止，选中片段 Delete 删除，多选删除、素材删除、捏合缩放、横向移动、撤销重做。
- 审核连播和停止时自动让当前片段进入可见窗口，保持已有缩放，必要时才平移；候选列表同步滚动，停止不跳回开头。
- 已测 37 分 37 秒单视频导入到可编辑波形：70.500 → 1.865 秒；当前视频初次定位目标候选约 17.062 秒、索引重用 0.295 秒。实际 App 从开始匹配约 17.498 秒定位 73 段。
- “一分钟以内”目前覆盖当前视频先看到候选，不代表 14 集全部人声分离、ASR、OCR、质量精查在一分钟结束。后台完整精查仍可能很久，已完成分块可恢复。
- Fn 活动暂停后台进程组，保留审核选择和派生缓存；不要为了验收速度重新分析全部视频或重置用户选区。

详细实现与证据见 `docs/video-import-performance.md`、`docs/studio-review-follow.md`、`docs/VIDEO_STUDIO.md`。

## 性能与尚未完成的验收

| 项目 | 当前边界与下一步 |
| --- | --- |
| 宽候选角色一致性 | 最新 42.52 秒样本用户认为差不多；扩大新文案与长段听感，尤其兴奋、问句、编号短句，不把总体偏好改写为逐句全通过 |
| 发音与断句 | 保留句号停顿、词边界和保守韵律；“先生成”等有修复，任意多音字、情绪自然度与“啦/了”疑点尚未全面验收 |
| 实时播放 | 保持真正流式；首包、首个有效声学信号、扬声器可闻起声、冷准备、持续供给分别计时。宽候选尚未完成正式高负载原生播放验收 |
| 延迟目标 | 用户后续愿按目标上游中文吐词节拍制定目标，要求自然连续、能追上播放。历史每句 200ms 目标没有全部通过，不继续声称已实现，也不凭未知上游名称计算固定吞吐 |
| 内存 | 曾报告约 15GiB 增长，已有缓存/资源让路与内存历史；仍需长期观察。MLX 活跃、缓存、常驻上限、进程 footprint 和系统压力分开统计，4/6GiB 驻留上限不是额外分配该大小 |
| 低内存优先级 | 保证实时输入、Siri 视觉；先暂停/释放后台 LLM 校对、视频分离和训练，不对系统做永久优先级/亮度修改 |
| 分发 | 本机固定证书签名与 Applications 安装已有验证；不是 Developer ID 公证、全新 Mac 或其他音频设备的完整分发验收 |

不要用 proxy 分数、训练损失、通过测试数或一次正常桌面负载覆盖用户明确的换人和漏字反馈。历史两句编号 4/7 与后续 24 句编号存在拆分，必须连同对应音频和 cues 看，不跨版本混用编号。

## 构建与排障入口

引擎回归在仓库根目录运行，加入本机音频工具路径，否则 `StreamingTempo` 测试会因找不到 ffmpeg 失败：

```sh
PATH="/opt/homebrew/bin:$PATH" engine/.venv/bin/python -m pytest engine/tests -q
```

MLX 初始化需要本机 Metal 权限，沙箱中 abort 不应算模型崩溃或测试通过；按执行环境正常授予该本地操作权限后重跑。新原生改动需按 README 用 Xcode 构建/测试，不能沿用上一版测试次数。打包入口 `tools/package.py`，依赖固定本机证书、随附 Python 与 FFmpeg；不要重签成新随机身份再要求用户反复加权限。

| 问题 | 先查什么 |
| --- | --- |
| 声音对不上或被拒绝加载 | `--inspect`、voice ID、profile、checkpoint SHA、基座版本、参考 SHA、审核摘要；不要仅看显示名 |
| App 与脚本结果不同 | 是窄/宽两份权重，还是开发 `runtime/` 与真实 Application Support 混用；检查安装源码差异 |
| 录音有光效但没字 | 本应用 `dictation-status.json`、听写文本/写入诊断；区分没采到音、没识别、没焦点、已发未确认，不扫描宿主结构 |
| 听写故障 | `docs/claude-focus-recovery.md`、`docs/continuous-word-latency.md`；不要重放旧失败稿到新的光标 |
| 合成卡顿或内存高 | 预热、重复引擎、system pressure、GPU 争用、供给空档、后台任务；先关闭闲置 TTS 预热实例，不削视觉或改量化 |
| 训练启动失败 | 看 `TrainingDeferred` 原因、Fn 是否活动、内存是否警告、缓存是否严格匹配；失败文件保留，不把安全退出当成功 |

## 必须保留的交接材料

至少保留整个源码工作区（含当前未提交文件）、本文件、`docs/AGENT_HANDOFF_PROMPT.txt`、`tools/local_voice_synthesize.py`、锁文件、`outputs/qa/weslie2-finetune-v1/`、`outputs/qa/weslie2-wide-v30/`、真实音色目录与 `history.sqlite`。完整视频工作室还依赖项目库、原视频和派生分离缓存；不要擅自打包或重跑大量视频。

迁移其他 Mac 时，HF snapshot 可能是软链接，不能只拷一个表面空的 snapshots 目录；保留可解析的权重、分词表、配置、固定版本与相应许可证。此交接未打包数 GiB 模型或影视原片，也未承诺跨机可直接双击运行。声学推理与继续训练所需材料不同，按目标分别迁移。

最新证据索引：`docs/tts-semantic-prosody.md` 的 v28–v31、`outputs/qa/weslie2-wide-v30/preservation.json`、`outputs/handoff/verification.json`。交接脚本的实测 WAV/JSON 位于 `outputs/handoff/smoke/`；其导出成功不代表新的音色听感或实时性已经全面通过。
