"""Build an LGPL-only, relocatable FFmpeg from the exact included upstream source."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "8.0.1"
BUILD = ROOT/"Build/ffmpeg"
PREFIX = ROOT/"Build/ffmpeg-runtime"
if not Path("/opt/homebrew/opt/opus/COPYING").exists(): raise SystemExit("Opus is missing: brew install opus")
BUILD.mkdir(parents=True,exist_ok=True)
archive = ROOT/f"Docs/Licenses/ffmpeg-{VERSION}.tar.xz"
if not archive.exists():
    subprocess.run(["curl","-fL","--retry","3","-o",str(archive),f"https://ffmpeg.org/releases/ffmpeg-{VERSION}.tar.xz"],check=True)
source = BUILD/f"ffmpeg-{VERSION}"
if not source.exists():
    with tarfile.open(archive) as tar:
        # The system python3 that ships with Xcode (3.9.6) has no extraction filters yet.
        if hasattr(tarfile,"data_filter"): tar.extractall(BUILD,filter="data")
        else: tar.extractall(BUILD)
args = ["./configure",f"--prefix={PREFIX}","--enable-shared","--disable-static","--disable-gpl","--disable-nonfree",
        "--disable-autodetect","--disable-doc","--disable-debug","--disable-network","--disable-devices",
        "--disable-ffplay","--enable-videotoolbox","--enable-audiotoolbox","--enable-pthreads",
        "--extra-cflags=-mmacosx-version-min=14.0","--extra-ldflags=-mmacosx-version-min=14.0"]
env = dict(os.environ,MACOSX_DEPLOYMENT_TARGET="14.0")
subprocess.run(args,cwd=source,env=env,check=True)
subprocess.run(["make","-j6"],cwd=source,env=env,check=True)
subprocess.run(["make","install"],cwd=source,env=env,check=True)
license_text = subprocess.check_output([str(PREFIX/"bin/ffmpeg"),"-L"],text=True,stderr=subprocess.STDOUT)
assert "Lesser General Public License" in license_text and "GNU General Public License (GPL)" not in license_text
shutil.copy2(source/"COPYING.LGPLv2.1",ROOT/"Docs/Licenses/FFmpeg-LGPLv2.1.txt")
# The app also bundles Homebrew's Opus beside FFmpeg; its licence text ships with it.
opus_license = Path("/opt/homebrew/opt/opus/COPYING")
if not opus_license.exists(): raise SystemExit("Opus is missing: brew install opus")
shutil.copy2(opus_license,ROOT/"Docs/Licenses/Opus-BSD.txt")
# Record the prefix relative to the checkout, so the manifest is the same on every Mac.
recorded = [item.replace(str(ROOT)+"/","") for item in args]
manifest = dict(version=VERSION,source_url=f"https://ffmpeg.org/releases/ffmpeg-{VERSION}.tar.xz",
                source_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),configure=recorded,changes="No upstream source modifications",license="LGPL-2.1-or-later")
(ROOT/"Docs/Licenses/ffmpeg-build.json").write_text(json.dumps(manifest,indent=2))
print("PASS: LGPL-only FFmpeg and exact corresponding source are ready",flush=True)
