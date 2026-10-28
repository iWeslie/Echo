# 验证记录

<!-- HANDOFF_CURRENT_20261027 -->
## 2026-10-27 交接快照（优先于下文历史记录）

完整已做/未做清单、最新测量、安装版与源码差异、恢复方法及接手顺序见 [项目总报告](HANDOFF.md)。当前安装版20261027.1；新Breeze优化仅在源码。最终引擎933项通过；原生常规80例含2项条件跳过。限定条件双句RTF0.87–0.90、24.65秒原生零断续已有记录，但最新保留ASR长段两轮累计空档15.72/24.13秒，**持续实时未全面通过**。冷准备约7.8–9秒、3秒起播预算、原音色主观稳定与Siri压力帧率仍开放。不得用下文某次历史通过覆盖最新失败。

<!-- END_HANDOFF_CURRENT_20261027 -->

2026-10-18；Apple M4、32 GiB、macOS 27.0.1、Xcode 27.0。识别、Qwen3 大语言模型与声音合成全部本机运行。

| 检查 | 当前证据与边界 |
|---|---|
| Python 回归 | `outputs/python-tests-local.log`：285 项通过。包含迁移/WAL/取消、标定、下载续传与 hash、鉴权、协议、218 条共享分句用例、Unicode 稳定前缀、超时切句与取消、真实 Opus 编解码、SDK 完成竞态、字幕、采样裁剪质量、缓存清理与后台进程暂停。模型替身仅用于协议与边界测试。 |
| 新增 Swift 回归 | `outputs/native-ui-rerun-tests.log`：10 项通过，无跳过；包含原生 UndoManager、GET 设置、实时音频转换、导出覆盖及真实 SDK 音频集成。 |
| Swift 播放回归 | `outputs/native-tests-final.log`：5 项 XCTest 通过；4 项文本/Unicode/超时测试，1 项真实 SDK→原生音频播放集成测试。最后一轮约 51 秒。 |
| 真实 Mac 播放 | `outputs/qa/native-robot-playback.json`：PCM 和 Opus 各执行 say、文字对话、按 20ms 节奏传入系统测试录音的语音对话，共 6 次原生播放开始/结束回调；远端收到完成事件时已实际播完。最新两次完整录音→实际出声为约 3.071 与 3.278 秒，未达到 1.8 秒目标。最新文字输入的预热约 1.511 秒不计作完整语音性能。 |
| 独立机器人服务 | `outputs/qa/robot-acceptance.json`：独立 loopback 管理/机器人端口、独立鉴权，真实 PCM/Opus say/listen/converse，socket 审计未见外网连接。SDK 返回可播放 PCM；实体设备仍未验收。 |
| 工作室十阶段 | `outputs/qa/studio-separation-acceptance.log/json`：64 秒系统测试录音，真实两个人声分离分块、上下文重叠和交叉淡化，拼接后的母版/人声/伴奏时长一致；VAD、ASR、词级对齐、CAM++、响度、削波、重叠与伴奏能量比均实际计算。不能替代多人影视素材验收。 |
| 字幕与恢复 | `outputs/qa/studio-resume-subtitles.log`：真实 MKV 文字字幕抽取、故意不一致的字幕被标出；第一段对齐完成后暂停，继续时复用该段而仅计算其余两段。 |
| 分离彻底离线 | `outputs/qa/separation-worker-offline.log/json`：固定 SHA-256 权重及随附配置，推理子进程禁止网络连接，5.22 秒参考录音真实分离成功，推理约 16 秒。模型下载在设置中单独进行。 |
| 完全离线多轮 | `outputs/qa/offline-acceptance-cached.log`：真实本地 Qwen3 4B 十轮、保留“小林”记忆、输出真实音频，禁止外网连接；预热文字到 PCM 首包约 0.68–0.8 秒。 |
| 长语音与打断 | `outputs/qa/offline-speech-acceptance.log`：约 81 秒输入，多次 VAD 提交；修复后的 `offline-barge-in.log` 打断约 724 ms，未出现 MLX 跨线程销毁错误。 |
| ASR 缓存 | `streaming-backend-probe.log`：缓存后更新约 101–424 ms；声学窗口重编码加解码前缀复用，不宣称完整增量编码器。 |
| 三个 TTS 档位 | `outputs/qa/model-profiles.json`：0.6B 8bit、0.6B 4bit、1.7B 8bit 均真实生成；标准/轻量档仍高于 RTF 0.5 目标，高质量档不能保证实时。 |
| 十句音色评估 | `outputs/qa/voice-evaluation-ten.log`：中英混说十句 CER 0，平均 CAM++ 相似度约 0.610。仅系统参考声音，不能推算本人或影视音色质量。 |
| 三小时时间线 | `outputs/qa/timeline-benchmark.json`：合成 3 小时、210 个窗口，中位约 5 ms、P95 约 9.3 ms。不是原生连续 60fps 证据。 |
| 原生交互 | 见 `UI-ACCEPTANCE.md`；已实际操作侧栏、菜单、设置、素材导入、表格、检查器、时间线、裁剪弹窗、本地合成和文字对话。 |
| 发布产物 | `outputs/package-scope-completion.log`、`release-build.log`：Release 编译、嵌入 Python/MLX/Torch/分离依赖、LGPL FFmpeg 及对应源码、Opus、嵌套 ad-hoc 签名、DMG；最终签名、镜像、文件校验见 `outputs/delivery-verification.json`。 |

