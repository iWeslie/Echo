"""Build a relocatable native app with embedded Python and the included LGPL FFmpeg."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "Build"


def run(args, **kwargs):
    return subprocess.run([str(x) for x in args], check=True, **kwargs)


def local_signing_arguments():
    # The fixed local signing identity never lives in the repository; point
    # ECHO_SIGNING_DIR at the existing .signing folder to keep TCC grants stable.
    configuration = Path(os.environ.get("ECHO_SIGNING_DIR", ROOT / ".signing")) / "identity.json"
    if not configuration.exists():
        raise RuntimeError(
            "No signing identity at " + str(configuration.parent) + ". The fixed local identity "
            "stays on its owner's Mac; on any other Mac pass --ad-hoc-sign."
        )
    identity = json.loads(configuration.read_text())

    def signing_file(value):
        path = Path(value)
        if not path.is_file():
            path = configuration.parent / path.name
        if not path.is_file():
            raise RuntimeError("A required file for the fixed local Echo identity is missing")
        return path

    # Keep the private key in an isolated local keychain. Never print its password,
    # including in CalledProcessError's command representation.
    password = signing_file(identity["password_file"]).read_text().strip()
    keychain = str(signing_file(identity["keychain"]))
    result = subprocess.run(
        ["security", "unlock-keychain", "-p", password, keychain],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if result.returncode:
        raise RuntimeError("Could not unlock the local Echo signing keychain")
    return ["--sign", identity["name"], "--keychain", keychain]


def sign_app(app, ad_hoc=False):
    if ad_hoc:
        # No fixed identity: the signature is tied to this exact build, so macOS asks for
        # the microphone, input monitoring and accessibility again after every update.
        run(["codesign", "--force", "--sign", "-", "--entitlements",
             ROOT / "Echo/Support/Echo.entitlements", app])
        return
    identity = local_signing_arguments()
    command = ["codesign", "--force", *identity, "--entitlements",
               ROOT / "Echo/Support/Echo.entitlements", app]
    attempt = subprocess.run(command, capture_output=True, text=True)
    if attempt.returncode == 0:
        return
    if "no identity found" not in attempt.stderr:
        raise RuntimeError(attempt.stderr.strip())

    # A migrated keychain can be unlocked and still be invisible to codesign's
    # identity lookup. Make it discoverable only while signing this bundle.
    search = ["security", "list-keychains", "-d", "user"]
    keychain = identity[-1]
    previous = shlex.split(subprocess.check_output(search, text=True))
    if keychain in previous:
        raise RuntimeError(attempt.stderr.strip())
    run([*search, "-s", *previous, keychain])
    try:
        run(command)
    finally:
        current = shlex.split(subprocess.check_output(search, text=True))
        run([*search, "-s", *(item for item in current if item != keychain)])


def dependencies(binary):
    output = subprocess.check_output(["otool", "-L", str(binary)], text=True)
    return [line.strip().split(" (")[0] for line in output.splitlines()[1:]]


def bundle_ffmpeg(resources):
    binaries = resources / "Bin"
    libraries = resources / "Libraries"
    binaries.mkdir(exist_ok=True)
    libraries.mkdir(exist_ok=True)
    queue = []
    processed = set()
    for name in ["ffmpeg", "ffprobe"]:
        target = binaries / name
        source = ROOT/"Build/ffmpeg-runtime/bin"/name
        if not source.exists(): raise RuntimeError("Run Scripts/build_ffmpeg.py first")
        shutil.copy2(source, target)
        queue.append(target)
    opus = ROOT / "Build/ffmpeg-runtime/lib/libopus.0.dylib"
    if not opus.exists():
        opus = Path("/opt/homebrew/lib/libopus.0.dylib")
    opus = Path(os.environ.get("ECHO_OPUS", opus))
    target = libraries / "libopus.0.dylib"
    shutil.copy2(opus.resolve(strict=True), target)
    queue.append(target)
    while queue:
        binary = queue.pop(0)
        if binary in processed:
            continue
        processed.add(binary)
        for source in dependencies(binary):
            # The prebuilt runtime may still name libraries by the absolute path it
            # was built at; always take them from this checkout's Build/ffmpeg-runtime.
            local = ROOT / "Build/ffmpeg-runtime/lib" / Path(source).name
            if "/ffmpeg-runtime/lib/" in source and local.exists():
                original = local.resolve(strict=True)
            elif source.startswith(("/opt/homebrew/", "/usr/local/")):
                original = Path(source).resolve(strict=True)
            else:
                continue
            target = libraries / original.name
            if not target.exists():
                shutil.copy2(original, target)
                queue.append(target)
            replacement = (
                "@loader_path/"
                if binary.parent == libraries
                else "@loader_path/../Libraries/"
            ) + target.name
            run(
                ["install_name_tool", "-change", source, replacement, binary],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        if binary.parent == libraries:
            run(
                ["install_name_tool", "-id", "@loader_path/" + binary.name, binary],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    return len(processed)


def check_tone(path):
    """A second of silence for the bundled ffprobe to read; the repository ships no audio."""
    import wave
    with wave.open(str(path), "wb") as tone:
        tone.setnchannels(1)
        tone.setsampwidth(2)
        tone.setframerate(16000)
        tone.writeframes(bytes(32000))
    return path


def missing_prerequisites(reuse_runtime):
    """What a fresh checkout still needs before packaging, each with the command that provides it."""
    missing = []
    if not shutil.which("xcodegen"):
        missing.append("XcodeGen: brew install xcodegen")
    if reuse_runtime and (OUT / "Echo.app/Contents/Resources/Runtime").exists():
        return missing
    if not (ROOT / "Engine/.venv/pyvenv.cfg").exists():
        missing.append("the engine environment: (cd Engine && uv sync --python 3.12 --extra studio --frozen)")
    if not (ROOT / "Build/ffmpeg-runtime/bin/ffmpeg").exists():
        missing.append("the bundled FFmpeg: python3 Scripts/build_ffmpeg.py")
    if not (ROOT / "Build/ffmpeg-runtime/lib/libopus.0.dylib").exists() and not os.environ.get("ECHO_OPUS") \
            and not Path("/opt/homebrew/lib/libopus.0.dylib").exists():
        missing.append("Opus: brew install opus")
    return missing


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dmg", action="store_true")
    parser.add_argument("--reuse-runtime", action="store_true")
    parser.add_argument("--existing-project", action="store_true", help="Build the existing Xcode project without regenerating it")
    parser.add_argument("--build-version", help="Explicit monotonically increasing CFBundleVersion")
    parser.add_argument(
        "--data-root",
        default=str(ROOT / "Assets"),
        help="Folder the installed app keeps its data in; pass an empty string for ~/Library/Application Support/Echo",
    )
    parser.add_argument(
        "--ad-hoc-sign",
        action="store_true",
        help="Sign without the fixed local identity, for a Mac that does not have it",
    )
    parser.add_argument(
        "--bundle-identifier",
        help="Build under another bundle identifier, so the result shares no settings, "
        "keychain items or privacy grants with an installed Echo",
    )
    args = parser.parse_args()
    missing = missing_prerequisites(args.reuse_runtime)
    if missing:
        raise SystemExit("Packaging needs:\n" + "\n".join("  - " + item for item in missing))
    OUT.mkdir(exist_ok=True)
    if not args.existing_project:
        run(["xcodegen", "generate"], cwd=ROOT, stdout=subprocess.DEVNULL)
    with (OUT / "release-build.log").open("w") as log:
        run(
            [
                "xcodebuild",
                "-project",
                "Echo.xcodeproj",
                "-scheme",
                "Echo",
                "-configuration",
                "Release",
                "-derivedDataPath",
                "Build/release-build",
                "CODE_SIGNING_ALLOWED=NO",
                *(["PRODUCT_BUNDLE_IDENTIFIER=" + args.bundle_identifier] if args.bundle_identifier else []),
                "build",
            ],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    app = OUT / "Echo.app"
    reuse = args.reuse_runtime and (app / "Contents/Resources/Runtime").exists()
    built = OUT / "release-build/Build/Products/Release/Echo.app"
    if reuse:
        shutil.rmtree(app / "Contents/MacOS")
        shutil.copytree(built / "Contents/MacOS", app / "Contents/MacOS", symlinks=True)
        shutil.copy2(built / "Contents/Info.plist", app / "Contents/Info.plist")
        shutil.rmtree(app / "Contents/Resources/Engine", ignore_errors=True)
        # Every resource Xcode built (JSON lists, Assets.car, icons) must follow the
        # new binary; only the embedded runtime folders added below are reused.
        for item in (built / "Contents/Resources").iterdir():
            target = app / "Contents/Resources" / item.name
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            elif target.exists() or target.is_symlink():
                target.unlink()
            if item.is_dir() and not item.is_symlink():
                shutil.copytree(item, target, symlinks=True)
            else:
                shutil.copy2(item, target, follow_symlinks=False)
    else:
        if app.exists():
            shutil.rmtree(app)
        shutil.copytree(built, app, symlinks=True)
    resources = app / "Contents/Resources"
    resources.mkdir(exist_ok=True)
    shutil.copytree(
        ROOT / "Docs/Licenses",
        resources / "Licenses",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("ThirdPartyNotices", "THIRD_PARTY.md"),
    )
    shutil.copy2(ROOT / "Docs/Licenses/THIRD_PARTY.md", resources / "THIRD_PARTY.md")
    shutil.copytree(
        ROOT / "Engine/echo",
        resources / "Engine/echo",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    if not reuse:
        # Embed the same CPython build the engine's virtual environment was created from.
        venv = (ROOT / "Engine/.venv/pyvenv.cfg").read_text().splitlines()
        home = next(line.split("=", 1)[1].strip() for line in venv if line.startswith("home"))
        runtime = Path(home).resolve().parent
        shutil.copytree(
            runtime,
            resources / "Runtime",
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", "test", "tests"),
        )
        shutil.copytree(
            ROOT / "Engine/.venv/lib/python3.12/site-packages",
            resources / "PythonPackages",
            symlinks=True,
            ignore=shutil.ignore_patterns(
                "__pycache__", "tests", "test", "pytest", "_pytest", "pip"
            ),
        )
        count = bundle_ffmpeg(resources)
    else:
        count = len(list((resources / "Bin").iterdir())) + len(
            list((resources / "Libraries").iterdir())
        )
    (resources / "Bin").mkdir(exist_ok=True)
    run(["xcrun", "swiftc", "-O", "-target", "arm64-apple-macosx14.0", ROOT / "Helpers/SubtitleOCR/SubtitleOCR.swift", "-o", resources / "Bin/SubtitleOCR"])
    run(["codesign", "--force", "--sign", "-", resources / "Bin/SubtitleOCR"], stdout=subprocess.DEVNULL)
    info = app / "Contents/Info.plist"
    with info.open("rb") as f:
        metadata = plistlib.load(f)
    # Packaged apps never run from the repository; their data lives in --data-root.
    metadata.pop("EchoDevelopmentRoot", None)
    if args.data_root:
        metadata["EchoDataRoot"] = str(Path(args.data_root).expanduser().resolve())
    else:
        metadata.pop("EchoDataRoot", None)
    if args.build_version:
        if any(not component.isdigit() for component in args.build_version.split('.')):
            raise ValueError('Build version must contain only dot-separated digits')
        metadata['CFBundleVersion'] = args.build_version
    # The app icon is compiled by Xcode from Echo/Resources/AppIcon.icon
    # (Icon Composer) into Assets.car; CFBundleIconName comes from the build.
    with info.open("wb") as f:
        plistlib.dump(metadata, f)
    notices = ROOT / "Docs/Licenses/ThirdPartyNotices"
    if notices.exists():
        shutil.copytree(notices, resources / "ThirdPartyNotices", dirs_exist_ok=True)
    for binary in [] if reuse else resources.rglob("*"):
        if binary.is_symlink() or not binary.is_file():
            continue
        if binary.suffix in [".so", ".dylib"] or os.access(binary, os.X_OK):
            kind = subprocess.check_output(["file", "-b", str(binary)], text=True)
            if "Mach-O" in kind:
                run(
                    ["codesign", "--force", "--sign", "-", binary],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
    sign_app(app, ad_hoc=args.ad_hoc_sign)
    run(["codesign", "--verify", "--deep", "--strict", app])
    # Validate the embedded interpreter and library closure with the build environment removed.
    python_env = dict(
        os.environ,
        PYTHONPATH=str(resources / "PythonPackages") + ":" + str(resources / "Engine"),
        ECHO_DATA=str(OUT / "packaged-runtime-check"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    run(
        [
            resources / "Runtime/bin/python3.12",
            "-c",
            'import fastapi, soundfile, numpy, onnxruntime, mlx_lm, mlx_qwen3_asr, torch; import audio_separator; from echo.separation import local_separator; from echo.server import app; print("Embedded runtime imports passed")',
        ],
        env=python_env,
    )
    run(
        [
            resources / "Bin/ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            check_tone(OUT / "package-check.wav"),
        ],
        stdout=subprocess.DEVNULL,
    )
    print(f"Packaged {app}; bundled {count} ffmpeg binaries/libraries", flush=True)
    if args.dmg:
        staging = OUT / "dmg-content"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir()
        shutil.copytree(app, staging / "Echo.app", symlinks=True)
        os.symlink("/Applications", staging / "Applications")
        version = plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]
        dmg = OUT / f"Echo-{version}-arm64.dmg"
        if dmg.exists():
            dmg.unlink()
        run(
            [
                "hdiutil",
                "create",
                "-volname",
                "Echo",
                "-srcfolder",
                staging,
                "-format",
                "UDZO",
                dmg,
            ]
        )
        print(dmg, flush=True)


if __name__ == "__main__":
    main()
