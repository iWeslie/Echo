<p align="center"><img src="Docs/Showcase/icon.png" width="198" alt="Echo 彩色声波图标"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>为 Apple 芯片 Mac 打造的本地听写工具</strong><br>
  按住地球键（Fn）说话，文字出现在光标处。松开就结束。
</p>
<p align="center">
  <a href="#setup">开始使用</a> · <a href="Docs/Dictation.zh-CN.md">听写指南</a> · <a href="#benchmarks">识别耗时</a> · <a href="#privacy">隐私</a> · <a href="Docs/BUILDING.md">从源码构建</a><br>
  <sub>macOS 27 或更高版本 · Apple 芯片 · 开发者预览版</sub>
</p>

<p align="center"><sub>
  <a href="README.md">English</a> · <strong>简体中文</strong> · <a href="Docs/Translations/README.ja.md">日本語</a> · <a href="Docs/Translations/README.it.md">Italiano</a> · <a href="Docs/Translations/README.ko.md">한국어</a> · <a href="Docs/Translations/README.de.md">Deutsch</a> · <a href="Docs/Translations/README.es.md">Español</a> · <a href="Docs/Translations/README.fr.md">Français</a> · <a href="Docs/Translations/README.pt-BR.md">Português (BR)</a><br>
  <a href="Docs/Translations/README.nl.md">Nederlands</a> · <a href="Docs/Translations/README.pl.md">Polski</a> · <a href="Docs/Translations/README.tr.md">Türkçe</a> · <a href="Docs/Translations/README.uk.md">Українська</a> · <a href="Docs/Translations/README.ru.md">Русский</a> · <a href="Docs/Translations/README.ar.md">العربية</a> · <a href="Docs/Translations/README.hi.md">हिन्दी</a> · <a href="Docs/Translations/README.id.md">Bahasa Indonesia</a> · <a href="Docs/Translations/README.vi.md">Tiếng Việt</a> · <a href="Docs/Translations/README.th.md">ไทย</a>
</sub></p>

[![地球键亮起，句子出现在 Echo 波形上方](Docs/Showcase/dictation.zh-CN.gif)](Docs/Showcase/tour.zh-CN.mp4)

<p align="center">
  <a href="Docs/Showcase/tour.zh-CN.mp4">▶ 观看 19 秒界面演示</a> · <a href="Docs/Showcase/echo.gif">Echo 动效</a><br>
  <sub>动效由 Echo 的 Metal 渲染器根据模拟音量生成。界面和视频中的记录均为虚构示例。</sub>
</p>

## 在你常用的应用里直接说

**模型下载好，断网也能听写。** 识别在 Mac 上完成，无需注册 Echo 账号、配置云端 API 密钥或订阅服务。

点进聊天框、备忘录或邮件，按住**地球键**说话，松手就结束。在兼容的 macOS 输入框里，Echo 会直接把文字写到光标处，不占用剪贴板。

![输入场景示意，邮件草稿里写了剪辑意见，聊天框里正在回复朋友](Docs/Showcase/in-apps.zh-CN.png)

*上图为邮件和聊天输入示意。下方截图来自 Echo 的原生界面，使用虚构记录，展示时另加了窗口外框。*

### 找回刚才说过的话

回完消息，想再看一眼早上记下的录音安排？开启听写历史后，打开「听写」，按应用和时间找到那条关于西码头的备忘录。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/history-dark.zh-CN.png">
  <img src="Docs/Showcase/history-light.zh-CN.png" alt="中文听写历史，左侧列出备忘录、邮件和聊天记录，右侧打开了约在西码头录音的备忘录" width="100%">
</picture>

部分自定义编辑器可能阻止写入。遇到文字没有出现在光标处的情况，可回到「听写」页查看未写入提示。请避开密码等安全输入框。

<a name="setup"></a>

## 从第一次打开到写出第一句

**开发者预览版，目前仅提供源码。** 克隆仓库后按[构建指南](Docs/BUILDING.md)打包。本地测试包使用临时签名，尚未通过 Apple 公证。

```sh
git clone https://github.com/iWeslie/Echo.git
```

