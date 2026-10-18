# VoiceDock

面向 Apple Silicon 的本地语音工作站。原生 Swift 6 / SwiftUI 界面，Python 3.12 / FastAPI 引擎，Qwen3 ASR 与 TTS 在本机运行。

**当前交付：0.1.0 开发版。完整产品规格尚未全部完成或验收。** 原规格保存在 `docs/product-spec.md`；逐项状态见 [docs/STATUS.md](docs/STATUS.md)，测试证据见 [docs/VERIFICATION.md](docs/VERIFICATION.md)。

## 使用

打开 `outputs/VoiceDock.app`。开发版 DMG 位于 `outputs/VoiceDock-0.1.0-arm64-dev.dmg`。App 内置 Python 运行时、锁定依赖与 ffmpeg，不依赖终端环境启动。当前机器复用仓库的 `runtime/` 模型与验收数据；搬到其他 Mac 时会使用 Application Support，并需要下载模型。

1. 在设置页授权麦克风、输入监控和辅助功能；地球键设置为“不执行任何操作”。系统授权须由用户本人操作。
2. 在“听写”输入区或其他 App 的编辑框中，长按 Fn，说话后松开。
3. “音色库 → 创建音色”选择 3–12 秒干净参考音频，填写逐字一致的文字；也可以现场录音。
4. 在“试听”中输入文本并合成，听取逐句音频，导出 WAV。
5. 工作室导入素材后运行流水线，选择种子、匹配、接受片段、创建 L1 音色或导出训练集。测试项目明确标记为“系统参考录音”。
6. Claude 对话需在设置页填写自己的 Anthropic API Key。密钥仅进入 macOS 钥匙串和引擎内存。机器人桥接默认关闭；在设置页开启时使用独立 token。

## 开发

```sh
cd engine
UV_CACHE_DIR=../.cache UV_PYTHON_INSTALL_DIR=../.python uv sync --python 3.12 --extra studio --frozen
uv run pytest -q
cd ../app
xcodegen generate
xcodebuild -project VoiceDock.xcodeproj -scheme VoiceDock CODE_SIGNING_ALLOWED=NO test
```

打包：在仓库根目录运行 `python3 tools/package.py --dmg`。需要 Xcode、XcodeGen 与 arm64 ffmpeg。生成的是 ad-hoc 签名开发版，未完成 Developer ID 签名、公证和全新系统安装验收。

## 目录

| 目录 | 内容 |
|---|---|
| `app/` | 原生界面、菜单栏、权限、热键、录音、HUD、AX 上屏、音频播放 |
| `engine/` | 本地 API、模型、工作室、音色、合成、Claude、评估、实验性远程训练 |
| `contracts/` | OpenAPI、WebSocket 事件 Schema、AsyncAPI、200 条跨语言切句用例 |
| `sdk/python/` | 机器人异步客户端与可运行示例 |
| `tools/` | 真模型回环、ASR 评估、打包工具 |
| `docs/` | 规格、ADR、验收记录与未完成清单 |

开发版包含的 ffmpeg 为 GPL-3.0-or-later 构建。模型与依赖的许可证、来源和再分发边界见 `docs/THIRD_PARTY.md`。不要把此开发包直接当作已完成商业分发合规的发布包。
