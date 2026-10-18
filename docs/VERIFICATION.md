# 验证记录

运行机器：Apple M4、32GiB，macOS 27.0.1、Xcode 27.0。日期：2026-10-18。

## 已执行

| 检查 | 结果与证据 |
|---|---|
| 原生编译 | Debug 与 Release 编译成功；`outputs/build.log`、`outputs/release-build.log` |
| Python | 217 项测试通过，包含 200 条共用切句用例、稳定前缀、HTTP 鉴权、WebSocket 事件 Schema、PCM 格式、多句合成回归、ZIP 路径穿越、SSH 注入拒绝、独立机器人鉴权；`outputs/python-tests.log` |
| Swift | 两项 XCTest 通过，其中一项逐字符执行同一份 200 条切句用例；`outputs/swift-tests.log` |
| 原生启动 | 实际打开 App，检查到七项侧栏、本地引擎在线、听写空状态和工作室页面；使用原生 UI 自动化读取窗口并截图；从最终包的音色库进入试听，实际完成两句合成及本机播放，WAV 导出按钮可用 |
| 真实识别 | 0.6B 与 1.7B 均成功识别同一参考录音，加入 VoiceDock 热词后正确识别该名称；`outputs/qa/asr-standard.log` |
| 真实克隆 | Qwen3-TTS Base 8bit 基于参考音频生成语音；回转写与目标句基本一致；`outputs/qa/qwen-clone.wav` |
| SDK 回环 | stream_say 输出可解码的 PCM/WAV，确认第二句不丢失；listen 得到真实 ASR final；`outputs/qa/sdk-trial-*.wav`、`outputs/qa/benchmark.json` |
| 工作室 | 三段系统参考语音通过 S1–S10 的干净素材路径，检出三条候选，完成 CAM++ 聚类、转写与词级对齐；创建 L1 音色，导出 2 条训练 + 1 条验证 JSONL |
| 人声分离 | Mel-Band RoFormer 实际分离 5.22 秒合成测试混音，输出人声与伴奏；`outputs/qa/separated/`、`outputs/qa/separation.log`。这不代表已验证长篇影视分离质量与速度 |
| 音色评估 | 两条中文测试句回转写 CER 为 0，CAM++ 平均相似度约 0.519。仅是两条测试句的结果，不能推算通用音色质量；`runtime/voices/*/evaluations/*/report.json` |
| 包装 | 内置 Python 3.12、site-packages、ffmpeg/ffprobe 及 18 个相关 Mach-O 文件；ad-hoc 嵌套签名校验；开发 DMG |

## 性能边界

首包、实时系数受冷启动、内部生成块、GPU 负载影响。不同批次预热 TTS 首包约 0.22–1.19 秒，默认 0.48 秒内部生成块的较空闲批次约 0.39 秒、RTF 约 0.67–0.70；较高负载批次退化到约 0.51–1.19 秒、RTF 约 0.84–1.72（这些批次同时存在打包/构建负载，不能作为空闲性能）。冷启动首包约 7–31 秒。

同一段 5.22 秒英语参考音频，预热 0.6B 完整解码约 506ms，标准 1.7B 约 1402ms。这是整段解码耗时，不是实时首字延迟。

目标 600ms 首包在部分空闲预热测量中达到；RTF ≤0.5、ASR 首字 ≤700ms、热键 HUD ≤80ms、尾部 ≤600ms、完整对话 ≤1.8s、长时间线 60fps 均不能宣称验收通过。基准原始数据保留，不用推算数据替代实测。

## 未执行

系统权限的最终授权、备忘录/微信/浏览器/终端等上屏矩阵；用户自测集；真实 Claude 请求；机器人硬件；CUDA 微调；全新系统安装；Developer ID 签名与公证。
