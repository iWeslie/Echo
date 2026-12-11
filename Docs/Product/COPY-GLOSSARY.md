# Echo 界面文案：写作规则和术语表

界面上的每一句话都按这份文档写。新增或修改文案前先查术语表；表里没有的概念，先在这里定一个词，再用到界面上。

界面有简体中文和英文两种语言。中文是源语言，写在代码里；英文是 `Echo/Resources/Localizable.xcstrings` 里的翻译，按本文末尾的「English」一节写。

## 写作规则

1. 一个概念只用一个词，全 App 一致，以术语表为准。
2. 按钮用动词，两到四个字。会打开新窗口或还需要输入的，末尾加「…」。
3. 说明文字只写一句，说清结果，不解释实现。
4. 主界面不出现模型代号和工程指标，它们只出现在「设置 > 模型」和实验室。例外：朗读页的「千问」「Breeze」两个名字必须显示。
5. 错误提示写清两件事：发生了什么，可以怎么做。
6. 称呼用「你」，不用感叹号，不写宣传语。
7. 中文与英文、数字之间留一个空格，标点用全角。
8. 涉及第三方素材用途和隐私的提示只润色，不改变含义。

## 术语表

| 不再混用的叫法 | 统一为 | 说明 |
| --- | --- | --- |
| VoiceDock、Voice Dock | Echo | |
| 本机、本地 | 这台 Mac | 「本地模型」作为固定说法保留 |
| 上屏、写入 | 输入 | 指把听写结果放进当前 App 的输入位置 |
| 目标种子、种子片段、参考声音 | 目标声音 | 工作室里，时间线上选出的那个人的声音 |
| 参考语气、参考、参考片段 | 参考录音 | 创建音色时用的那段录音 |
| 审听、审核 | 核对 | 工作室里，人工确认片段的文字和归属 |
| 试听（页面名） | 朗读 | 「试听」只表示播放一段声音 |
| Qwen（朗读方式） | 千问 | 副标签「标准」 |
| Breeze（朗读方式） | Breeze | 副标签「表现力」 |
| 适配器、LoRA | 微调 | |
| 首包延迟 | 开始出声用时 | 旧叫法只留在悬停说明里 |
| 实时系数 | 生成速度 | 旧叫法只留在悬停说明里 |
| 看板 | 性能 | |
| 复制 | 拷贝 | 与 macOS 简体中文一致 |
| 引擎、本地引擎 | 语音引擎 | |
| 热键、全局热键 | 快捷键 | |

听感复核里的三个动作固定叫「标记」「喜欢」「剔除」，撤销剔除叫「取消剔除」。

## 语气样例

| 位置 | 以前 | 现在 |
| --- | --- | --- |
| 设置侧栏脚注 | 所有处理均在本机完成 | 一切都在这台 Mac 上完成 |
| 快捷键说明 | Fn 按下开始收音，松开立即停止；已收到的音频会继续处理。 | 按住说话，松开结束。 |
| 纠错说明 | 结合后文修正近音错字与英文拼写。系统繁忙或内存不足时自动暂缓，优先保证实时出字。需要已下载的本地语言模型。 | 根据上下文修正同音字和英文拼写。Mac 繁忙时会自动跳过。 |
| 音色库空状态 | 使用清晰录音和对应文字创建音色，短句也可以。 | 录一段话，或导入一段清晰的录音，就能创建音色。 |
| 错误提示 | 监听创建失败，请核对当前安装版权限 | 无法监听快捷键。请在系统设置里检查输入监控权限。 |

## 不在这份规则范围内的文字

日志、调试导出内容、测试样例句、设置迁移代码、热词表，以及 `Assets/` 里的任何内容。

## 代码里怎么写

- SwiftUI 视图里的字面量（`Text("…")`、`Button("…")`、`Label("…", …)` 等）本身就是可本地化的写法，不用另外处理。
- 视图以外拼出来给人看的字符串，用 `String(localized: "…")`。
- 枚举的内部标识用稳定的英文，显示名称另外给一个 `title`，不要把中文写进 `rawValue`。
- 程序逻辑不比较显示文字。需要判断状态时用枚举或布尔值。

## English

The English interface is a translation of the Chinese one, kept in `Echo/Resources/Localizable.xcstrings`. It follows the way macOS itself is written.

### Rules

1. One word per concept, everywhere. Use the term table below; add a row before using a new term.
2. Title-style capitals for buttons, menu items, window and section titles, tabs, picker options and column headers (“Create Voice…”, “Open System Settings…”). Sentence-style capitals for everything that is a sentence or a description, and for checkbox and field labels that read as a phrase.
3. Buttons and menu items are verbs or verb phrases, one to three words. End with “…” (one character) when another window opens or more input is needed.
4. Descriptions are one sentence that states the result. No implementation detail, no marketing, no exclamation marks.
5. Address the person as “you”. Do not use “please” unless something went wrong and you are asking for an action; even then, prefer a plain instruction (“Check Input Monitoring in System Settings.”).
6. Errors say what happened and what to do next, in that order.
7. Use contractions (“can’t”, “isn’t”, “hasn’t”) with a curly apostrophe, curly quotes “ ” around interface names, and “>” between steps of a path (“Settings > Models”).
8. Model code names and engineering measurements stay in Settings > Models and the Lab, as in Chinese. “Qwen” and “Breeze” are product names and are always shown.
9. Numbers and units: a space before the unit (“1.8 s”, “20 MB”, “500 ms”); spell out “seconds” and “minutes” inside sentences. Use English punctuation, with no space before a colon.
10. Privacy and third-party-material notices keep exactly the meaning of the Chinese text.
11. Keep every format specifier of the key (`%@`, `%lld`, `%.1f`…). When the English word order differs, number them (`%1$@`, `%2$lld`).

