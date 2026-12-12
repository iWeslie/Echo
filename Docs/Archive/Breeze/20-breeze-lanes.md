# Breeze 多句生成与逐句播放

[归档入口](README.md) · 代码基线 `1d706ce` · 排查首句慢、句中断音、句序错乱时先读这篇。

## 先确定在哪一层等

1. [server.py](../../../Engine/echo/server.py) 的 `/v1/tts/stream` 接受文本流。全文随 `final: true` 抵达时可发出 `segment_plan`。这只说明句数已知。
2. 查 `playback_plan` 和本次参数。Breeze 开启配对、首组尚有后文、速度为 1、没有引导指令、非 design 模式时才可能进入连续多路。按需对照 `ECHO_BREEZE_PAIR`、`ECHO_BREEZE_LANES` 和 `ECHO_BREEZE_LANE_COUNT`。最后一项在代码里限于 1 至 3 路。其他请求可能走固定双句或单句，先看实际事件再解释计时。
3. [BreezePair.generate_stream](../../../Engine/echo/breeze_pair.py) 通过 `Models.synthesize_stream` 进入。空位接下一句，没新文字时继续生成在手的句子。各路保留独立上下文、采样与解码状态。`_SequencedOutput` 按原句序交付。后句积压达到约 12 秒时限制继续补句，已在计算的句子仍可增加积压。
4. 原生端 [AppState.synthesizeBySentence](../../../Echo/App/AppState.swift) 调用 [SentencePCMGate](../../../Echo/Services/Audio/BufferedSpeech.swift)。收到匹配的 `segment_done`、下一条 `segment` 或最后的 `done` 就封闭当前句。忽略迟到且索引不符的完成事件，空句不入队。双句路径可能晚报完成，只等 `segment_done` 会拖住前一句。
5. [AudioPlayback](../../../Echo/Services/System/SystemServices.swift) 将收齐的每一句一次排入播放器。队列空了但还有未生成的句子，记录句间等待。引擎仍在分包，Breeze 朗读界面按句释放。千问和对话要另查各自的播放入口。

## 当时为何做了三轮不同的选择

| 验证记录 | 观察 | 留给后续的判断 |
|---|---|---|
| [10 月 26 日，空闲窗口与实际供音](../../Engineering/Speech/breeze-performance-2026-10-26.md) | 早期四句候选的实时系数约 0.931，原生队列却累计断供 9.10 秒，单次最长 1.09 秒 | 这版固定批处理没有通过。后句先算完也不能越过当前句播放。 |
| [10 月 28 日，连续补句](../../Handoff/PROGRESS-2026-10-28.md) | 当轮每秒输入 20 字，保留识别并注入 300 毫秒界面阻塞。三路并预热形状后，r6 的 5 次、r7 的 2 次在原生静音队列上均未测到缺口 | 支持保留连续补句和预热。覆盖范围限于当时的输入速率和机器负载。 |
| [11 月 3 日，逐句播放](../../Handoff/PROGRESS-2026-11-03.md) | 同一份 long 到包时间线，11 句共 61 秒。旧策略模拟句内卡顿 19 次共 4.1 秒。按句释放后为 0 次，模拟首声从 4.0 秒变成 13.4 秒 | 取舍是减少句内中断，代价是长首句等待。改成一路虽让模拟首声到 8.9 秒，句间累计等待却达 27.7 秒。 |

实时系数按生成耗时除以生成音频时长计算。分别写出冷准备、首包、首句收齐、首次入队、首个渲染回调、句内缺口和句间等待。模拟首声只来自时间线，实际声学起声没有在这些静音实验中测量。

## 原脚本怎么用

第一项的两个早期原型已归档，其余验收工具留在主树。

- `Tools/breeze_sentence_pair_probe.py` 和 `Tools/breeze_sentence_batch.py` 研究独立句子共享权重读取。先读两路的随机状态、填充与输出排序，再看当前 `breeze_pair.py`。不要直接用旧脚本里的类覆盖现有实现。
- `Tools/breeze_pair_supply.py` 对照固定双句与逐句输出。`Tools/breeze_lane_identity.py` 对照连续补句的声学码和取消恢复，`--cps 20 0` 对应渐进送入和一次给齐，`--cancel-after` 增加中途取消。依赖隔离环境的模型与有效音色。
- `Tools/breeze_sentence_playback_sim.py` 从 `qwen_stream_bench.py` 导入临时引擎与预设。输出每组的 `*.timeline.json` 和 `summary.json`。先比到包时间线，再看客户端渲染记录。
- `Tools/breeze_socket_performance.py` 默认借用安装包资源，`--source` 切到源码引擎。显式继承隔离的 `ECHO_DATA`，传入自己的 `--voice-id`。只有提供对应的静音原生测试程序并获得原生输出时，才报告播放器测量。单独的 socket 时间线只能描述接收端。

## 何时值得重开

若首句慢，先以相同输入和种子对比首句优先、随后补路的策略。若句序错乱，先在 `Engine/tests/test_breeze_lanes.py` 与 `EchoTests/BufferedSpeechTests.swift` 加入后句早到、空句、晚到的完成事件、取消后立即重试四种顺序，再接真实模型。真实实验先按[归档入口](README.md)准备隔离目录，每次只跑一项。

在分批送字与全文输入两组中都核对每句全部 16 个码本、音色、语速和导出总样本数。保留相同的预热预算和参考音频，同时记录首句与全段的等待分布。若只见首包缩短，或延迟转移到下一句，保留为实验。
