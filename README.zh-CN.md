<p align="center">
  <a href="Docs/Showcase/icon.png"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/echo-dark.png">
    <img src="Docs/Showcase/echo.png" width="368" alt="Echo 彩色声波图标">
  </picture></a>
</p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>为 Apple 芯片 Mac 打造的本地听写工具</strong><br>
  按住 Fn 说话，文字出现在光标处。松开就结束。
</p>
<p align="center">
  <a href="#setup">开始使用</a> · <a href="Docs/Dictation.zh-CN.md">听写指南</a> · <a href="#benchmarks">识别耗时</a> · <a href="#privacy">隐私</a> · <a href="Docs/BUILDING.md">从源码构建</a><br>
  <sub>macOS 27 或更高版本 · Apple 芯片 · 开发者预览版</sub>
</p>

<p align="center"><sub>
  <a href="README.md">English</a> · <strong>简体中文</strong> · <a href="Docs/Translations/README.ja.md">日本語</a> · <a href="Docs/Translations/README.it.md">Italiano</a> · <a href="Docs/Translations/README.ko.md">한국어</a> · <a href="Docs/Translations/README.de.md">Deutsch</a> · <a href="Docs/Translations/README.es.md">Español</a> · <a href="Docs/Translations/README.fr.md">Français</a> · <a href="Docs/Translations/README.pt-BR.md">Português (BR)</a><br>
  <a href="Docs/Translations/README.nl.md">Nederlands</a> · <a href="Docs/Translations/README.pl.md">Polski</a> · <a href="Docs/Translations/README.tr.md">Türkçe</a> · <a href="Docs/Translations/README.uk.md">Українська</a> · <a href="Docs/Translations/README.ru.md">Русский</a> · <a href="Docs/Translations/README.ar.md">العربية</a> · <a href="Docs/Translations/README.hi.md">हिन्दी</a> · <a href="Docs/Translations/README.id.md">Bahasa Indonesia</a> · <a href="Docs/Translations/README.vi.md">Tiếng Việt</a> · <a href="Docs/Translations/README.th.md">ไทย</a>
</sub></p>

[![Echo 的 波形随音量变化](Docs/Showcase/dictation.zh-CN.gif)](Docs/Showcase/tour.zh-CN.mp4)

<p align="center">
  <a href="Docs/Showcase/tour.zh-CN.mp4">▶ 观看 19 秒界面演示</a> · <a href="Docs/Showcase/echo.gif">Echo 动效</a><br>
  <sub>动效由 Echo 的 Metal 渲染器根据模拟音量生成。界面和视频中的记录均为虚构示例。</sub>
</p>

## 在你常用的应用里直接说

**模型下载好，断网也能听写。** 识别在 Mac 上完成，无需注册 Echo 账号、配置云端 API 密钥或订阅服务。

把光标放进输入框，按住 **Fn** 说话。在兼容的 Mac 应用中，Echo 会把文字写到光标处，自动输入不占用剪贴板。Echo 的波形随声音起伏，松手后逐渐消失。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/history-dark.zh-CN.png">
  <img src="Docs/Showcase/history-light.zh-CN.png" alt="中文听写历史，左侧列出备忘录、邮件和聊天记录，右侧打开了约在西码头录音的备忘录" width="100%">
</picture>

图中的应用名和听写记录均为示例。部分自定义编辑器可能阻止写入，遇到漏字可回到「听写」页查看未写入提示。请避开密码等安全输入框。

<a name="setup"></a>

## 从第一次打开到写出第一句

**开发者预览版，目前仅提供源码。** 克隆仓库后按[构建指南](Docs/BUILDING.md)打包。本地测试包使用临时签名，尚未通过 Apple 公证。

```sh
git clone https://github.com/iWeslie/Echo.git
```

