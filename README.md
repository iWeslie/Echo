<p align="center"><img src="Docs/Showcase/icon.png" width="198" alt="Echo’s layered waveform icon"></p>
<h1 align="center">Echo</h1>
<p align="center">
  <strong>Live, offline dictation for Apple silicon Macs</strong><br>
  Hold Globe to speak. See the words as you go. Let go and press Return.
</p>
<p align="center">
  <a href="#setup">Get started</a> · <a href="Docs/Dictation.md">Dictation</a> · <a href="#benchmarks">Compare</a> · <a href="#voices">Voices</a> · <a href="#privacy">Privacy</a> · <a href="Docs/BUILDING.md">Build from source</a><br>
  <sub>macOS 27 or later · Apple silicon · Developer preview</sub>
</p>

<p align="center"><sub>
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> · <a href="Docs/Translations/README.ja.md">日本語</a> · <a href="Docs/Translations/README.it.md">Italiano</a> · <a href="Docs/Translations/README.ko.md">한국어</a> · <a href="Docs/Translations/README.de.md">Deutsch</a> · <a href="Docs/Translations/README.es.md">Español</a> · <a href="Docs/Translations/README.fr.md">Français</a> · <a href="Docs/Translations/README.pt-BR.md">Português (BR)</a><br>
  <a href="Docs/Translations/README.nl.md">Nederlands</a> · <a href="Docs/Translations/README.pl.md">Polski</a> · <a href="Docs/Translations/README.tr.md">Türkçe</a> · <a href="Docs/Translations/README.uk.md">Українська</a> · <a href="Docs/Translations/README.ru.md">Русский</a> · <a href="Docs/Translations/README.ar.md">العربية</a> · <a href="Docs/Translations/README.hi.md">हिन्दी</a> · <a href="Docs/Translations/README.id.md">Bahasa Indonesia</a> · <a href="Docs/Translations/README.vi.md">Tiếng Việt</a> · <a href="Docs/Translations/README.th.md">ไทย</a>
</sub></p>

[![Words appear above the Echo waveform as you hold Globe. Return lights up as you release it.](Docs/Showcase/dictation.gif)](Docs/Showcase/tour.mp4)

<p align="center">
  <a href="Docs/Showcase/tour.mp4">▶ Watch the 19-second tour</a> · <a href="Docs/Showcase/echo.gif">Echo in motion</a><br>
  <sub>The demo uses Echo’s Metal waveform, simulated input and fictional drafts.</sub>
</p>

## Press Return as soon as you let go

Click in a chat, a note or an email. Hold the **Globe key (Fn)** and Echo types at the cursor as you speak. With the models installed, you can turn off Wi-Fi and keep going. No account, subscription or cloud API key required.

