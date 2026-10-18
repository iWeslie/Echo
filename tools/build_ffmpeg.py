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
BUILD = ROOT/".build/ffmpeg"
PREFIX = ROOT/".build/ffmpeg-runtime"
BUILD.mkdir(parents=True,exist_ok=True)
archive = ROOT/f"docs/licenses/ffmpeg-{VERSION}.tar.xz"
if not archive.exists():
    subprocess.run(["curl","-fL","--retry","3","-o",str(archive),f"https://ffmpeg.org/releases/ffmpeg-{VERSION}.tar.xz"],check=True)
source = BUILD/f"ffmpeg-{VERSION}"
if not source.exists():
    with tarfile.open(archive) as tar: tar.extractall(BUILD,filter="data")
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
shutil.copy2(source/"COPYING.LGPLv2.1",ROOT/"docs/licenses/FFmpeg-LGPLv2.1.txt")
shutil.copy2("/opt/homebrew/opt/opus/COPYING",ROOT/"docs/licenses/Opus-BSD.txt")
manifest = dict(version=VERSION,source_url=f"https://ffmpeg.org/releases/ffmpeg-{VERSION}.tar.xz",
                source_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),configure=args,changes="No upstream source modifications",license="LGPL-2.1-or-later")
(ROOT/"docs/licenses/ffmpeg-build.json").write_text(json.dumps(manifest,indent=2))
print("PASS: LGPL-only FFmpeg and exact corresponding source are ready",flush=True)
