# VoiceDock

面向 Apple Silicon 的本地 macOS 语音工作站：按住 Fn 实时听写、视频选片与音色训练、自定义音色、Qwen / Breeze 流式合成、本地对话，以及给机器人等外部设备用的 Python SDK。所有识别、推理与训练都在本机完成。

> **当前状态（2026-10-27 交接）**：功能大量可用，但没有全部验收通过。Breeze 高负载供音、原角色音色稳定、听写偶发不出字、Siri 压力帧率仍是开放项。完整进度与证据口径见 [Docs/Handoff/HANDOFF.md](Docs/Handoff/HANDOFF.md)，本次整理与 UI 重构记录见 [Docs/Handoff/PROJECT-REPORT-2026-10-27.md](Docs/Handoff/PROJECT-REPORT-2026-10-27.md)。

## 目录结构

```
VoiceDock.xcodeproj      由 project.yml 生成（XcodeGen），不要手改
project.yml              Xcode 工程定义
VoiceDock/               macOS App 目标
  App/                   App 入口、根视图、全局状态 AppState
  Models/                与引擎共享的数据模型
  Features/              按功能划分的界面
    Dictation/ Speech/ Studio/ Voices/ Dashboard/ Settings/ Onboarding/
  HUD/                   SiriGlass 听写光效与悬浮面板
  Services/              引擎进程、音频、系统集成（热键、权限、上屏）
  DesignSystem/          通用界面组件、语义颜色与材质
  Resources/             Assets.xcassets、AppIcon.icon（Icon Composer）
  Support/               Info.plist、entitlements、桥接头
VoiceDockTests/          原生单元与集成测试
Engine/                  Python 3.12 本地引擎（FastAPI/WS、MLX 模型、工作室、训练）
SDK/Python/              voicedock_client：say / listen / converse
Contracts/               OpenAPI、AsyncAPI、事件 Schema、跨语言切句用例
Helpers/SubtitleOCR/     打包进 App 的字幕 OCR 命令行工具
Scripts/                 打包、FFmpeg 构建与安装包校验
Tools/                   真模型验收、基准与研究探针（见 Tools/README.md）
Vendor/SiriGlass/        用户提供的 SiriGlass 原始素材
Docs/                    交接、产品规格、ADR、工程记录、许可证（见 Docs/README.md）
```

以下目录不进 Git，只在本机存在。`Assets/` 与 `DevAssets/` 内各有一个空的 Git 仓库作保护，`git clean -fdx` 会跳过它们：

| 目录 | 内容 |
|---|---|
| `Assets/` | **安装版的正式数据**（模型、音色、项目、听感复核、历史、日志）。打包时写入 App 的 `VoiceDockDataRoot`；偏好设置仍在系统偏好里。 |
| `DevAssets/` | 开发版的隔离数据根，是 `Assets/` 的 APFS 克隆。Debug 构建、源码引擎与工具默认使用它，不会触碰正式数据。 |
| `.signing/` | 本机固定签名身份（私钥在独立钥匙串里）。打包用它签名，系统权限才能在更新后保留。 |
| `Artifacts/` | 历史 QA 证据（文本/截图）、测试夹具音频、当前训练集与候选。旧文档里的 `outputs/qa/…` 对应这里的 `Artifacts/qa/…`。 |
| `Build/` | 构建产物：DerivedData、打包后的 App、FFmpeg 运行时、SubtitleOCR。可随时重建。 |

## 开发

需要 Xcode 27、XcodeGen、uv。

```sh
# 引擎
cd Engine
uv sync --python 3.12 --extra studio --frozen
uv run pytest -q

# App
cd ..
xcodegen generate
xcodebuild -project VoiceDock.xcodeproj -scheme VoiceDock -configuration Debug \
  -derivedDataPath Build/DerivedData CODE_SIGNING_ALLOWED=NO test
```

Debug 构建的 Bundle ID 是 `com.weslie.voicedock.dev`，与已安装的 `/Applications/VoiceDock.app`（`com.weslie.voicedock`）分开保存偏好设置、钥匙串条目与系统权限，可以同时运行而互不干扰。开发版没有输入监控/辅助功能授权时，全局 Fn 听写不会生效，这是预期行为。

打包：`python3 Scripts/package.py --reuse-runtime --build-version <版本号>`（需要先运行 `Scripts/build_ffmpeg.py`）。固定本机签名身份不在仓库内，需要时用 `VOICEDOCK_SIGNING_DIR` 指向原机器的 `.signing/` 目录。当前只有本机签名，不是 Developer ID 公证发布。

## SiriGlass 光效调试

菜单「工具 → SiriGlass 光效调试…」（⌥⌘G）、菜单栏图标或「设置 → 听写」打开；`open -a VoiceDock --args -openSiriGlassTuner YES` 启动后直接打开。左侧透明舞台用真实渲染器把光效叠在窗口后面的内容上，可拖框改尺寸、⌘+/⌘− 缩放；右侧编辑模糊衰减曲线（单调三次插值，默认 7 点复现原版公式，误差 < 2.5/255）、过渡带、最大模糊半径、辉光半径与强度。「刷新预览」（⌘R）应用到左侧，「提交」（⌘↩）写入共享偏好域 `com.weslie.voicedock.siriglass` 并发分布式通知，开发版与安装版的听写 HUD 立即生效。删除该偏好域即回到原版：`defaults delete com.weslie.voicedock.siriglass`。单元测试始终使用原版参数。

## 关键边界

- 全部本地运行：不需要云端 API Key、SSH 或远程训练；VoxCPM2 pending，Haiku 上游未接通。
- 听写不借用剪贴板、不切换输入法、不检索外部输入框结构。
- Breeze 保持原 8bit / 16 码本、原参考与 LoRA、原语速与流式输出；自动测试静音。
- SiriGlass 保留原光效与模糊，不以降低视觉换帧率。