**You can press Return while Echo finishes the last word.** With the default shortcut, Echo can hold Return and subsequent keys for up to a second while it finishes typing, then pass them to the app in order. Your app decides whether Return sends a message or starts a new line. [Check the last words before sending.](#benchmarks)

![Illustration of Echo typing a film edit into an email and a reply into a chat](Docs/Showcase/in-apps.png)

*Email and chat illustration. Echo inserts text into compatible macOS fields without using the clipboard. [How Return works and when it times out](Docs/Dictation.md)*

<a name="benchmarks"></a>

## How long until the last word lands?

**87 ms median** from simulated Globe release to stable text in TextEdit on an M4 Mac. All 40 sentences reached the document in full. P95 was **231 ms**.

[![Echo in TextEdit on M4. Median wait 87 ms after release or 83 ms with immediate Return. Both groups delivered all 40 sentences. Separate Mac studies include Typeless and Wispr Flow.](Docs/Benchmarks/live.svg)](Docs/Benchmarks/MacApps.md)

**What if I press Return immediately?** In **40/40 trials**, TextEdit received the whole transcript followed by one line break. The text settled in **83 ms** at the median (P95 **244 ms**). Echo dispatched Return after a median of **232 ms**.

Echo waits for the recognizer’s final text before releasing queued keys, with a one-second timeout. The final result arrived a median of **226 ms** after release in these trials. Under memory pressure, Echo skipped the optional second pass in all 80 trials.

We replayed the same 20 Mandarin and 20 English synthetic prompts in both tests. In each group, 39 transcripts matched exactly. In one, TextEdit capitalized the first letter of “remind me”. We included it in the timings.

Echo works offline after model setup. [Typeless](https://www.typeless.com/data-controls) and [Wispr Flow](https://docs.wisprflow.ai/articles/4048537120) use servers. The [Voxt](https://www.sglang.io/blog/voxt-dictation) and [Talkify](https://github.com/tornikegomareli/talkify-latency-bench/blob/main/RESULTS.md) teams used different hardware, speech samples and timing methods. Compare results within each study.

[Methods and sources](Docs/Benchmarks/MacApps.md) · [80 TextEdit trials](Docs/Benchmarks/textedit.csv) · [Synthetic speech prompts](Docs/Benchmarks/prompts.csv)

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
4. **Try it in TextEdit.** Open a blank document, hold the Globe key and say “Meet me at the west pier.” Let go and press **Return**. Look for your sentence and a new line.

### Choose when the words appear

Writing a long note? Leave **Insert as You Speak** on to see the sentence take shape. Echo can revise earlier words as it hears more. For a message you want to finish before it appears, choose **After You Finish Speaking**. You can also insert one sentence at a time.

Find these options in **Settings → Dictation → Insert Text**. If you often dictate a person’s name or a project title, add it to **Custom Words**.

![Recognition settings with English, Insert as You Speak and West Pier in Custom Words](Docs/Showcase/recognition.png)

[Set up offline dictation, change the shortcut and recover missing text](Docs/Dictation.md)

<a name="privacy"></a>

## What stays on this Mac?

**History and diagnostic text logs are both on by default.** To stop new entries, turn off **Keep Dictation History** in Settings → Dictation and **Debug Mode** in Settings → General → Advanced. Existing files can remain on disk. Check them before sharing a report.

### Find the note you dictated earlier

Forgot where you put the plan for tomorrow morning? With history on, open **Dictation** and find the note by app and time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="Docs/Showcase/history-dark.png">
  <img src="Docs/Showcase/history-light.png" alt="English dictation history with a note about recording the first ferry and sample messages from other apps" width="100%">
</picture>

Some custom editors may block insertion. If a sentence goes missing, look for the recovery banner in **Dictation**. Avoid password fields.

<a name="voices"></a>

## Local voice studio

### Give the same line a different tone

“And there you were, waving from the bow.” Is it a quiet reunion or a moment of surprise? In **Read Aloud**, choose **Breeze · Expressive → Emotion Control**. Try the last line in *Gentle*, then *Whisper*. Keep the same voice and listen for the difference.

![The ferry story in Read Aloud with Gentle selected among ten colorful expression controls](Docs/Showcase/styles.png)

### Listen one sentence at a time

Open **Lab → Listening Review** and turn on **Play current sentence only**. Click a line to hear it again. Flag a line and leave yourself a note. Here, the fifth sentence needs a longer pause after the bell.

![A six-sentence reading with the third sentence highlighted on the waveform and a note on the fifth](Docs/Showcase/review.png)

*The examples use the native Echo interface with added window frames, fictional text and a simulated review waveform and timings.*

<details>
<summary><strong>Make a voice from a recording and try it on your draft</strong></summary>

**Create a voice.** Download a speech synthesis model. In **Voices → Create Voice**, record or import a clear clip you have permission to use. Name the voice and enter exactly what the speaker said. You can try it without training.

<p align="center"><img src="Docs/Showcase/create-voice.png" width="600" alt="Create Voice with a sample recording called west-pier.wav and its matching transcript"></p>

**Listen to the rewrite.** In **Read Aloud**, choose your voice (here, *Morning notes*), enter the revised draft and press **⌘ Return**.

![A revised draft in Read Aloud with the Morning notes voice selected](Docs/Showcase/workspace.png)

For longer recordings, use **Studio** to review individual clips before training. You can also use the voice in a local conversation with a downloaded chat model.

</details>

[Create your first voice and listen to a revised sentence](Docs/Voices.md)

## Developers

The Mac app uses SwiftUI for the interface and Metal for the waveform. The bundled Python engine runs speech models locally with MLX. The SDK connects to that engine.

[Build from source](Docs/BUILDING.md) · [Python SDK](SDK/Python/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## License

Echo’s own code uses the [MIT license](https://github.com/iWeslie/Echo/blob/main/LICENSE). Models and bundled components have [separate terms](Docs/Licenses/THIRD_PARTY.md). Breeze weights and diffq have noncommercial restrictions.
