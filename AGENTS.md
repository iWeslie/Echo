# Echo — 给 AI 助手的入口

先读 **[Docs/Handoff/HANDOFF-2026-11-11.md](Docs/Handoff/HANDOFF-2026-11-11.md)**：它说明项目是什么、目录和数据怎么分、用户定下的硬性规矩、常用命令、当前状态和未解决问题。

项目在 2026-12-11 从 VoiceDock 改名为 Echo。交接文档和带日期的历史记录保留旧名字；新旧名字对照、改名后的命令和设置迁移方式见 **[Docs/Handoff/PROGRESS-2026-12-11.md](Docs/Handoff/PROGRESS-2026-12-11.md)** 的「改名为 Echo」一节，命令以那里为准。

涉及 Breeze、语音合成实验、旧音色脚本，先读 [2026-12-12 归档交接](Docs/Handoff/PROGRESS-2026-12-12.md) 和 [Breeze 研究索引](Docs/Archive/Breeze/README.md)。按旧文件名查去向，先看当前引擎和测试。不要导入归档脚本或整包解压回 `Tools/`。

最要紧的几条（全文见交接文档第 3 节）：
- 日常使用 `/Applications/Echo.app` 和仓库的 `Assets/`。需要实验时才准备隔离数据；源码引擎和 Xcode Debug 默认用 `Build/TestData/`。实验、训练与测试合成均在隔离目录运行，工具默认使用隔离目录。`.signing/` 不读不改。
- 所有测试静音；不用剪贴板；不索要云凭据或 API Key。
- 每次改动只跑和它相关的测试（`--only EchoTests/类名`），如实写明跑了哪些、全量没有跑。全量回归在积累了几项功能之后跑一次，尽量挑电脑空闲的时候（Weslie 2026-12-11 定）。
- 删除只移到 `~/.Trash`；提交前先问用户，按主题分次提交，不 push。
- 新版通过验证后直接替换并打开 `/Applications/Echo.app`。只在 Applications 保留这一份正式安装版，旧版和额外的完整打包副本移到 `~/.Trash`。
- 不降低 Breeze 精度、码本、音色或语速来换指标；如实报告做了什么、验证了什么、还缺什么。
- 和用户用中文沟通。
