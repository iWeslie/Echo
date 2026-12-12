# Dictate in your Mac apps

[Echo](../README.md) · English · [简体中文](Dictation.zh-CN.md)

Start with an empty TextEdit document and a made-up sentence. You’ll know setup worked when the words appear at the cursor. Then try the same sentence in the app you normally use.

## Prepare for offline use

With Echo open and your Mac online, go to **Settings → Models**. For basic dictation, download two items.

| Section | Choose | Approximate download |
|---|---|---:|
| Speech Recognition | Qwen3 ASR 1.7B, the default | 2.47 GB |
| Voice Activity Detection | Silero, which detects speech | 3 MB |

Wait until both show **Installed** or **Loaded**. If you have less memory available, Qwen3 ASR 0.6B is a smaller alternative (1.01 GB). Choose one recognizer. If you have several installed, stop dictating and select one under **Dictation Recognition**. Check **Current Model** before going offline.

You can skip speech synthesis and conversation models. The optional **Contextual Correction** feature uses a downloaded conversation model.

## Check access and language

In **System Settings → Privacy & Security**, allow Echo to use **Microphone** to capture your voice, **Input Monitoring** to detect the shortcut, and **Accessibility** to insert text. Open **Dictation** in Echo to see which permissions are missing.

In **Echo → Settings → Dictation**, choose **Recognition Language**. The app opens in English, but Qwen starts with **Chinese and English (can be mixed)**. Choose **English** for English-only speech. You can change this without changing the interface language.

## Write your first sentence

Check **Settings → Dictation → Dictation Shortcut**. The steps below use the default Globe key.

![Echo’s Dictation settings showing the Fn / Globe key shortcut](Showcase/shortcut.png)

1. Click in a blank TextEdit document. Hold **Fn** (the Globe key).
2. Say “Meet me at the west pier.” Watch Echo’s waveform respond.
3. Release Fn and press **Return** right away. Keep focus in TextEdit. The cursor should move to a new line after the sentence.
4. To check offline use, disconnect from the network and try a fresh sentence. For example, “Bring the small recorder.”

Under **Settings → Dictation → Insert Text**, choose when words appear.

| Mode | What to expect |
|---|---|
| Insert as You Speak | Echo can revise earlier words as you continue. |
| Insert Sentence by Sentence | Echo waits for a sentence boundary before inserting a stable phrase. |
| After You Finish Speaking | Echo waits until you finish, useful in editors that struggle with live changes. |

## What happens if I press Return immediately?

With the default Globe key in hold mode, you can press **Return** as soon as you let go. In a compatible field, **Insert as You Speak** shows the draft while you talk. Echo may still be revising the ending when you release the key.

If a session is still finishing, Echo briefly holds Return or keypad Enter and any keys you type after it. It passes those keys to the app in order when the final write finishes. The app decides what Return does. Try it in a blank document before using it in a chat that sends on Return.

The wait ends about one second after you release Globe, even if a slow editor is still catching up. An error, another Globe press or an interruption to keyboard monitoring can end it earlier. Keep the same field focused. Other shortcut and toggle modes can behave differently.

**Check the ending before sending.** In our [TextEdit test](Benchmarks/MacApps.md), all 40 immediate Return trials produced the full transcript followed by one line break. TextEdit capitalized one initial. Other editors may behave differently. If an insertion stops early, check the full transcript in **Dictation**.

[How Echo handles the keys](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Echo/Services/System/SystemServices.swift#L442-L514) · [When Echo releases them](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/Echo/App/AppState.swift#L783-L847) · [Tests for ordering, timeout and replay](https://github.com/iWeslie/Echo/blob/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f/EchoTests/HotkeyTests.swift#L783-L833)

## If something goes wrong

**Nothing happens when I hold Fn.** Check **Dictation Shortcut** and Input Monitoring. If another shortcut conflicts, try **Right Command**. If Echo opens but hears nothing, check Microphone access and the input device selected on your Mac.

**I see words in Echo but the editor stays empty.** Some custom fields only accept the final result. Release Fn, check **Accessibility** and review **App Rules** for that editor. Avoid password fields. If Echo retained the text, open **Dictation** and look for the recovery banner. Automatic insertion leaves your clipboard alone. The banner’s **Copy** button replaces its contents.

**A name keeps coming out wrong.** Add it to **Custom Words**. Separate multiple names with commas.

## Control what stays on your Mac

History and text logs are separate and enabled by default. To stop saving new entries, turn off both settings.

- **Settings → Dictation → Keep Dictation History**
- **Settings → General → Advanced… → Recognized and Inserted Text**, or turn off **Debug Mode** entirely.

Existing records may remain. **Clear History…** affects the history list. Review diagnostic files separately using **Open Log Folder…** before sharing a report.