> 安装包发布后，从 [Releases](https://github.com/iWeslie/Echo/releases) 下载适用于 Apple 芯片的磁盘映像，将 Echo 拖进「应用程序」后打开。应用已内置语音引擎和 Python 运行时，无需另装 Xcode、Homebrew 或 Python。

1. **下载两项模型。** 听写先装「语音识别」和「语音活动检测」。按默认 Qwen3 ASR 配置估算，合计约 2.5 GB。首次下载需要联网。
2. **授权。** 在 macOS「隐私与安全性」里开启麦克风、输入监控和辅助功能，分别用于收音、检测地球键和写入文字。
3. **选好语言。** 界面默认英语，在 Settings → General 中选择简体中文，重开生效。识别默认支持中文夹英文。纯英语可在「设置 → 听写 → 识别语言」里选择「英文」。
4. **在文本编辑里试一句。** 新建空白文档，按住地球键说「明天早上七点，咱们在西码头见」，松开后看文字是否出现在光标处。

### 让文字在合适的时候出现

写长备忘录时，可以保留默认的「边说边输入」，看到话说到哪儿了。随着下文变得清楚，Echo 可能会修改前面几个字。发消息时如果想先把话说完，可以选「说完后一次输入」。也可以选「按句输入」，说完一句再写入一句。

这些选项都在「设置 → 听写 → 输入时机」里。常说的人名和项目名还可以加进「热词」。

![听写设置支持中英混说、边说边输入，热词已填入西码头、听潮阁和 Echo](Docs/Showcase/recognition.zh-CN.png)

[设置离线听写、修改快捷键和找回未写入的文字](Docs/Dictation.zh-CN.md)

<a name="benchmarks"></a>

## 中文听写有多快？和豆包输入法相比呢？

**Echo 和豆包输入法都能边说边出字。** Echo 在 Mac 上完成识别，下载模型后断网也能用。[雷科技的 Mac 评测](https://www.leikeji.com/article/77175)观察到，豆包输入法在一段口述中显示的文字大约落后两个字。评测没有记录松键后多久完成最后一次修改。

[![Echo 中文录音转写中位数为 334.3 和 608.9 毫秒。另列 Typeless、Wispr Flow、Voxt、VoiceInk 的上屏测试，以及豆包输入法的实时出字表现。](Docs/Benchmarks/mandarin.zh-CN.svg)](Docs/Benchmarks/MacApps.md)

**本地模型怎么选？** 用同一批 167 段中文录音测试，平均每段 2.92 秒。预热后，轻量版 Qwen3 ASR 0.6B 的整段转写中位数为 **334.3 毫秒**，默认的 1.7B 为 **608.9 毫秒**。只看这组录音的转写耗时，轻量版更快。

**松键后要等多久？** 紫色图引用 [Voxt 团队的 150 段中英听写测试](https://www.sglang.io/blog/voxt-dictation)，从松键计时到编辑器最后一次写入。它没有测试 Echo 和豆包。蓝色图只计算模型处理完整录音的耗时，两组数字不能直接排名。

[中文测试方法](Docs/Benchmarks/Mandarin.md) · [匿名耗时数据](Docs/Benchmarks/mandarin.csv) · [应用测试与读图指南](Docs/Benchmarks/MacApps.md) · [英文测试与词错率](Docs/Benchmarks/README.md)

### 断网还能听写吗？

[豆包输入法 Mac 版](https://shurufa.doubao.com/pc)支持方言和中英混输。[隐私政策第 1.2 和 2.3 节](https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/wave_ime/ime_privacy_policy.html)分别说明了离线语音包和云端转写。使用云端转写时，网络状况可能影响等待时间。

| 听写工具 | 断网时能否继续听写 |
|:---|:---|
| **Echo** | **下载语音识别和语音活动检测模型后即可离线听写。** |
| 豆包输入法 · 云端转写 | 需要联网。 |
| 豆包输入法 · 离线语音包 | 支持的版本下载并启用后可离线使用，请以所用 Mac 版本的设置为准。 |
| [Typeless](https://www.typeless.com/data-controls) | 云端转写需要联网。 |
| [Apple 听写](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | 取决于 Mac 机型和语言。 |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | 需要联网。 |
| [Superwhisper](https://superwhisper.com/models) | 选用本地模型后可以。 |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | 选用本地模型后可以。 |

<a name="privacy"></a>

## Mac 上会留哪些内容？

识别在本机运行。听写历史和调试文字记录是两个独立的开关，默认都打开。想减少留存，请分别关闭「设置 → 听写」里的听写历史和「设置 → 通用 → 高级」里的调试模式。已有文件仍可能留在本机。分享文件前请先检查内容。

## 用自己的声音听一遍草稿

把西码头的备忘录改成三段旁白，听听哪里该停顿、哪句读着拗口。改几个字，再听一遍。

**创建音色。** 下载语音合成模型，打开「音色库 → 创建音色」，录制或导入一段你有权使用的清晰人声。给音色起名，逐字填好录音里的原话。用这段参考录音就能试听，无需先训练。

<p align="center"><img src="Docs/Showcase/create-voice.zh-CN.png" width="600" alt="创建清晨随笔音色，表单中已填入示例参考录音和对应的原文"></p>

**听改好的稿子。** 在「朗读」里选好刚才的音色，这里用的是「清晨随笔」。输入改好的文稿，点击「朗读」。

![朗读页选中「清晨随笔」音色，准备朗读修改后的西码头故事](Docs/Showcase/workspace.zh-CN.png)

长录音可以先在「工作室」里逐段筛选，再决定是否训练。下载对话模型后，还可以用这个音色在本机对话。

[从一段录音创建音色，试听改稿前后的区别](Docs/Voices.zh-CN.md)

## 开发者

Mac 界面用 SwiftUI 编写。本机 Python 引擎通过 MLX 运行语音模型，也可用 Python SDK 连接。

[从源码构建](Docs/BUILDING.md) · [Python SDK](SDK/Python/README.md) · [参与贡献](CONTRIBUTING.md) · [安全报告](SECURITY.md)

## 许可

Echo 自有代码采用 [MIT 许可](https://github.com/iWeslie/Echo/blob/main/LICENSE)。模型和随包组件适用[各自的条款](Docs/Licenses/THIRD_PARTY.md)。Breeze 权重和 diffq 有非商用限制。
