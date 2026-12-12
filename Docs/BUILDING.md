# Building Echo for macOS

This guide is for contributors building the public [main branch](https://github.com/iWeslie/Echo/tree/main). Commands below were tested at [50d9eb5](https://github.com/iWeslie/Echo/commit/50d9eb50052f113b2eeaa352e8ad24ce53c5e63f). **A packaged copy of Echo already includes Python, its libraries and the media tools.** People installing an app bundle just need to download the speech models they plan to use.

## Build a standalone copy

Use an Apple silicon Mac with macOS 27 or later, Xcode 27 with command line tools selected, and Homebrew at its standard Apple silicon prefix. Start with an empty directory. If you already cloned Echo, skip the first command. The dependency sync installs a separate Python 3.12 environment. The FFmpeg step builds the included source archive. Both steps can take several minutes.

```sh
git clone https://github.com/iWeslie/Echo.git
cd Echo
brew install xcodegen uv opus
(cd Engine && uv sync --python 3.12 --extra studio --frozen)
python3 Scripts/build_ffmpeg.py
python3 Scripts/package.py --ad-hoc-sign --data-root "" --dmg
python3 Scripts/verify_package.py
```

Look for `Build/Echo.app` and the versioned arm64 disk image in `Build/`. A successful verification includes `relocated_http_health` set to `ok`, `empty_data_root` set to `true` and a valid signature after runtime checks. It starts the bundled engine without using the developer's Python environment. It does not record audio, open the GUI or test recognition.

The package uses an ad hoc signature and has no Apple notarization. Updates can require granting permissions again. The empty data-root argument is important. It lets a new user store data in `~/Library/Application Support/Echo`, independent of the source tree. Avoid installing this build over another copy with the same bundle identifier. To inspect the app on a new Mac, open the verified copy, follow the [first-run instructions](../README.md#setup) and download the models before going offline.

## Develop locally

Open `Echo.xcodeproj` and use the Echo scheme in Debug after the dependency sync. Debug uses `com.weslie.echo.dev`, its own macOS permissions, and the engine in `Engine/.venv`. Keep experiments in `Build/TestData/`. For a standalone shell, set both variables before launching tools.

```sh
export ECHO_DATA="$PWD/Build/TestData"
export HF_HOME="$ECHO_DATA/models/huggingface"
```

Use [the contribution guide](../CONTRIBUTING.md) for a silent engine check and the native test instructions. Hosts with `Tools/test_native.py` run that helper from the repository root. Read the checkout's [agent instructions](../AGENTS.md) before automating a build. A suitable first task for an agent is “Check my build prerequisites, list missing tools and stop before installation.”

## Find the implementation

| Area | Source |
|---|---|
| SwiftUI scenes, shortcuts and text insertion | [App](../Echo/App/), [Dictation](../Echo/Features/Dictation/), [Services](../Echo/Services/) |
| Metal waveform | [Echo waveform](../Echo/HUD/) · Open the Glow Tuner with ⌥⌘G. Committing changes affects other Echo builds on the same Mac. |
| Speech recognition and synthesis | [Local engine](../Engine/echo/), [model catalog](../Engine/echo/models.py) |
| Custom voices and training | [Voices](../Echo/Features/Voices/), [Studio](../Echo/Features/Studio/) |
| HTTP and WebSocket clients | [Contracts](../Contracts/README.md), [Python SDK](../SDK/Python/README.md) |
| Packaging | [Scripts](../Scripts/), [third-party notices](Licenses/THIRD_PARTY.md) |

Use the SDK from this checkout. From the repository root, `Engine/.venv/bin/python -m pip` may be unavailable in a uv-managed environment. Use `uv pip install --python Engine/.venv/bin/python -e ./SDK/Python` if you need the client. A running engine and its local authentication token are required. Keep tokens out of code, screenshots and issues.
