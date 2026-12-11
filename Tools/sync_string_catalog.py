#!/usr/bin/env python3
"""Bring Echo/Resources/Localizable.xcstrings in line with the interface text in the source.

The compiler writes every localizable string it meets to .stringsdata files; this builds the
app once and syncs the catalog from them, which adds new strings and drops unused ones.

The interface is written in Simplified Chinese in the code and translated to English in the
catalog. English is the app's fallback language, so the Chinese text has to be in the built
app as a table of its own: every string carries its Chinese as a finished `zh-Hans` version,
which this tool fills in. English for a new string is written by hand, in the catalog (Xcode
opens it as a table) and by the rules in Docs/Product/COPY-GLOSSARY.md.

  python3 Tools/sync_string_catalog.py           update the catalog; lists strings without English
  python3 Tools/sync_string_catalog.py --check   exit 1 if the catalog would change or lacks English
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


def dump(value, level=0):
    """The catalog as Xcode writes it, so a sync leaves no formatting changes behind."""
    pad = "  " * level
    if isinstance(value, dict):
        if not value:
            return "{\n\n" + pad + "}"
        rows = (pad + "  " + json.dumps(k, ensure_ascii=False) + " : " + dump(v, level + 1) for k, v in value.items())
        return "{\n" + ",\n".join(rows) + "\n" + pad + "}"
    if isinstance(value, list):
        if not value:
            return "[\n\n" + pad + "]"
        return "[\n" + ",\n".join(pad + "  " + dump(v, level + 1) for v in value) + "\n" + pad + "]"
    return json.dumps(value, ensure_ascii=False)


def complete(catalog):
    """Drop unused strings and give every string its finished Chinese version.
    Returns the strings that still have no English."""
    strings = catalog["strings"]
    for key in [k for k, v in strings.items() if v.get("extractionState") == "stale"]:
        del strings[key]
    untranslated = []
    for key, entry in strings.items():
        if not key:
            continue
        versions = entry.setdefault("localizations", {})
        chinese = versions.setdefault("zh-Hans", {"stringUnit": {"state": "translated", "value": key}})
        if "stringUnit" in chinese:
            chinese["stringUnit"]["state"] = "translated"
        # A string whose Chinese differs from its key: once that Chinese is finished, the
        # next sync drops this mark, so drop it now and keep the file stable.
        if entry.get("extractionState") == "extracted_with_value":
            del entry["extractionState"]
        if "en" not in versions:
            untranslated.append(key)
        entry["localizations"] = dict(sorted(versions.items()))
    return untranslated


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
        before = CATALOG.read_text() if args.check else None
        catalog = json.loads(target.read_text())
        untranslated = complete(catalog)
        after = catalog["strings"]
        for key in untranslated:
            print("no English:", key)
        if args.check:
            was = json.loads(before)["strings"]
            missing = sorted(set(after) - set(was))
            unused = sorted(set(was) - set(after))
            changed = sorted(k for k in set(after) & set(was) if after[k] != was[k])
            for key in missing:
                print("missing:", key)
            for key in unused:
                print("unused:", key)
            for key in changed:
                print("out of date:", key)
            print(f"{len(after)} strings; {len(missing)} missing, {len(unused)} unused, {len(changed)} out of date, "
                  f"{len(untranslated)} without English")
            return 1 if missing or unused or changed or untranslated else 0
        CATALOG.write_text(dump(catalog))
        print(f"{len(after)} strings in {CATALOG.relative_to(ROOT)}; {len(untranslated)} without English")
        return 0
    finally:
        if temporary:
            shutil.rmtree(temporary, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
