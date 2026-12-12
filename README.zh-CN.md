<p align="center"><img src="Docs/Showcase/icon.png" width="198" alt="Echo 彩色声波图标"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>在 Mac 上实时听写，断网也能用</strong><br>
  按住地球键，边说边出字。松手就能按回车。
</p>
<p align="center">
  <a href="#setup">开始使用</a> · <a href="Docs/Dictation.zh-CN.md">听写指南</a> · <a href="#benchmarks">听写对比</a> · <a href="#voices">音色工作室</a> · <a href="#privacy">隐私</a> · <a href="Docs/BUILDING.md">从源码构建</a><br>
  <sub>macOS 27 或更高版本 · Apple 芯片 · 开发者预览版</sub>
</p>

<p align="center"><sub>
  <a href="README.md">English</a> · <strong>简体中文</strong> · <a href="Docs/Translations/README.ja.md">日本語</a> · <a href="Docs/Translations/README.it.md">Italiano</a> · <a href="Docs/Translations/README.ko.md">한국어</a> · <a href="Docs/Translations/README.de.md">Deutsch</a> · <a href="Docs/Translations/README.es.md">Español</a> · <a href="Docs/Translations/README.fr.md">Français</a> · <a href="Docs/Translations/README.pt-BR.md">Português (BR)</a><br>
  <a href="Docs/Translations/README.nl.md">Nederlands</a> · <a href="Docs/Translations/README.pl.md">Polski</a> · <a href="Docs/Translations/README.tr.md">Türkçe</a> · <a href="Docs/Translations/README.uk.md">Українська</a> · <a href="Docs/Translations/README.ru.md">Русский</a> · <a href="Docs/Translations/README.ar.md">العربية</a> · <a href="Docs/Translations/README.hi.md">हिन्दी</a> · <a href="Docs/Translations/README.id.md">Bahasa Indonesia</a> · <a href="Docs/Translations/README.vi.md">Tiếng Việt</a> · <a href="Docs/Translations/README.th.md">ไทย</a>
</sub></p>

[![按住地球键时文字逐渐出现，松手后回车键随即亮起](Docs/Showcase/dictation.zh-CN.gif)](Docs/Showcase/tour.zh-CN.mp4)

<p align="center">
  <a href="Docs/Showcase/tour.zh-CN.mp4">▶ 观看 19 秒界面演示</a> · <a href="Docs/Showcase/echo.gif">Echo 动效</a><br>
  <sub>演示使用 Echo 的 Metal 波形、模拟按键和音量，文稿均为虚构示例。</sub>
</p>

## 松开地球键，直接按回车

点进聊天框、备忘录或邮件，按住**地球键**（Fn）说话，文字就会跟着出现在光标处。模型下载好后，断开 Wi-Fi 也能继续听写。无需注册账号、订阅或配置云端 API 密钥。

