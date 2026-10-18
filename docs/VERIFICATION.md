# 验证记录

Apple M4、32 GiB、macOS 27.0.1、Xcode 27.0；2026-10-18。有效范围为全本地部署。

| 检查 | 已有证据 |
|---|---|
| Python 回归 | `outputs/python-tests-local.log`：220 项通过；覆盖协议、鉴权、切句、真实 Opus 编解码、波形窗口和保持音高的语速调整。模型替身仅用于协议边界。 |
| Swift 回归 | `outputs/swift-tests-native-redesign.log`：2 项 XCTest 通过，含 200 条共享切句用例。 |
| 原生编译 | `outputs/build-native-redesign.log`；最终包构建另见 `outputs/release-build.log`。 |
| 全新 UI 实机交互 | 侧栏切换、搜索、独立设置窗口、项目选择、时间线/审听、检查器、方向键与回车编辑、采样级初值与保存、真实本地合成、停止播放、文字对话、回复播放与正常结束均已实际操作。修复首次编辑初值、检查器实时刷新和取消后旧连接报错。深浅色/最终包验收持续记录于 `docs/UI-ACCEPTANCE.md`。 |
| 完全离线对话 | `outputs/qa/offline-acceptance-cached.log`：真实 Qwen3 4B 十轮，保留“小林”记忆，产生真实克隆音频，Python socket 审计禁止外网。预热文字到 PCM 首包约 0.68–0.8 秒，未包含完整 ASR 和扬声器。 |
| 长语音与自动打断 | `outputs/qa/offline-speech-acceptance.log`：约 81 秒连续输入、多段提交；修复线程清理后的 `outputs/qa/offline-barge-in.log` 打断约 724 ms，无 MLX 跨线程销毁警告。 |
| ASR 缓存 | `outputs/qa/streaming-backend-probe.log`：缓存后更新约 101–424 ms；声学窗口重编码与解码前缀复用，不宣称编码器全量增量。 |
| 三个 TTS 档位 | `outputs/qa/model-profiles.json`：0.6B 8bit、0.6B 4bit、1.7B 8bit 全部真实推理；1.7B 当前不达实时，其他档位 RTF 仍高于 0.5 目标。 |
| 十句音色评估 | `outputs/qa/voice-evaluation-ten.log`：十句中英混说测试 CER 0，平均 CAM++ 相似度约 0.610；仅系统参考录音测试，不能推算真实用户/影视音色质量。 |
| 原生实际出声 | `outputs/qa/native-playback-metrics.json`、`native-playback-warm.json`：音频播放回调确认实际播放；冷启动约 9.78 秒，并行打包负载下预热约 2.63 秒，不能当作完整 1.8 秒通过。 |
| 三小时时间线后端 | `outputs/qa/timeline-benchmark.json`：合成 3 小时、210 个窗口，中位 5 ms、P95 约 9.3 ms；不是原生 60fps 证据。 |
| 重叠模型 | `outputs/qa/overlap-model.log`：公开 ONNX 权重 hash 核验、单人声音重叠比 0；多人准确率待验证。 |
| 媒体打包 | 自行编译 FFmpeg 8.0.1，禁用 GPL/nonfree/网络/自动外部依赖；包含源码与构建配置，加入 libopus；内置 Python 已验证导入 mlx_lm 与 mlx_qwen3_asr。 |

## 仍未通过的边界

系统权限未授权，不能宣称已通过全局上屏、真实麦克风或回声消除验收。RTF≤0.5、ASR 首字≤700ms、热键 HUD≤80ms、尾部≤600ms、完整实际出声≤1.8 秒与长时间线 60fps 保持开放。机器人硬件、全新系统安装、本人录音基线、声纹标注集和 Developer ID 公证也尚未完成。

本地部署无需 Claude 凭据或远程 CUDA 主机，相关要求已删除。
