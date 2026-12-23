import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "extension" / "manifest.json").read_text())
BROAD = {"https://*/*", "http://*/*", "<all_urls>", "*://*/*"}


def test_manifest_uses_narrow_store_permissions():
    assert MANIFEST["manifest_version"] == 3
    assert set(MANIFEST["permissions"]) == {"storage", "activeTab", "scripting"}
    hosts = set(MANIFEST["host_permissions"])
    assert hosts.isdisjoint(BROAD)
    assert "https://jobpilot-six-indol.vercel.app/*" in hosts
    assert "https://jobs.ashbyhq.com/*" in hosts
    assert "https://jobs.lever.co/*" in hosts
    assert "http://localhost:3000/*" in MANIFEST["optional_host_permissions"]
    assert "http://localhost:3000/*" not in hosts
    matches = [pattern for script in MANIFEST["content_scripts"] for pattern in script["matches"]]
    assert set(matches).isdisjoint(BROAD)
    assert "https://jobpilot-six-indol.vercel.app/quick-finish*" in matches
    assert "http://localhost:3000/quick-finish*" in matches
    assert any(script["js"] == ["web-bridge.js"] for script in MANIFEST["content_scripts"])
    assert MANIFEST["externally_connectable"]["matches"] == [
        "https://jobpilot-six-indol.vercel.app/*",
        "http://localhost:3000/*",
    ]


def test_manifest_icons_exist():
    for size in ("16", "32", "48", "128"):
        relative = MANIFEST["icons"][size]
        path = ROOT / "extension" / relative
        assert path.is_file(), relative
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert MANIFEST["action"]["default_icon"][size] == relative


def test_pack_extension_zip_has_manifest_at_root():
    import subprocess

    subprocess.check_call(["bash", str(ROOT / "scripts" / "pack-extension.sh")], cwd=ROOT)
    archive_path = ROOT / "dist" / "jobpilot-extension.zip"
    assert archive_path.is_file()
    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())
    assert "manifest.json" in names
    assert "background.js" in names
    assert "content.js" in names
    assert "web-bridge.js" in names
    assert "popup.html" in names
    assert "popup.js" in names
    assert "icons/icon16.png" in names
    assert "icons/icon128.png" in names
    assert "STORE_LISTING.md" not in names
    assert not any(name.startswith("extension/") for name in names)
