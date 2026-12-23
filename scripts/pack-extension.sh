#!/usr/bin/env bash
# Zip extension/ into dist/jobpilot-extension.zip with manifest.json at the zip root.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
python3 - "$ROOT" <<'PY'
import sys
import zipfile
from pathlib import Path

root = Path(sys.argv[1])
source = root / "extension"
out_dir = root / "dist"
out_dir.mkdir(parents=True, exist_ok=True)
out = out_dir / "jobpilot-extension.zip"
if out.exists():
    out.unlink()

skip_names = {".DS_Store", "STORE_LISTING.md"}
skip_suffixes = {".md"}

with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        if path.name in skip_names or path.name.startswith("."):
            continue
        if path.suffix.lower() in skip_suffixes:
            continue
        if "test" in path.parts:
            continue
        archive.write(path, path.relative_to(source).as_posix())

print(out)
PY
