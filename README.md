# VoiceDock

面向 Apple Silicon 的本地语音工作站。原生 Swift 6 / SwiftUI 界面，Python 3.12 / FastAPI 引擎，Qwen3 ASR、Qwen3 Instruct 开源大语言模型与 Qwen3 TTS 全部在本机运行。

**本轮正在补齐全部本地功能并逐项验收。当前进度与证据以 [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) 为准。** 原规格保存在 `docs/product-spec.md`；逐项状态见 [docs/STATUS.md](docs/STATUS.md)，测试证据见 [docs/VERIFICATION.md](docs/VERIFICATION.md)。

最新音色流式合成优化与未完成项见 [低延迟验收记录](docs/tts-streaming-acceptance.md)。当前桌面负载下的持续供给和每句 200 ms 目标仍未全部通过；接口首包、冷准备和实际声学起声分别记录。

“先生成”词边界、保守韵律采样和三档模型复测见 [中文朗读修正](docs/tts-semantic-prosody.md)。发音提示只进入推理，界面文字保留原样；任意多音字与主观自然度尚未全部验收。

## 使用

打开 `outputs/VoiceDock.app`。本机安装包位于 `outputs/VoiceDock-0.1.0-arm64.dmg`。App 内置 Python 运行时、锁定依赖与 ffmpeg，不依赖终端环境启动。打包版使用本机 Application Support 保存模型与项目；开发版可以使用仓库的 `runtime/`。其他 Mac 首次使用需要下载模型。

1. 使用 ⌘, 打开独立设置窗口，在“隐私与权限”中授权麦克风、输入监控和辅助功能；地球键设置为“不执行任何操作”。系统授权须由用户本人操作。
2. 在“听写 → 测试听写”或其他 App 的编辑框中，长按 Fn，说话后松开。听写直接输入，不自动复制、不借用剪贴板粘贴；未能写入的完整结果留在听写页。
3. “音色库 → 创建音色”选择干净、完整的参考片段，填写逐字一致的文字；支持短对话，也可以现场录音。
4. 在“试听”中输入文本并合成，听取逐句音频，导出 WAV。
5. 工作室可导入整个视频系列，在原生播放器、缩略帧与同步波形中选取声音；使用一个可调字幕框在本机识别画面字幕，再跨集匹配、逐段核对音频与文字，创建零样本音色或导出数据集。详见 [视频工作区操作与验收](docs/VIDEO_STUDIO.md)。系统设置风格重构与本轮验证边界见 [界面重构记录](docs/SYSTEM_UI.md)。
6. 对话使用本机 Qwen3 4B Instruct，首次下载后即可离线使用，无需 API Key。麦克风开启后自动收尾，开口可打断。机器人桥接默认关闭；在设置页开启时使用独立 token。默认在 Mac 实际播放，设置 `play_on="robot"` 可返回 PCM/Opus 到设备。

项目不包含云端推理、SSH 连接或远程训练。原始参考文档中的相关内容已由用户本轮直接说明覆盖。

使用“工具 → 基准报告…”导入 `tools/asr_bench.py` 或模型基准生成的 JSON，查看原生对比图。设置的模型页可切换官方源、ModelScope 或兼容镜像；高级页可运行独立自检和迁移工作室目录。工作室编辑支持 ⌘Z / ⇧⌘Z，筛选检查器内可运行声纹阈值标定。

当前完整验收仍有开放项，尤其是真实负载性能、全新系统安装和公证分发，详见验收台账。

## 开发

```sh
cd engine
UV_CACHE_DIR=../.cache UV_PYTHON_INSTALL_DIR=../.python uv sync --python 3.12 --extra studio --frozen
uv run pytest -q
cd ../app
xcodegen generate
xcodebuild -project VoiceDock.xcodeproj -scheme VoiceDock CODE_SIGNING_ALLOWED=NO test
```

打包：在仓库根目录运行 `python3 tools/package.py --dmg`。需先运行 `python3 tools/build_ffmpeg.py` 构建随附源码的 LGPL FFmpeg，再执行打包。需要 Xcode、XcodeGen。本机安装包采用固定本机证书签名，未完成 Developer ID 签名、公证和全新系统安装验收。

## 目录

| 目录 | 内容 |
|---|---|
| `app/` | 原生界面、菜单栏、权限、热键、录音、HUD、AX 上屏、音频播放 |
| `engine/` | 本地 API、模型、工作室、音色、合成、本地 LLM、评估、Opus 和诊断 |
| `contracts/` | OpenAPI、WebSocket 事件 Schema、AsyncAPI、218 条跨语言切句用例 |
| `sdk/python/` | 机器人异步客户端与可运行示例 |
| `tools/` | 真模型回环、ASR 评估、打包工具 |
| `docs/` | 规格、ADR、验收记录与未完成清单 |

媒体运行时现使用自行构建的 LGPL FFmpeg，附带与二进制对应的官方源码和构建配置。模型与依赖的许可证、来源和再分发边界见 `docs/THIRD_PARTY.md`。不要把此本机包直接当作已完成商业分发合规的发布包。