> 安装包发布后，从 [Releases](https://github.com/iWeslie/Echo/releases) 下载适用于 Apple 芯片的磁盘映像，将 Echo 拖进「应用程序」后打开。应用已内置语音引擎和 Python 运行时，无需另装 Xcode、Homebrew 或 Python。

1. **下载两项模型。** 听写先装「语音识别」和「语音活动检测」。按默认 Qwen3 ASR 配置估算，合计约 2.5 GB。首次下载需要联网。
2. **授权。** 在 macOS「隐私与安全性」里开启麦克风、输入监控和辅助功能，分别用于收音、检测 Fn 和写入文字。
3. **选好语言。** 界面默认英语，在 Settings → General 中选择简体中文，重开生效。识别默认支持中文夹英文。纯英语可在「设置 → 听写 → 识别语言」里选择「英文」。
4. **在文本编辑里试一句。** 新建空白文档，按住 Fn 说「明天早上七点，咱们在西码头见」，松开后看文字是否出现在光标处。

### 让文字在合适的时候出现

写长备忘录时，可以保留默认的「边说边输入」，看到话说到哪儿了。随着下文变得清楚，Echo 可能会修改前面几个字。发消息时如果想先把话说完，可以选「说完后一次输入」。也可以选「按句输入」，说完一句再写入一句。

这些选项都在「设置 → 听写 → 输入时机」里。常说的人名和项目名还可以加进「热词」。

[设置离线听写、修改快捷键和找回未写入的文字](Docs/Dictation.zh-CN.md)

<a name="benchmarks"></a>

## 识别一段英文需要多久？

测试使用同一人朗读的 73 段英文录音，共 481 秒。预热后，Parakeet 每段的转写耗时中位数为 118 毫秒。计时不含麦克风采集、模型加载和写入编辑器的时间。

[![本机识别 · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](Docs/Benchmarks/english.zh-CN.svg)](Docs/Benchmarks/README.md)

[测试方法与数据](Docs/Benchmarks/README.md) · [CSV](Docs/Benchmarks/english.csv)

## 和常用听写工具对比

如果你想在断网时听写，再用自己挑选的录音创建音色，可以试试 Echo。[Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) 提供云端处理。[FluidVoice](https://github.com/altic-dev/FluidVoice) 支持较早的 macOS 版本，可以用 Homebrew 安装并在本机听写。

| 听写服务 | 离线听写 |
|:---|:---|
| **Echo** | **下载模型后可离线使用** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | 取决于 Mac 机型和语言 |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | 需要联网 |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | 需要联网 |
| [Superwhisper](https://superwhisper.com/models) | 选择本地模型 |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | 选择本地模型 |

<a name="privacy"></a>

## Mac 上会留哪些内容？

识别在本机运行。听写历史和调试文字记录是两个独立的开关，默认都打开。想减少留存，请分别关闭「设置 → 听写」里的听写历史和「设置 → 通用 → 高级」里的调试模式。已有文件仍可能留在本机。分享文件前请先检查内容。

## 用自己的声音听一遍草稿

先下载语音合成模型。用一段参考录音就能试，不必先训练。打开「音色库 → 创建音色」，录制或导入一段你有权使用的清晰人声。给音色起名，逐字填好录音里的原话。在「朗读」里选好音色，输入改好的文稿，点击播放。

![左侧是听写快捷键设置，右侧是填好文稿的朗读界面](Docs/Showcase/workspace.zh-CN.png)

长录音可以先在「工作室」里逐段筛选，再决定是否训练。下载对话模型后，还可以用这个音色在本机对话。

[从一段录音创建音色，试听改稿前后的区别](Docs/Voices.zh-CN.md)

## 开发者

Mac 界面用 SwiftUI 编写。本机 Python 引擎通过 MLX 运行语音模型，也可用 Python SDK 连接。

[从源码构建](Docs/BUILDING.md) · [Python SDK](SDK/Python/README.md) · [参与贡献](CONTRIBUTING.md) · [安全报告](SECURITY.md)

## 许可

Echo 自有代码采用 [MIT 许可](https://github.com/iWeslie/Echo/blob/main/LICENSE)。模型和随包组件适用[各自的条款](Docs/Licenses/THIRD_PARTY.md)。Breeze 权重和 diffq 有非商用限制。
