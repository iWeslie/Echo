# Hear a draft in your own voice

[Back to Echo](../README.md) · [简体中文](Voices.zh-CN.md)

One clear recording and a matching transcript are enough to try a new sentence. Echo uses the clip as a reference. You can skip training and return to the same voice whenever you revise your draft.

## Get ready

In **Settings → Models → Speech Synthesis**, download **Qwen3 TTS · 0.6B** (about 2 GB). Echo can read aloud offline once the model is on your Mac. If you use the built-in recorder, allow microphone access and download a **Speech Recognition** model so Echo can check the words you recorded.

## Make a voice

1. Open **Voices** and click **Create Voice…** or the **+** button. Give the voice a name you’ll recognize, such as *Morning notes*.
2. Under **Reference Recording**, click **Choose…** to import a clip of yourself speaking. Pick a take with one speaker, clear words and little background noise.
3. In **Recording Text**, type exactly what you said. Keep any words you repeated. If you want to change the wording, save those edits for the next step.
4. Click **Create**. Echo selects your new voice and opens **Read Aloud**.

**Recording from scratch?** In step 2, click **Record…** instead. Read the script naturally, about 20 cm from the microphone. Click **Start Recording** before you speak and **Stop Recording** when you finish. The recorder stops automatically at 12 seconds. Click **Listen**, then **Use Recording**. Check the suggested text against the take before creating the voice.

## Try a revision

Suppose you imported a clip with these words in **Recording Text**.

> Meet me at the west pier before the first ferry leaves.

In **Read Aloud**, select **Qwen · Standard** and check the voice name. Replace the contents of **Text to Read Aloud** with your revision.

> Meet me at the west pier at seven. Bring the small recorder.

Press **⌘ Return** to listen. Try moving the pause or changing a word, then play it again. The original reference stays the same.

## If you get stuck

- **Create is dimmed.** Check the name, audio and transcript. Third-party material also requires a usage acknowledgment.
- **The model picker is locked.** Stop playback before switching models.
- **Your source is a long recording.** In **Studio**, review the clips. Under **Make Voice**, select a clear, accepted clip as the **Reference Recording**, then click **Create Voice…**.

## Keep the recording private

Use your own voice or get the speaker’s permission. Echo can keep recordings, reference audio, transcripts, drafts and generated audio on this Mac. An exported voice pack includes the reference recording. Check its contents and the [model terms](Licenses/THIRD_PARTY.md) before sharing anything.
