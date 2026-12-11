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

## 开发

需要 Xcode 27、XcodeGen、uv。实验、训练和测试合成须静音并使用隔离目录。单独运行工具时显式设置 `ECHO_DATA`，训练时将 `HF_HOME` 设为该目录下的 `models/huggingface`。默认使用 `Build/TestData/` 的工具按需准备模型和样本；支持指定路径的工具也可以使用其他隔离目录。

```sh
# 引擎
cd Engine
uv sync --python 3.12 --extra studio --frozen
MEDIA="/Applications/Echo.app/Contents/Resources"
ECHO_FFMPEG="$MEDIA/Bin/ffmpeg" ECHO_FFPROBE="$MEDIA/Bin/ffprobe" \
  ECHO_OPUS="$MEDIA/Libraries/libopus.0.dylib" PATH="$MEDIA/Bin:$PATH" uv run pytest -q

# App
cd ..
xcodegen generate
xcodebuild -project Echo.xcodeproj -scheme Echo -configuration Debug \
  -derivedDataPath Build/DerivedData CODE_SIGNING_ALLOWED=NO test
```

Debug 构建的 Bundle ID 是 `com.weslie.echo.dev`，与已安装的 `/Applications/Echo.app`（`com.weslie.echo`）分开保存偏好设置、钥匙串条目与系统权限，可以同时运行而互不干扰。开发版没有输入监控/辅助功能授权时，全局 Fn 听写不会生效，这是预期行为。

打包：`python3 Scripts/package.py --reuse-runtime --build-version <版本号>`（需要先运行 `Scripts/build_ffmpeg.py`）。固定本机签名身份不在仓库内，需要时用 `ECHO_SIGNING_DIR` 指向原机器的 `.signing/` 目录。当前只有本机签名，不是 Developer ID 公证发布。

## SiriGlass 光效调试

菜单「工具 → SiriGlass 光效调试…」（⌥⌘G）、菜单栏图标或「设置 → 听写」打开；`open -a Echo --args -openSiriGlassTuner YES` 启动后直接打开。左侧透明舞台用真实渲染器把光效叠在窗口后面的内容上，可拖框改尺寸、⌘+/⌘− 缩放；除了手柄和控件，按住窗口上任何位置（透明舞台、虚线框里面、右侧的文字和留白）都拖动整个窗口；右侧编辑模糊衰减曲线（单调三次插值，默认 7 点复现原版公式，误差 < 2.5/255）、过渡带、最大模糊半径、辉光半径与强度。「刷新预览」（⌘R）应用到左侧，「提交」（⌘↩）写入共享偏好域 `com.weslie.echo.siriglass` 并发分布式通知，开发版与安装版的听写 HUD 立即生效。删除该偏好域即回到原版：`defaults delete com.weslie.echo.siriglass`。单元测试始终使用原版参数。

## 关键边界

- 全部本地运行：不需要云端 API Key、SSH 或远程训练；VoxCPM2 pending，Haiku 上游未接通。
- 听写不借用剪贴板、不切换输入法、不检索外部输入框结构。
- Breeze 保持原 8bit / 16 码本、原参考与 LoRA、原语速与流式输出；自动测试静音。
- SiriGlass 保留原光效与模糊，不以降低视觉换帧率。