独立迁移检查 `outputs/relocation-verification.json` 已通过：在同一 Mac 的临时目录中复制 App，移除 Homebrew PATH，使用空数据目录启动内置引擎；全部 11 个模型正确标记未下载，鉴权、Opus、ffprobe、分离配置及依赖导入正常，运行后签名仍有效。这不能替代另一台 Mac 的图形安装验收。

## 开放的验收

用户本轮要求打开授权入口，最终安装版三项入口已逐一打开；用户重新添加最终安装版后，三项授权均已在应用中读回成功，真实五秒采集通过。全局上屏矩阵与回声消除仍保持开放，不再索取任何云凭据。RTF≤0.5、完整语音实际出声≤1.8 秒、ASR 首字/尾部、HUD 时间及原生三小时时间线 60fps 尚未全部达标或验证。

图表/GroupBox 已换成语义面板及原生绘制，并已实际通过看板、基准报告、统计和标定图表的完整 AX/截图操作；组合无障碍状态仍未全部覆盖。本人 30 条录音、50 正/50 负声纹标签、实体机器人、其他/全新 Mac 与 Developer ID 公证条件仍缺失。

## 新增维护功能验证

`outputs/qa/modelscope-availability.json`：七个主模型配置从 ModelScope 实际下载，SHA-256 与锁定文件清单一致。74 个模型文件的期望大小与 hash 随引擎保存；全部大权重的第二来源下载不计作已测。

迁移测试在临时目录中真实执行复制、外部符号链接保存、SQLite WAL 备份、校验、取消与非空目录保护。标定的 101 条合成向量仅用于验证独立种子、50/50 验证集、ROC、阈值与报告持久化的计算路径，不是实际识别人准确率的证据。

独立自检已从原生窗口实际运行：ffmpeg/ffprobe 可执行，Opus 回环，当前 ASR/TTS/LLM/VAD 模型实际加载共八项通过。最终安装版三项权限已授权且实际五秒采集通过；跨应用输入和录音对照文本仍待实测。

## 本轮全面复测与安装

参见 UI-ACCEPTANCE.md。修复实时音频隔离崩溃、系统三栏裁切、空搜索旧选择、导出覆盖、应用规则批量误添加、A/B 状态污染及对话阶段误导。全部 285 Python 与 10 Swift（含实际音频）回归通过。发布包移除开发路径，使用 Application Support；434 个数据文件共 14,876,180,595 字节复制后逐文件 SHA-256 相等，保留原目录及旧标准目录备份。图标重新绘制并生成全部 icns 尺寸。安装和迁移读回以对应 JSON 为准。

实时听写追加回归：`outputs/native-live-dictation-tests.log` 14 项全部通过、无跳过，含原生实际播放与新增 UTF-16/emoji/人工修改保护。全局热键按用户实测仍保持未通过，正在统一运行版本并复测。详见 UI-ACCEPTANCE.md 追加记录。

固定本机签名：`outputs/qa/local-signing-verification.json` 使用隔离的本机签名钥匙串，在两个内容不同的真实 App 构建上验证 CDHash 不同、证书绑定的 designated requirement 相同。没有修改系统信任设置。私钥与密码只在被 Git 排除的本机 `.signing/` 目录中，不进入 App/DMG/源码归档；这仍不是 Developer ID 或 Apple 公证。后续本机打包复用这一身份。

最后一次完整原生回归共 14 项通过，六次真实播放回调齐全；同轮完整录音到实际出声为 3.071 与 3.278 秒（不是此前较快轮次），仍不满足 1.8 秒。固定证书安装版重授权后的原生权限与监听状态已读回通过，物理 Fn 和跨应用输入待实测。
