# Echo

> 2026-12-11 起项目名为 Echo，此前叫 VoiceDock。带日期的历史文档保留当时的名字；新旧名字对照见 [Docs/Handoff/PROGRESS-2026-12-11.md](Docs/Handoff/PROGRESS-2026-12-11.md)。

面向 Apple Silicon 的本地 macOS 语音工作站：按住 Fn 实时听写、视频选片与音色训练、自定义音色、Qwen / Breeze 流式合成、本地对话，以及给机器人等外部设备用的 Python SDK。所有识别、推理与训练都在本机完成。

> **当前状态（2026-10-27 交接）**：功能大量可用，但没有全部验收通过。Breeze 高负载供音、原角色音色稳定、听写偶发不出字、Siri 压力帧率仍是开放项。完整进度与证据口径见 [Docs/Handoff/HANDOFF.md](Docs/Handoff/HANDOFF.md)，本次整理与 UI 重构记录见 [Docs/Handoff/PROJECT-REPORT-2026-10-27.md](Docs/Handoff/PROJECT-REPORT-2026-10-27.md)。

## 目录结构

```
Echo.xcodeproj           由 project.yml 生成（XcodeGen），不要手改
project.yml              Xcode 工程定义
Echo/                    macOS App 目标
  App/                   App 入口、根视图、全局状态 AppState
  Models/                与引擎共享的数据模型
  Features/              按功能划分的界面
    Dictation/ Speech/ Studio/ Voices/ Dashboard/ Settings/ Onboarding/
  HUD/                   SiriGlass 听写光效与悬浮面板
  Services/              引擎进程、音频、系统集成（热键、权限、上屏）
  DesignSystem/          通用界面组件、语义颜色与材质
  Resources/             Assets.xcassets、AppIcon.icon（Icon Composer）
  Support/               Info.plist、entitlements、桥接头
EchoTests/               原生单元与集成测试
Engine/                  Python 3.12 本地引擎（FastAPI/WS、MLX 模型、工作室、训练）
SDK/Python/              echo_client：say / listen / converse
Contracts/               OpenAPI、AsyncAPI、事件 Schema、跨语言切句用例
Helpers/SubtitleOCR/     打包进 App 的字幕 OCR 命令行工具
Scripts/                 打包、FFmpeg 构建与安装包校验
Tools/                   真模型验收、基准与研究探针（见 Tools/README.md）
Vendor/SiriGlass/        用户提供的 SiriGlass 原始素材
Docs/                    交接、产品规格、ADR、工程记录、许可证（见 Docs/README.md）
```

日常从 `/Applications/Echo.app` 启动唯一的正式版，使用本仓库的 `Assets/`。以下目录保存在本机。请保留正式数据中的嵌套 `.git`，它可以防止误清理。

| 目录 | 内容 |
|---|---|
| `Assets/` | **安装版的正式数据**（模型、音色、项目、听感复核、历史、日志）。打包时写入 App 的 `EchoDataRoot`；偏好设置仍在系统偏好里。 |
| `Build/TestData/` | 按需创建的隔离目录。Xcode Debug 和源码引擎默认在此保存数据，普通启动无需复制模型或音色。 |
| `.signing/` | 本机固定签名身份（私钥在独立钥匙串里）。打包用它签名，系统权限才能在更新后保留。 |
| `Artifacts/` | 历史 QA 证据（文本/截图）、测试夹具音频、当前训练集与候选。旧文档里的 `outputs/qa/…` 对应这里的 `Artifacts/qa/…`。 |
| `Build/` | 构建产物：DerivedData、打包后的 App、FFmpeg 运行时、SubtitleOCR。仅构建缓存可按需重建。 |

## 从零开始（一台没装过 Echo 的 Mac）

需要 Apple Silicon、macOS 27、Xcode 27（含命令行工具）和 Homebrew。仓库里没有模型、音色和签名身份，下面的步骤都不需要它们。

```sh
brew install xcodegen uv opus

# 引擎的 Python 环境（下载约 1 GB 的依赖）
(cd Engine && uv sync --python 3.12 --extra studio --frozen)

# App 自带的 LGPL FFmpeg，约 2 分钟
python3 Scripts/build_ffmpeg.py

# 打包成 Build/Echo.app；数据放在 ~/Library/Application Support/Echo
python3 Scripts/package.py --ad-hoc-sign --data-root ""
python3 Scripts/verify_package.py
open Build/Echo.app
```

第一次打开会出现四步引导：

