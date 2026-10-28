# 目录迁移记录（2026-10-27）

原仓库：`~/.codex/.chatgpt-projects/g-p-68a01b08745081918ee4d61e4834217f/VoiceDock`（含 124 个提交 + 233 个未提交/未跟踪文件的脏工作树）。

迁移方式：先 `git clone` 保留完整提交历史（远端改名为 `handoff-source`），再用原仓库**当前工作树**整体替换检出内容，因此所有未提交、未跟踪实现都在；随后按 Apple 工程惯例重排目录。重排本身尚未提交，`git status` 会显示为大量移动与修改。

## 新旧路径对照

| 原路径 | 新路径 |
|---|---|
| `app/project.yml`、`app/VoiceDock.xcodeproj` | `project.yml`、`VoiceDock.xcodeproj`（仓库根） |
| `app/Info.plist`、`app/VoiceDock.entitlements` | `VoiceDock/Support/` |
| `app/Sources/VoiceDock/*.swift` | `VoiceDock/{App,Models,Features/*,HUD,Services/*,DesignSystem,Support}/` |
| `app/Sources/VoiceDock/Views.swift` | `VoiceDock/App/RootView.swift` |
| `app/Sources/VoiceDock/SiriGlass/` | `VoiceDock/HUD/SiriGlass/` |
| `app/Tests/VoiceDockTests/` | `VoiceDockTests/` |
| `engine/` | `Engine/` |
| `sdk/python/` | `SDK/Python/` |
| `contracts/` | `Contracts/` |
| `vendor/` | `Vendor/` |
| `tools/package.py`、`build_ffmpeg.py`、`verify_package.py` | `Scripts/` |
| `tools/SubtitleOCR.swift` | `Helpers/SubtitleOCR/SubtitleOCR.swift` |
| `tools/make-icon.swift`、`assets/AppIcon*` | `Docs/Design/Legacy/`（被新图标取代） |
| `tools/*` 其余 | `Tools/`（平铺，保持脚本间导入不变） |
| `assets/ThirdPartyNotices/` | `Docs/Licenses/ThirdPartyNotices/` |
| `docs/*` | `Docs/{Handoff,Product,Decisions,Engineering/*,Research,Licenses,History}/` |
| `runtime/`（开发数据根） | `DevAssets/`（APFS 克隆，不占额外空间） |
| `outputs/`（QA 证据与构建产物） | `Artifacts/`（证据、夹具、数据集）与 `Build/`（构建产物） |
| `.build/ffmpeg-runtime`、`.build/SubtitleOCR` | `Build/ffmpeg-runtime`、`Build/SubtitleOCR` |

代码中的路径引用已同步改写，清单见 `Meta/path-rewrites.txt`。原生测试改用 `VoiceDockTests/TestPaths.swift` 求仓库根。

`Artifacts/qa/video-studio-bundled-data/`（原生界面渲染测试的夹具数据）中指向旧仓库的绝对路径已改为新位置，`models` 软链改为指向 `DevAssets/models`。原 `outputs/qa/run-held-queue-acceptance` 与 `run-native-audio-acceptance` 两个空文件是开启真实扬声器播放测试的开关，**有意没有复制**，所以这两项默认跳过，测试保持静音；需要时手动创建同名空文件即可开启。

## 行为上的调整

- 新增 `VoiceDock/Services/System/AppPaths.swift`：开发版的诊断日志、听写会话记录与播放日志写入 `DevAssets/`，不再硬编码写进 `~/Library/Application Support/VoiceDock`；打包版行为不变。
- Debug 构建 Bundle ID 改为 `com.weslie.voicedock.dev`，与已安装版分离偏好、钥匙串条目与系统权限。Release 仍为 `com.weslie.voicedock`。
- `Info.plist` 改用构建变量（Bundle ID、版本号、最低系统版本）。
- `Scripts/package.py`：输出到 `Build/`；签名身份目录可用 `VOICEDOCK_SIGNING_DIR` 指定，私钥不进仓库。

## 没有带过来的内容

| 内容 | 原因 |
|---|---|
| `.build/`（2.4 GB DerivedData/QA 构建）、`outputs/DerivedData*`、各类 `*-build/` | 可重建的构建缓存 |
| `engine/.venv`（1.4 GB）、`.python/`、`.cache/`、`__pycache__`、`.pytest_cache` | 依赖与解释器缓存，用 `uv sync --frozen` 重建 |
| `outputs/VoiceDock*.app`（5 个旧构建，各 1.5 GB）、两个 DMG、约 20 个源码快照 zip/tar.gz | 旧版本构建与快照；已安装版仍在 `/Applications/VoiceDock.app`，Git 历史已保留 |
| `outputs/qa/` 中的音频/模型/二进制中间产物（约 44 GB） | 可重建或仅为当次实验产物；文本证据与截图已保留 |
| 交接压缩包（24.8 GB）与 agent 接手包 | 保留在原位置，未复制 |
| `.signing/` | 签名私钥与密码，不进仓库 |
| `:memory:.ses`、`.DS_Store` | 无用文件 |
| 父目录中的 ChronoGlance、dayglance-upstream、teafox、yan-dixi-audio | 与 VoiceDock 无关的其他项目 |

原目录未做任何删除或修改。
