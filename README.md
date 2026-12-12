<p align="center"><img src="Docs/Showcase/icon.png" width="198" alt="Echo’s layered waveform icon"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Offline dictation for Apple silicon Macs</strong><br>
  Hold the Globe key (Fn) to speak. Your words appear at the cursor.
</p>
<p align="center">
  <a href="#setup">Get started</a> · <a href="Docs/Dictation.md">Dictation</a> · <a href="#benchmarks">Latency</a> · <a href="#privacy">Privacy</a> · <a href="Docs/BUILDING.md">Build from source</a><br>
  <sub>macOS 27 or later · Apple silicon · Developer preview</sub>
</p>

<p align="center"><sub>
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="Docs/Translations/README.ja.md">日本語</a> · <a href="Docs/Translations/README.it.md">Italiano</a> · <a href="Docs/Translations/README.ko.md">한국어</a> · <a href="Docs/Translations/README.de.md">Deutsch</a> · <a href="Docs/Translations/README.es.md">Español</a> · <a href="Docs/Translations/README.fr.md">Français</a> · <a href="Docs/Translations/README.pt-BR.md">Português (BR)</a><br>
  <a href="Docs/Translations/README.nl.md">Nederlands</a> · <a href="Docs/Translations/README.pl.md">Polski</a> · <a href="Docs/Translations/README.tr.md">Türkçe</a> · <a href="Docs/Translations/README.uk.md">Українська</a> · <a href="Docs/Translations/README.ru.md">Русский</a> · <a href="Docs/Translations/README.ar.md">العربية</a> · <a href="Docs/Translations/README.hi.md">हिन्दी</a> · <a href="Docs/Translations/README.id.md">Bahasa Indonesia</a> · <a href="Docs/Translations/README.vi.md">Tiếng Việt</a> · <a href="Docs/Translations/README.th.md">ไทย</a>
</sub></p>

[![The Globe key lights up as a sentence appears above the Echo waveform](Docs/Showcase/dictation.gif)](Docs/Showcase/tour.mp4)

<p align="center">
  <a href="Docs/Showcase/tour.mp4">▶ Watch the 19-second tour</a> · <a href="Docs/Showcase/echo.gif">Echo in motion</a><br>
  <sub>The animation uses sample text, simulated microphone levels and Echo’s Metal renderer.</sub>
</p>

## Dictate in the app you already use

**Once you download the models, you can dictate offline.** Your Mac runs speech recognition. No Echo account, subscription or cloud API key is required.

Click in a message, note or email. Hold the **Globe key** to speak, then release it to finish. Echo types directly into compatible text fields across macOS and leaves your clipboard untouched.

Switch from Notes to Mail and keep dictating. With history on, you can reopen the note about the ferry even after you’ve sent the email.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/history-dark.png">
  <img src="Docs/Showcase/history-light.png" alt="English dictation history with a note about recording the first ferry and sample messages from other apps" width="100%">
</picture>

*The screenshots show Echo’s Mac interface with fictional entries and an added window frame.*

Some custom editors may block insertion. If a sentence goes missing, look for the recovery banner in **Dictation**. Avoid password fields.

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
4. **Try it in TextEdit.** Open a blank document, hold the Globe key and say “Meet me at the west pier.” Release the key and check the text at the cursor.

### Choose when the words appear

Writing a long note? Leave **Insert as You Speak** on to see the sentence take shape. Echo can revise earlier words as it hears more. For a message you want to finish before it appears, choose **After You Finish Speaking**. You can also insert one sentence at a time.

Find these options in **Settings → Dictation → Insert Text**. If you often dictate a person’s name or a project title, add it to **Custom Words**.

[Set up offline dictation, change the shortcut and recover missing text](Docs/Dictation.md)

<a name="benchmarks"></a>

## How fast is English recognition?

On 73 English clips from one reader, Parakeet took a median of **118 ms** to transcribe a complete clip. The clips averaged 6.59 seconds. All three models ran locally after warm-up.

[![Median transcription time per clip for Parakeet 118 ms, Whisper Large v3 Turbo 1,015 ms and Whisper Large v3 1,562 ms](Docs/Benchmarks/english.svg)](Docs/Benchmarks/README.md)

The timer excludes recording, model loading and insertion into the editor. It cannot tell you how soon you’ll see text after releasing the key.

[English results and word error rates](Docs/Benchmarks/README.md) · [CSV](Docs/Benchmarks/english.csv) · [Chinese results](Docs/Benchmarks/Mandarin.md)

## Echo and Typeless on a Mac

**Echo runs recognition on your Mac.** Once you have the models, you can keep dictating on a flight or a train without Wi-Fi. [Typeless](https://www.typeless.com/data-controls) processes speech and context in the cloud. Connection quality can affect how long you wait for a result. We haven’t measured the two apps side by side.

| Dictation tool | Can I dictate offline? |
|:---|:---|
| **Echo** | **Yes, after downloading the recognition and voice activity models.** |
| [Typeless](https://www.typeless.com/data-controls) | Cloud transcription needs an internet connection. |
| [Apple Dictation](https://support.apple.com/en-md/guide/mac-help/mh40584/mac) | Depends on your Mac and language. |
| [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) | Requires an internet connection. |
| [Superwhisper](https://superwhisper.com/models) | Yes, with a local model. |
| [FluidVoice](https://github.com/altic-dev/FluidVoice) | Yes, with a local model. |

<a name="privacy"></a>

## What stays on this Mac?

**History and diagnostic text logs are both on by default.** To stop new entries, turn off **Keep Dictation History** in Settings → Dictation and **Debug Mode** in Settings → General → Advanced. Existing files can remain on disk. Check them before sharing a report.

## Hear your draft in your own voice

The note about the first ferry is now a three-paragraph story. Listen for where you’d take a breath, change a line and play it again.

1. Download a speech synthesis model. In **Voices → Create Voice**, record or import a clear clip you have permission to use.
2. Name the voice and enter exactly what the speaker said. You can try it without training.
3. In **Read Aloud**, select the voice, enter the revised draft and press **⌘ Return**.

![A revised draft in Read Aloud with the Morning notes voice selected](Docs/Showcase/workspace.png)

For longer recordings, use **Studio** to review individual clips before training. You can also use the voice in a local conversation with a downloaded chat model.

[Create your first voice and listen to a revised sentence](Docs/Voices.md)

## Developers

The Mac app uses SwiftUI for the interface and Metal for the waveform. The bundled Python engine runs speech models locally with MLX. The SDK connects to that engine.

[Build from source](Docs/BUILDING.md) · [Python SDK](SDK/Python/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## License

Echo’s own code uses the [MIT license](https://github.com/iWeslie/Echo/blob/main/LICENSE). Models and bundled components have [separate terms](Docs/Licenses/THIRD_PARTY.md). Breeze weights and diffq have noncommercial restrictions.