**最后几个字还在处理，也可以先按回车。** 使用默认的长按快捷键时，Echo 会暂存回车和紧随其后的按键，等写入结束再按顺序交给当前应用，最多等约一秒。回车是发送消息还是换行，由应用决定。[发送前先确认句尾完整。](#benchmarks)

![邮件和聊天输入示意，邮件草稿里写了剪辑意见，聊天框里正在回复朋友](Docs/Showcase/in-apps.zh-CN.png)

*上图为输入场景示意。Echo 直接写入兼容的 macOS 输入框，不占用剪贴板。[回车如何暂存，什么时候会超时](Docs/Dictation.zh-CN.md)*

<a name="benchmarks"></a>

## 松开地球键，最后一个字还要等多久？

**松键后，文字稳定的中位时间为 87 毫秒，P95 为 231 毫秒。** 我们在 M4 Mac 上模拟松开地球键，逐帧查看「文本编辑」窗口。40 句都完整写入。

[![Echo 在「文本编辑」中只松键的上屏中位数为 87 毫秒，松键立即回车为 83 毫秒。两组均完整写入 40 句。另列微信输入法、豆包输入法的手机测试以及 Typeless 等产品的 Mac 测试。](Docs/Benchmarks/live.zh-CN.svg)](Docs/Benchmarks/MacApps.md)

**松手就按回车，会漏字吗？** 这次 **40/40 句都没漏字**，每句末尾恰好换行一次。文字稳定的中位时间为 **83 毫秒**，P95 为 **244 毫秒**。Echo 将暂存的回车交给「文本编辑」的中位耗时为 **232 毫秒**。

文字可能在识别结束前就已上屏。回车组从松键到收到最终识别结果的中位耗时为 **226 毫秒**。Echo 会等文字写完再放行回车，最长暂存约一秒。测试时系统内存压力偏高，Echo 在全部 80 次测试中都跳过了可选的二次校正。

两组使用相同的 20 句普通话、20 句英文合成语音。每组有 39 句与识别结果逐字一致，另 1 句只有首字母被「文本编辑」自动改成了大写，耗时也计入统计。

**微信输入法和豆包输入法**的数字来自 [Founder Park 团队的手机测试](https://hub.baai.ac.cn/view/50742)，每款各一个样例，从说完话计到文字稳定。[Voxt](https://www.sglang.io/blog/voxt-dictation) 和 [Talkify](https://github.com/tornikegomareli/talkify-latency-bench/blob/main/RESULTS.md) 团队分别做了 Mac 测试。设备、语料和计时方式不同，建议在组内比较。

**断网也能继续听写。** Echo 下载模型后在本机识别。[微信输入法](https://wxkeyboardcms-1258476243.file.myqcloud.com/page/article/index/11.html)和 [Typeless](https://www.typeless.com/data-controls) 在服务器上处理语音。[豆包输入法](https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/wave_ime/ime_privacy_policy.html)的离线语音包视版本而定。

[测试方法与来源](Docs/Benchmarks/MacApps.md) · [80 次跨应用明细](Docs/Benchmarks/textedit.csv) · [测试用句](Docs/Benchmarks/prompts.csv)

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
4. **在文本编辑里试一句。** 新建空白文档，按住地球键说「明天早上七点，咱们在西码头见」，松开后立即按回车，看看这句话是否写在上一行。

### 让文字在合适的时候出现

写长备忘录时，可以保留默认的「边说边输入」，看到话说到哪儿了。随着下文变得清楚，Echo 可能会修改前面几个字。发消息时如果想先把话说完，可以选「说完后一次输入」。也可以选「按句输入」，说完一句再写入一句。

这些选项都在「设置 → 听写 → 输入时机」里。常说的人名和项目名还可以加进「热词」。

![听写设置支持中英混说、边说边输入，热词已填入西码头、听潮阁和 Echo](Docs/Showcase/recognition.zh-CN.png)

[设置离线听写、修改快捷键和找回未写入的文字](Docs/Dictation.zh-CN.md)

<a name="privacy"></a>

## Mac 上会留哪些内容？

识别在本机运行。听写历史和调试文字记录是两个独立的开关，默认都打开。想减少留存，请分别关闭「设置 → 听写」里的听写历史和「设置 → 通用 → 高级」里的调试模式。已有文件仍可能留在本机。分享文件前请先检查内容。

### 找回刚才说过的话

想再确认明早几点去西码头？开启听写历史后，打开「听写」，按应用和时间找到那条备忘录。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/history-dark.zh-CN.png">
  <img src="Docs/Showcase/history-light.zh-CN.png" alt="中文听写历史，左侧列出备忘录、邮件和聊天记录，右侧打开了约在西码头录音的备忘录" width="100%">
</picture>

部分自定义编辑器可能阻止写入。遇到文字没有出现在光标处的情况，可回到「听写」页查看未写入提示。请避开密码等安全输入框。

<a name="voices"></a>

## 本地音色工作室

### 同一句话，换种语气听听

「你就站在船头，正朝我们挥手呢。」这句该念得轻一点，还是带点兴奋？打开「朗读」，选「Breeze · 表现力 → 情绪控制」。先试试「温柔」，再切到「耳语」，听听同一个声音有什么变化。

![朗读界面里的西码头故事，右侧十个彩色情绪选项中已选中「温柔」](Docs/Showcase/styles.zh-CN.png)

### 逐句试听，标出想改的地方

打开「实验室 → 听感复核」，勾选「只播当前句」，点哪句就听哪句。这里给第五句做了标记，提醒自己在钟声过后多留一点停顿。

![听感复核的六句话与波形，第三句处于选中状态，第五句带有修改备注](Docs/Showcase/review.zh-CN.png)

*截图取自 Echo 原生界面，另加窗口外框。文稿为虚构示例，复核波形和时长为模拟数据。*

<details>
<summary><strong>从一段录音创建音色，听一遍改好的稿子</strong></summary>

**创建音色。** 下载语音合成模型，打开「音色库 → 创建音色」，录制或导入一段你有权使用的清晰人声。给音色起名，逐字填好录音里的原话。用这段参考录音就能试听，无需先训练。

<p align="center"><img src="Docs/Showcase/create-voice.zh-CN.png" width="600" alt="创建清晨随笔音色，表单中已填入示例参考录音和对应的原文"></p>

**听改好的稿子。** 在「朗读」里选好刚才的音色，这里用的是「清晨随笔」。输入改好的文稿，点击「朗读」。

![朗读页选中「清晨随笔」音色，准备朗读修改后的西码头故事](Docs/Showcase/workspace.zh-CN.png)

长录音可以先在「工作室」里逐段筛选，再决定是否训练。下载对话模型后，还可以用这个音色在本机对话。

</details>

[从一段录音创建音色，试听改稿前后的区别](Docs/Voices.zh-CN.md)

## 开发者

Mac 界面用 SwiftUI 编写。本机 Python 引擎通过 MLX 运行语音模型，也可用 Python SDK 连接。

[从源码构建](Docs/BUILDING.md) · [Python SDK](SDK/Python/README.md) · [参与贡献](CONTRIBUTING.md) · [安全报告](SECURITY.md)

## 许可

Echo 自有代码采用 [MIT 许可](https://github.com/iWeslie/Echo/blob/main/LICENSE)。模型和随包组件适用[各自的条款](Docs/Licenses/THIRD_PARTY.md)。Breeze 权重和 diffq 有非商用限制。
