# Echo 文档

项目在 2026-12-11 从 VoiceDock 改名为 Echo。下面带日期的历史文档保留当时的名字，其中的 VoiceDock 就是现在的 Echo；新旧名字对照见 [Handoff/PROGRESS-2026-12-11.md](Handoff/PROGRESS-2026-12-11.md)。

**交接入口**　先读[项目与数据边界](Handoff/HANDOFF-2026-11-11.md)，再看[改名后的命令](Handoff/PROGRESS-2026-12-11.md)。Breeze 研究、音色个案和可用工具见 [2026-12-12 归档交接](Handoff/PROGRESS-2026-12-12.md)。

先读 **[Handoff/HANDOFF.md](Handoff/HANDOFF.md)**（截至 2026-10-27 的进度总报告），再读 **[Handoff/PROJECT-REPORT-2026-10-27.md](Handoff/PROJECT-REPORT-2026-10-27.md)**（目录整理、图标与 UI 重构），以及 **[Handoff/PROGRESS-2026-10-28.md](Handoff/PROGRESS-2026-10-28.md)**（数据迁移、安装、Breeze 供音与听写收尾，以及仍未解决的问题）。之后的进度按日期见 Handoff/PROGRESS-2026-11-02.md、[Handoff/PROGRESS-2026-11-03.md](Handoff/PROGRESS-2026-11-03.md)（高级试听逐句播放）。历史文档按日期阅读，不要把旧的"已完成"当作最新结论。

| 目录 | 内容 |
|---|---|
| [Archive/Breeze/](Archive/Breeze/README.md) | 9 篇主题交接、[原脚本去向](Archive/Breeze/INDEX.md)、研究源码压缩包和独立恢复步骤 |
| `Handoff/` | 交接总报告、接手提示词、交接包 START-HERE、[新旧路径对照](Handoff/MIGRATION.md)；`Meta/` 为 Git 脏工作树状态、tracked diff、安装基线与交接清单；`Scripts/` 为交接包的校验/恢复/静音合成脚本（按交接包目录布局编写，仅供参考） |
| `Product/` | 原始产品规格、功能状态台账、验收与验证记录、UI 验收与系统风格重构记录 |
| `Decisions/` | 架构决策记录 ADR-0001 至 ADR-0007 |
| `Engineering/Dictation/` | Fn 听写：复发问题、焦点恢复、写入确认、连续出字延迟、赘词清理 |
| `Engineering/Speech/` | TTS 模型选型、朗读稳定性、语义韵律、流式验收、Breeze 性能 |
| `Engineering/Studio/` | 视频工作室、时间线、审核跟随、导入性能 |
| `Engineering/Platform/` | 崩溃稳定性、依赖清单、模型修订 |
| `Research/` | 早期 ASR/TTS 研究代码与微调笔记 |
| `Licenses/` | 第三方许可证、FFmpeg 源码包（LGPL 合规所需）、ThirdPartyNotices（打包时复制进 App） |
| `Design/` | 图标源文件；`Legacy/` 为旧版青绿色图标 |
| `History/` | 旧版 README、旧交接文档 |

## 证据路径

历史文档中的 `outputs/qa/…` 证据已按原相对路径复制到本机的 `Artifacts/qa/…`（只保留 JSON/日志/文本与截图，以及测试夹具音频、当前训练集、宽候选）。完整原始证据（音频、二进制、旧构建）仍在原仓库 `outputs/` 与 24.8 GB 交接压缩包中，没有被删除。
