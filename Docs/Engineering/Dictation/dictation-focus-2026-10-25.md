# 2026-10-25 听写无输入事故与验收记录

晚间补充：上午 build `20261025.1` 在实际 Codex 和 QQ 中仍出现零写入。此页保留上午过程，当前修复和验收以 `dictation-recurrence-2026-10-25.md` 为准，不得把下方构建或专项测试通过读作事故已解决。

状态：112 项原生专项、846 项引擎测试通过；Release 构建、固定签名校验及安装完成。2026-10-25 09:42:36 UTC 已核对实际运行进程为 Applications 中的修复版，三项权限与 Fn 监听正常。真实 Codex 写入复测尚待反馈；本文不把代码修改或策略测试当作实机验收通过。

## 已确认的本次故障

2026-10-25 **09:09:01 UTC / Europe/Rome 10:09:01 CET** 开始的真人听写，目标应用标识为 `com.openai.codex`，采集 ID 为 `EE0AB051-13BF-463B-8C51-A99E407E2BAC`。

| 环节 | 本次证据 | 结论 |
|---|---|---|
| 录音 | 135 个 20ms 音频帧，`speech_detected=true`，`capture_failure=none` | 确有音频进入识别 |
| 识别 | `received_partials=14`，最终识别 12 字符 | 识别引擎产出了文字 |
| 收尾 | `release_to_final_ms=365.307`，最大识别更新间隔约 599.511ms | 这轮不是十余秒的模型解码阻塞 |
| 目标焦点 | `focus_query_-25212`，13 次真实恢复查询仍为 `-25212` | `kAXErrorNoValue` 持续存在，未取得可写目标 |
| 写入 | `write_issued=0`，无 tracked revision，`focus_unavailable_after_recovery` | 没有发出文字事件，不能称已输入成功 |
| 结果保留 | `no_text_reason=editor_write_unconfirmed` | 识别结果存在与输入成功是两回事 |

原始诊断在 `~/Library/Application Support/VoiceDock/dictation-status.json`，归档会话在同目录 `dictation-sessions.json`。前者会被下一轮覆盖，交付时应把本次快照保存到 `outputs/qa/dictation-focus-oct25/`。

`-25212` 表示应用没有返回对应属性的值，本身不能证明系统权限失效，也不能证明用户没有点击输入框。此次没有据此重置权限、自动重放历史文字或向后来获得焦点的输入区补打。

## 同时发现的运行版本与兼容性缺口

### 正在运行的程序不是 Applications 安装版

本次进程核对发现，实际运行路径为工作区内旧备份：

`outputs/qa/video-match-v2/previous-installed.app/Contents/MacOS/VoiceDock`

其原生可执行文件 SHA-256 为：

`1829a9269b8ba8c9357d5d386fe3ee77acdb132d1e5f7b073eec78aac6d60886`

审查时 `/Applications/VoiceDock.app/Contents/MacOS/VoiceDock` 的 SHA-256 则为：

`b7a867d9b29412d73520ce11be7311ac4cb175f7e1622f25f9e7d83c84866da7`

因此不能把 Applications 文件已更新当作当前进程已使用该版本。最终安装验收必须同时核对程序路径、进程实际二进制及候选校验值；完成构建和替换后，此处 Applications 的旧校验值仅作为事故前快照保留。

10:40 前再次检查时，用户当前进程已切回 `/Applications/VoiceDock.app`，但其二进制仍是事故前版本。10:41:54 CET 安装本轮修复后，10:42:36 核对到 PID 12741，路径为 `/Applications/VoiceDock.app/Contents/MacOS/VoiceDock`。不是仅凭先前旧备份进程推断这次仍运行备份。

### Codex 使用了改名的 Chromium 框架

目标实际 App 路径是 `/Applications/ChatGPT.app`，其 bundle identifier 为 `com.openai.codex`。框架为：

