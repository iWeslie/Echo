#!/usr/bin/env python3
"""Bring Echo/Resources/Localizable.xcstrings in line with the interface text in the source.

The compiler writes every localizable string it meets to .stringsdata files; this builds the
app once and syncs the catalog from them, which adds new strings and drops unused ones.

  python3 Tools/sync_string_catalog.py           update the catalog
  python3 Tools/sync_string_catalog.py --check   exit 1 if the catalog would change
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "Echo/Resources/Localizable.xcstrings"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--derived-data", type=Path, help="Reuse a build folder instead of a temporary one")
    args = parser.parse_args()
    temporary = None if args.derived_data else Path(tempfile.mkdtemp(prefix="echo-strings-"))
    derived = args.derived_data or temporary
    try:
        subprocess.run(
            ["xcodebuild", "-project", "Echo.xcodeproj", "-scheme", "Echo", "-configuration", "Debug",
             "-destination", "platform=macOS,arch=arm64", "-derivedDataPath", str(derived),
             "CODE_SIGNING_ALLOWED=NO", "build"],
            cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
        data = sorted(str(p) for p in derived.rglob("*.stringsdata") if "Echo.build" in p.parts)
        if not data:
            raise SystemExit("The build produced no .stringsdata files")
        target = CATALOG
        if args.check:
            # The tool pairs a catalog with the strings table of the same name, so the copy
            # keeps the file name.
            target = derived / "StringCatalogCheck" / CATALOG.name
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(CATALOG, target)
        command = ["xcrun", "xcstringstool", "sync", str(target)]
        for path in data:
            command += ["--stringsdata", path]
        subprocess.run(command, check=True)
        before = set(json.loads(CATALOG.read_text())["strings"]) if args.check else None
        after = json.loads(target.read_text())["strings"]
        stale = sorted(k for k, v in after.items() if v.get("extractionState") == "stale")
        if args.check:
            missing = sorted(set(after) - before)
            unused = sorted(before - set(after)) + stale
            for key in missing:
                print("missing:", key)
            for key in unused:
                print("unused:", key)
            print(f"{len(after)} strings; {len(missing)} missing, {len(unused)} unused")
            return 1 if missing or unused else 0
        print(f"{len(after)} strings in {CATALOG.relative_to(ROOT)}; {len(stale)} stale")
        return 0
    finally:
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