### Terms

| Chinese | English | Notes |
| --- | --- | --- |
| 这台 Mac | this Mac | “on this Mac”, never “locally” or “on-device” |
| 听写 | Dictation | page and feature; verb “dictate” |
| 朗读 | Read Aloud | page; as a verb “read aloud” |
| 对话 | Conversation | page and feature |
| 音色 | voice | 音色库 is “Voices” |
| 工作室 | Studio | |
| 实验室 | Lab | |
| 听感复核 | Listening Review | one run is “a review” |
| 性能 | Performance | |
| 光效 | glow | 光效调试 is “Glow Tuner”, 听写光效 is “Dictation Glow” |
| 输入（听写结果） | insert | “Insert text at the cursor”; 输入方式 is “Insertion Method” |
| 输入框 | text field | |
| 目标声音 | target voice | |
| 参考录音 | reference recording | |
| 核对 | verify | Studio: confirming a clip’s text and speaker. 待核对 is “To Verify” |
| 试听 | listen | playing a sound to judge it. 预览 (pictures, glow) is “preview” |
| 千问 | Qwen | sublabel “Standard” |
| Breeze | Breeze | sublabel “Expressive” |
| 微调 | fine-tune | noun: “a fine-tune”, “Use Fine-Tune” |
| 开始出声用时 | Time to First Sound | hover term 首包延迟: “first-packet latency” |
| 生成速度 | Generation Speed | hover term 实时系数: “real-time factor (RTF)” |
| 拷贝 | Copy | |
| 语音引擎 | speech engine | |
| 快捷键 | shortcut | |
| 标记 / 喜欢 / 剔除 / 取消剔除 | Flag / Like / Discard / Undo Discard | Listening Review actions |
| 接受 / 拒绝 | Accept / Reject | Studio clips |
| 排除 | leave out, left out | a clip kept from the training set |
| 素材 | media | 导入素材 is “Import Media” |
| 片段 | clip | |
| 选片 | Select Clips | the Studio step |
| 系列 / 集 | series / episode | |
| 项目 | project | |
| 选区 | selection | on the timeline |
| 入点 / 出点 | In point / Out point | |
| 转写 | transcript | the act is “transcribe” |
| 字幕 / 画面字幕 | subtitles / on-screen subtitles | |
| 人声分离 | vocal separation | |
| 说话人 / 说话人分离 | speaker / speaker separation | |
| 重叠说话 | overlapping speech | |
| 声纹 | voiceprint | |
| 语气词 | filler words | in Breeze: “fillers” |
| 声音动作 | vocal sounds | laughs, sighs and the like |
| 热词 | custom words | |
| 纠错 | correction | 上下文纠错 is “Contextual Correction” |
| 收尾方式 | Finishing | 快速完成 “Quick Finish”, 完整复核 “Full Review Pass” |
| 模型档位 | model preset | 低内存 / 标准 / 高质量: Low Memory / Standard / High Quality |
| 加载 / 卸载（模型） | Load / Unload | |
| 下载 / 未下载 / 已下载 | Download / Not Downloaded / Downloaded | |
| 已就绪 | Ready | |
| 检查器 | inspector | |
| 调试模式 | Debug Mode | |
| 诊断 / 自检 | diagnostics / self-check | |
| 机器人桥接 | Robot Bridge | |
| 安全输入 | secure input | |
| 输入监控 / 辅助功能 / 麦克风 | Input Monitoring / Accessibility / Microphone | the System Settings names |
| 系统设置 / 访达 | System Settings / Finder | |
| 登录时打开 | Open at Login | |
| 首次引导 | Welcome Guide | |
| 浮动听写条 | floating dictation bar | |
| Fn / 地球键 | Fn / Globe key | |
| 种子 | seed | |
| 随机性 / 重复抑制 / 表达强度 / 变化程度 | Randomness / Repetition Control / Expression Strength / Variation | |
| 克隆 / 设计声音 | Clone / Design a Voice | |
| 第三方素材 | third-party material | |
| 中文字错误率 / 英文词错误率 | Chinese character error rate (CER) / English word error rate (WER) | hover terms |
| 中文错字率 / 英文错词率 | Chinese Error Rate / English Error Rate | plain names |

### Sample tone

| Place | Chinese | English |
| --- | --- | --- |
| Settings sidebar footnote | 一切都在这台 Mac 上完成 | Everything happens on this Mac |
| Shortcut description | 按住说话，松开结束。 | Hold to talk, release to finish. |
| Correction description | 根据上下文修正同音字和英文拼写。Mac 繁忙时会自动跳过。 | Fixes homophones and English spelling from context. Skipped when your Mac is busy. |
| Empty voice library | 录一段话，或导入一段清晰的录音，就能创建音色。 | Record yourself, or import a clear recording, to create a voice. |
| Error | 无法监听快捷键。请在系统设置里检查输入监控权限。 | Echo can’t listen for the shortcut. Check Input Monitoring in System Settings. |
