# VoiceDock — 给 AI 助手的入口

先读 **[Docs/Handoff/HANDOFF-2026-11-11.md](Docs/Handoff/HANDOFF-2026-11-11.md)**：它说明项目是什么、目录和数据怎么分、用户定下的硬性规矩、常用命令、当前状态和未解决问题。

最要紧的几条（全文见交接文档第 3 节）：
- 实验、训练、合成只在 `DevAssets/` 上做（`VOICEDOCK_DATA=<仓库>/DevAssets`）；`Assets/` 是用户正在用的正式数据，`.signing/` 不读不改。
- 所有测试静音；不用剪贴板；不索要云凭据或 API Key。
- 删除只移到 `~/.Trash`；提交前先问用户，按主题分次提交，不 push。
- 新版通过验证后直接替换并打开 `/Applications/VoiceDock.app`。只在 Applications 保留这一份正式安装版，旧版和额外的完整打包副本移到 `~/.Trash`。
- 不降低 Breeze 精度、码本、音色或语速来换指标；如实报告做了什么、验证了什么、还缺什么。
- 和用户用中文沟通。
