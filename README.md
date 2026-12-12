<p align="center">
  <a href="Docs/Showcase/icon.png"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/echo-dark.png">
    <img src="Docs/Showcase/echo.png" width="368" alt="Echo’s layered waveform icon">
  </picture></a>
</p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Offline dictation for Apple silicon Macs</strong><br>
  Hold Fn to speak. Release to finish. Your words appear at the cursor.
</p>
<p align="center">
  <a href="#setup">Get started</a> · <a href="Docs/Dictation.md">Dictation</a> · <a href="#benchmarks">Latency</a> · <a href="#privacy">Privacy</a> · <a href="Docs/BUILDING.md">Build from source</a><br>
  <sub>macOS 27 or later · Apple silicon · Developer preview</sub>
</p>

<p align="center"><sub>
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="Docs/Translations/README.ja.md">日本語</a> · <a href="Docs/Translations/README.it.md">Italiano</a> · <a href="Docs/Translations/README.ko.md">한국어</a> · <a href="Docs/Translations/README.de.md">Deutsch</a> · <a href="Docs/Translations/README.es.md">Español</a> · <a href="Docs/Translations/README.fr.md">Français</a> · <a href="Docs/Translations/README.pt-BR.md">Português (BR)</a><br>
  <a href="Docs/Translations/README.nl.md">Nederlands</a> · <a href="Docs/Translations/README.pl.md">Polski</a> · <a href="Docs/Translations/README.tr.md">Türkçe</a> · <a href="Docs/Translations/README.uk.md">Українська</a> · <a href="Docs/Translations/README.ru.md">Русский</a> · <a href="Docs/Translations/README.ar.md">العربية</a> · <a href="Docs/Translations/README.hi.md">हिन्दी</a> · <a href="Docs/Translations/README.id.md">Bahasa Indonesia</a> · <a href="Docs/Translations/README.vi.md">Tiếng Việt</a> · <a href="Docs/Translations/README.th.md">ไทย</a>
</sub></p>

[![Echo’s waveform responds to changing volume](Docs/Showcase/dictation.gif)](Docs/Showcase/tour.mp4)

<p align="center">
  <a href="Docs/Showcase/tour.mp4">▶ Watch the 19-second tour</a> · <a href="Docs/Showcase/echo.gif">Echo in motion</a><br>
  <sub>Sample text and simulated microphone levels. The wave comes from Echo’s Metal renderer.</sub>
</p>

## Dictate in the app you already use

**Once you download the models, you can dictate offline.** Your Mac runs speech recognition. No Echo account, subscription or cloud API key is required.

Put the cursor in a message, a note or a draft. Hold **Fn** and speak. Echo types directly into compatible text fields across macOS, leaving your clipboard untouched. The waveform follows your voice and fades when you let go.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/history-dark.png">
  <img src="Docs/Showcase/history-light.png" alt="English dictation history with a note about recording the first ferry and sample messages from other apps" width="100%">
</picture>

The messages and app names above are examples. Some custom editors may block insertion. If a sentence goes missing, look for the recovery banner in **Dictation**. Avoid password fields.

<a name="setup"></a>

## From your first launch to your first sentence

**Developer preview · source builds only.** Echo is in active development. Clone the repository, then follow the [build guide](Docs/BUILDING.md). Local builds use ad hoc signing and have not been notarized by Apple.

```sh
git clone https://github.com/iWeslie/Echo.git
```

> The app bundles its own engine and Python runtime. When a disk image appears in [Releases](https://github.com/iWeslie/Echo/releases), open it and drag Echo to Applications. You won’t need to install Xcode, Homebrew or Python.

1. **Download two models.** Choose **Speech Recognition** and **Voice Activity Detection**. With the default Qwen3 ASR model, the pair needs about 2.5 GB. You only need the other models for additional features.
2. **Grant access.** Enable Microphone, Input Monitoring and Accessibility in macOS Privacy & Security. These let Echo hear you, detect Fn and insert text.
3. **Choose what you speak.** The app opens in English and also supports Simplified Chinese. The default recognizer handles Chinese with English mixed in. For English dictation, choose **Settings → Dictation → Recognition Language → English**.
4. **Try it in TextEdit.** Open a blank document, hold Fn and say “Meet me at the west pier.” Release Fn and check the text at the cursor.

### Choose when the words appear

Writing a long note? Leave **Insert as You Speak** on to see the sentence take shape. Echo can revise earlier words as it hears more. For a message you want to finish before it appears, choose **After You Finish Speaking**. You can also insert one sentence at a time.

Find these options in **Settings → Dictation → Insert Text**. If you often dictate a person’s name or a project title, add it to **Custom Words**.

[Set up offline dictation, change the shortcut and recover missing text](Docs/Dictation.md)

<a name="benchmarks"></a>

## How fast does Echo transcribe a clip?

73 English clips from one reader, 481 seconds in all. After warm-up, Parakeet took a median of 118 ms per clip. These timings exclude the microphone, model loading and insertion into the editor.

[![On-device recognition · Parakeet 118 ms · Whisper Large v3 Turbo 1,015 ms · Whisper Large v3 1,562 ms](Docs/Benchmarks/english.svg)](Docs/Benchmarks/README.md)

[Method and data](Docs/Benchmarks/README.md) · [CSV](Docs/Benchmarks/english.csv)

## How Echo compares

In Echo, you can dictate offline and use **Read Aloud** to listen to a draft in your own voice. [FluidVoice](https://github.com/altic-dev/FluidVoice) also runs locally and supports macOS 15 or later. [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) offers cloud dictation and translation. The table covers speech recognition only.

| Dictation service | Offline dictation |
|:---|:---|
| **Echo** | **Works offline after model download** |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Depends on Mac and language |
| [Typeless](https://www.typeless.com/blog/typeless-vs-wispr-flow) | Requires internet |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Requires internet |
| [Superwhisper](https://superwhisper.com/models) | Choose a local model |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Choose a local model |

<a name="privacy"></a>

## What stays on this Mac?

**History and diagnostic text logs are both on by default.** To stop new entries, turn off **Keep Dictation History** in Settings → Dictation and **Debug Mode** in Settings → General → Advanced. Existing files can remain on disk. Check them before sharing a report.

## Hear your draft in your own voice

Download a speech synthesis model. No training is required to try a reference recording. In **Voices → Create Voice**, name your voice and record or import a clear clip you have permission to use. Enter exactly what the speaker said. In **Read Aloud**, select the voice, type your revised text and press **⌘ Return**.

![The Fn shortcut in Dictation settings and an edited draft in Read Aloud](Docs/Showcase/workspace.png)

For longer recordings, use **Studio** to review individual clips before training. You can also use the voice in a local conversation with a downloaded chat model.

[Create your first voice and listen to a revised sentence](Docs/Voices.md)

## Developers

The Mac app uses SwiftUI for the interface and Metal for the waveform. The bundled Python engine runs speech models locally with MLX. The SDK connects to that engine.

[Build from source](Docs/BUILDING.md) · [Python SDK](SDK/Python/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## License

Echo’s own code uses the [MIT license](https://github.com/iWeslie/Echo/blob/main/LICENSE). Models and bundled components have [separate terms](Docs/Licenses/THIRD_PARTY.md). Breeze weights and diffq have noncommercial restrictions.
