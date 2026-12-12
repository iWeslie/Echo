# Contributing to Echo

Start with the [build guide](Docs/BUILDING.md). Echo has a SwiftUI app in `Echo/`, a local Python engine in `Engine/echo/` and a client in `SDK/Python/`.

## Report a problem

Search [existing issues](https://github.com/iWeslie/Echo/issues) first. For a suspected vulnerability, follow the [security policy](SECURITY.md) before posting anything.

For a dictation bug, use a made-up sentence in a blank document. Say whether Echo recognized the words, whether they reached the editor and what happened when you released Fn. Include the Echo build, macOS version, Mac chip, recognition model and language. For a feature request, describe the task you want to finish and where you get stuck.

Issues and pull requests are public. Keep personal transcripts, recordings, voice profiles, debug archives, credentials and identifying paths out of them. Text logs can contain dictated words even when dictation history is off.

## Test a small change

After setting up the engine, run a focused check from the repository root. This example tests text cleanup without a microphone or downloaded models.

```sh
(
  cd Engine || exit 1
  export ECHO_DATA="$PWD/../Build/TestData"
  export HF_HOME="$ECHO_DATA/models/huggingface"
  .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_dictation_cleanup.py
)
```

For Swift changes, follow the native test instructions for your checkout. The public `main` snapshot at `50d9eb5` uses the `Echo` scheme and has no `Tools/test_native.py`. In checkouts that include the background test host and helper, run a focused test from the root with `python3 Tools/test_native.py --only EchoTests/HotkeyTests/testEmptyFinalSeparatesCaptureFailureAndExactZeroSignalFromSilence`.

Keep tests silent and use isolated data. Leave live audio acceptance switches off. Avoid the system clipboard, input source changes and inspection of other apps’ UI trees. Leave production data in `Assets/` and local signing material in `.signing/` untouched.

## Open a pull request

- Keep each change focused. Include a regression test for a bug fix when possible.
- Edit `project.yml` and run `xcodegen generate` for project structure changes. For protocol changes, update [Contracts](Contracts/README.md) and `Engine/tests/test_api.py` together.
- List the checks you ran, failures, retries and skipped cases. Distinguish model timing from confirmed text insertion, and automated checks from hands-on testing.