- 名称：`Codex Framework.framework`
- 框架 bundle identifier：`com.openai.codex.framework`
- 框架版本：`155.0.8059.80`，元数据含 Chromium 源码版本信息

旧代码只检查 `Contents/Frameworks/Electron Framework.framework` 是否存在。这会漏掉此 Codex 安装包，导致其恢复路径不请求 `AXManualAccessibility`；事故日志没有 `bridge_result`，与该路径一致。

已证实的是旧框架识别条件遗漏，以及 app-level 焦点查询持续无值。尚不能仅凭这两项断言桥接启用后一定恢复，也不能把 Codex 当时不返回焦点的内部原因写成已解决；需要本轮真实受限焦点查询和完整写入读回确认。

## 本轮修复范围

### 限定应用的可访问性桥接

`LiveDictation.swift` 的 `DictationAccessibilityBridge` 使用纯元数据策略：

1. 存在标准 `Electron Framework.framework` 时允许启用应用级桥接。
2. 对精确的 `com.openai.codex`，存在 `Codex Framework.framework`，或框架标识为 `com.openai.codex.framework` 时允许启用。
3. 普通原生应用、只有相似名称的未知应用，以及没有对应框架的 Codex 均不启用。

策略不读取编辑器结构，也不把桥接泛化到全部应用；没有使用 `AXEnhancedUserInterface`。对应原生回归覆盖标准 Claude/Electron、改名 Codex、框架再次改名但精确标识保留、普通原生应用及元数据不匹配等情况。

### 两种当前焦点接口的统一解析

`SystemServices.swift` 中的 `DictationFocusLookup` 统一负责获取当前焦点：

1. 先读取原应用的 `AXFocusedUIElement`。
2. 仅在无值、暂时无法完成，或成功但没有有效对象时，尝试系统级当前焦点。
3. 读取系统 `AXFocusedApplication` 并核对它的 PID 与本轮原目标一致。
4. 只读取系统 `AXFocusedUIElement`，随后再次读取系统当前应用并核对同一 PID；应用在两次读取间切换时拒绝结果。
5. 当前元素可以由该宿主的渲染进程提供，仍以原宿主 PID、物理光标交互代次及安全输入状态限制所有权。

初始锁定、恢复、持续焦点检查和已锁定字段的读回都使用同一个解析路径，避免只在首次取得目标时兼容，随后的写入确认又回到旧接口而误判焦点丢失。应用查询和系统查询的返回码、宿主 PID 是否相同、是否使用系统焦点路径均记录为数值诊断。

本轮仍不遍历 children、窗口列表或输入框结构；不使用剪贴板；不在无焦点时盲打；不重放旧会话；不把未获确认的写入记为成功。切换应用、光标代次改变、安全输入、取消或新会话均应使旧异步结果失效。

### 降低识别过程中的状态文件写入频率

`DictationDiagnostics.swift` 合并连续 `recognizing` 数值状态的落盘，固定 200ms 截止时间，持续讲话不会无限推迟写入。开始、阶段变化和终态仍立即落盘；完成、取消、识别错误及采集/连接错误照常归档。

文字 trace 的识别更新、发出、读回确认与失败事件不因数值状态合并而丢失。本项减少状态文件序列化与文件替换频率，不等同于已解决所有高负载识别延迟。

### 识别子进程的有限活动范围

GUI 的交互活动不会覆盖独立 Python 子进程。本轮在完整 ASR 会话外层增加与现有 TTS 相同的 `ProcessActivity`，包括会话取消和异常清理。会话结束即撤销，没有永久保活、常驻最高优先级或额外固定内存。新增测试覆盖正常结束、断连、取消、解码异常、无效请求、任务取消及等待计算资源时取消。该措施防止活跃识别被当作空闲后台活动，但不能证明历史 11 秒慢解码已经消失。

## 额外发现：仍待解决的高负载慢识别

2026-10-25 **08:27:07 UTC / Rome 09:27:07 CET** 的 QQ 会话，采集 ID 为 `D4CD6529-0C07-40A9-B68A-592AD7B2B0A5`：