1. **下载模型**：语音识别、对话、语音合成和语音活动检测，共约 6.7 GB，从 Hugging Face 下载，可以在“设置 > 模型”里换成 ModelScope 或镜像地址。只想听写的话，只需要语音识别（约 1.9 GB，或 0.7 GB 的小模型）。
2. **权限**：麦克风由 App 询问一次；输入监控和辅助功能要在“系统设置 > 隐私与安全性”里手动打开。三项都打开之前，全局 Fn 听写不会生效。
3. **朗读和对话需要先有一个音色**：仓库和安装包都不带音色，在“音色库”里录一段或导入一段清晰的录音即可创建。

`--ad-hoc-sign` 的签名只对这一次构建有效，重新打包后 macOS 会把它当成另一个 App，三项权限要重新授予。想让构建产物和已安装的 Echo 完全分开（设置、钥匙串、权限都不共用），加 `--bundle-identifier com.example.echo.test`。

## 开发

日常开发直接在 Xcode 里运行 Debug 构建：它用 `Engine/.venv` 里的引擎和 `Build/TestData/` 里的数据，所以要先完成上面的 `uv sync`；没有这个环境时，App 左下角的引擎状态会提示要运行的命令。需要工作室的视频导入时再运行 `Scripts/build_ffmpeg.py`。实验、训练和测试合成须静音并使用隔离目录。单独运行工具时显式设置 `ECHO_DATA`，训练时将 `HF_HOME` 设为该目录下的 `models/huggingface`。默认使用 `Build/TestData/` 的工具按需准备模型和样本；支持指定路径的工具也可以使用其他隔离目录。

```sh
# 引擎测试（用上面编出的 FFmpeg 和 Homebrew 的 Opus）
MEDIA="$PWD/Build/ffmpeg-runtime/bin"
(cd Engine && ECHO_FFMPEG="$MEDIA/ffmpeg" ECHO_FFPROBE="$MEDIA/ffprobe" \
  ECHO_OPUS=/opt/homebrew/lib/libopus.0.dylib PATH="$MEDIA:$PATH" uv run pytest -q)

# App
xcodegen generate
xcodebuild -project Echo.xcodeproj -scheme Echo -configuration Debug \
  -derivedDataPath Build/DerivedData CODE_SIGNING_ALLOWED=NO test
```

Debug 构建的 Bundle ID 是 `com.weslie.echo.dev`，与已安装的 `/Applications/Echo.app`（`com.weslie.echo`）分开保存偏好设置、钥匙串条目与系统权限，可以同时运行而互不干扰。开发版没有输入监控/辅助功能授权时，全局 Fn 听写不会生效，这是预期行为。

作者本机的打包：`python3 Scripts/package.py --reuse-runtime --build-version <版本号>`，数据写在仓库的 `Assets/`，用 `.signing/` 里的固定本机签名身份签名，系统权限在更新后保留。这个身份不在仓库内，其他 Mac 用上一节的 `--ad-hoc-sign`。当前没有 Developer ID 签名和公证：从网上下载的安装包第一次打开会被 macOS 拦下，需要在“系统设置 > 隐私与安全性”里点“仍要打开”。

## SiriGlass 光效调试

菜单「工具 → SiriGlass 光效调试…」（⌥⌘G）、菜单栏图标或「设置 → 听写」打开；`open -a Echo --args -openSiriGlassTuner YES` 启动后直接打开。左侧透明舞台用真实渲染器把光效叠在窗口后面的内容上，可拖框改尺寸、⌘+/⌘− 缩放；除了手柄和控件，按住窗口上任何位置（透明舞台、虚线框里面、右侧的文字和留白）都拖动整个窗口；右侧编辑模糊衰减曲线（单调三次插值，默认 7 点复现原版公式，误差 < 2.5/255）、过渡带、最大模糊半径、辉光半径与强度。「刷新预览」（⌘R）应用到左侧，「提交」（⌘↩）写入共享偏好域 `com.weslie.echo.siriglass` 并发分布式通知，开发版与安装版的听写 HUD 立即生效。删除该偏好域即回到原版：`defaults delete com.weslie.echo.siriglass`。单元测试始终使用原版参数。

## 关键边界

- 全部本地运行：不需要云端 API Key、SSH 或远程训练；VoxCPM2 pending，Haiku 上游未接通。
- 听写不借用剪贴板、不切换输入法、不检索外部输入框结构。
- Breeze 保持原 8bit / 16 码本、原参考与 LoRA、原语速与流式输出；自动测试静音。
- SiriGlass 保留原光效与模糊，不以降低视觉换帧率。

## 许可

Echo 自己的源码以 [MIT 许可](LICENSE) 发布。

打包出来的 App 里还有别人的组件，下载的模型也各有许可，都不随 MIT 改变，清单见 [Docs/Licenses/THIRD_PARTY.md](Docs/Licenses/THIRD_PARTY.md)。其中两项不允许商用：Breeze TTS 的权重（BreezeBlue 研究与非商用许可）和人声分离用到的 diffq（CC BY-NC 4.0）。