- 首次识别更新耗时 `11753.968ms`，其中内部最大解码耗时 `11377.125ms`。
- 录到 100 个 20ms 音频帧，最终识别 6 字符，松手至最终结果约 `10128.867ms`。
- 焦点起初为 editable，但最终因 `caret_or_focus_changed` 拒绝写入，`write_issued=0`；不能为补救迟到文字而越过所有权保护。
- 随后两段的内部解码约 264ms，但录音队列等待分别约 10.075s、8.344s，说明前一段长阻塞还影响后续交接。

同一历史时间附近 08:27:06 UTC 的内存记录显示，已加载列表仅含 ASR 与 VAD，进程 resident 约 31MB，footprint 约 2664MB，MLX active 约 2374MB。它不能代替完整内存状态，也不能用 resident 单值判断模型权重大小。模型被压缩/换出后重新调入是需要测量的解释之一，**页换入尚为推断，没有实测证明，也未作为已修复项目**。

本轮审查没有发现新的崩溃报告；这只描述检索结果，不是永不崩溃的保证。高负载解码与队列延迟需要另有对照数据，不能因本次焦点恢复修复而一并标记通过。

## 验收记录：交付前填写

| 项目 | 当前状态 | 需要保留的证据 |
|---|---|---|
| 纯桥接识别策略 | 源码提取执行的 7 项断言通过；112 项原生专项全部通过 | 标准 Electron、Codex 改名/精确标识、普通原生应用拒绝 |
| 焦点双路径回归 | 5 项新增原生测试通过，包含在 112 项专项内 | 主路径成功、系统备用成功、两次宿主 PID 不同拒绝、无值/错误保留；现有专项覆盖所有权和取消 |
| 持续写入与读回 | 待填写 | 恢复后多次更新、末句完整确认、无重复、错误所有权不重试 |
| 状态文件合并回归 | 5 项新增原生测试通过，包含在 112 项专项内 | 连续更新按固定窗口合并，终态即时且不被延迟快照覆盖，trace 完整 |
| 原生测试 | 112 项专项全部通过；全量记录待填写 | Xcode 日志、完整执行与跳过数、失败原因及复测 |
| 引擎回归 | 846 通过，0 失败 | `engine-tests.log`；1 条 Starlette 依赖弃用警告 |
| Release 构建与签名 | 已通过 | `release-build.log`、`candidate-manifest.json`；固定签名要求与旧版相同，deep/strict 校验通过 |
| 安装与进程路径 | 已通过 | `installed-manifest.json`；PID 12741，Applications 路径，build `20261025.1` |
| 已有授权与音色保护 | 已通过 | 设置显示麦克风、输入监控、辅助功能已授权，热键监听启动；`voices-before.json` 与 `voices-after.json` 完全相同 |
| Codex 真实听写 | 待填写 | 麦克风帧、识别稿、bridge/focus 解析结果、发出与读回逐项对齐，不操纵第三方输入框结构 |
| 高频按住/松手与其他应用 | 待填写 | 多轮按顺序完整出现，取消及焦点切换无误写，Siri 光效原有视觉保持 |
| 11 秒解码/队列压力问题 | 未解决 | 空闲与压力对照、首次/后续延迟、内存压力与页调入/驻留变化的同一时间轴证据 |

本次计划集中保存证据于 `outputs/qa/dictation-focus-oct25/`。在构建、安装或真实复测完成后补充具体文件名、时间、进程与结果；此表中的“待填写”不得仅凭源代码存在改为通过。

安装版原生二进制 SHA-256：`694e5df795f98eac88b85de4a9aaab4378c5186b4aee8381149df5c9d7e9a889`。除原生程序和包版本外，嵌入引擎仅替换 `asr.py`，未改变 TTS、音色权重或 SiriGlass 资源。旧安装包保存在本次 QA 目录，可恢复。
