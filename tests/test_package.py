"""Portable app checks use tiny, synthetic wheel files and never launch a browser."""
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest
from PyInstaller.utils import hooks


SPEC = spec_from_file_location("package_check", Path(__file__).resolve().parents[1]/"scripts/build-check.py")
check = module_from_spec(SPEC)
SPEC.loader.exec_module(check)
NODE = "playwright/driver/node.exe"
CLI = "playwright/driver/package/cli.js"
BROWSERS = "playwright/driver/package/browsers.json"


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "ROOT", tmp_path)
    (tmp_path/"requirements-dev.txt").write_text("playwright==1.0\n")
    (tmp_path/"docs").mkdir()
    entries = {"Yuban/Yuban.exe": b"launcher", check.INTERNAL+"web/dist/index.html": b"test"}
    for name in ["README.md", "docs/assist-guide.md", "docs/personal-seller.md", "docs/reconcile.md",
                 "docs/vault.md", "docs/duty.md", "docs/login.md", "docs/live.md",
                 "docs/reception.md", "docs/fulfillment.md"]:
        (tmp_path/name).write_bytes(name.encode())
        entries["Yuban/"+name] = name.encode()
    entries["Yuban/QuickStart.txt"] = entries["Yuban/docs/assist-guide.md"]

    records, collected = [], []
    for name in sorted({NODE, CLI, "playwright/py.typed", *check.DRIVER_JSON}):
        path = tmp_path/name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = name.encode()
        path.write_bytes(data)
        records.append(SimpleNamespace(
            parts=Path(name).parts, suffix=path.suffix, size=len(data),
            hash=SimpleNamespace(mode="sha256", value=check.digest(BytesIO(data))),
            as_posix=lambda n=name: n, locate=lambda p=path: p))
        collected.append((str(path), str(Path(name).parent)))
        entries[check.INTERNAL+name] = data
    wheel = SimpleNamespace(version="1.0", files=records)
    monkeypatch.setattr(check, "distribution", lambda _: wheel)
    monkeypatch.setattr(hooks, "collect_data_files", lambda _: collected)
    return entries, collected


def verify(entries):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    with zipfile.ZipFile(buf) as archive:
        check.check_package(archive)


def test_verified_windows_driver_and_guides(files):
    entries, _ = files
    verify(entries)
    verify({name.replace("/", "\\"): data for name, data in entries.items()})


@pytest.mark.parametrize("name", [check.INTERNAL+NODE, check.INTERNAL+CLI, check.INTERNAL+BROWSERS,
                                   "Yuban/docs/login.md", "Yuban/docs/live.md", "Yuban/QuickStart.txt"])
def test_reject_changed_or_missing_release_files(files, name):
    entries, _ = files
    original = entries.pop(name)
    with pytest.raises(ValueError):
        verify(entries)
    entries[name] = b"x" * len(original)
    with pytest.raises(ValueError):
        verify(entries)


@pytest.mark.parametrize("name", [
    "playwright/driver/package/local.json", "playwright/driver/package/new.js",
    "playwright/driver/package/.local-browsers/chromium/chrome.exe",
    "playwright/driver/package/../node.exe", "playwright/driver/package/CLI.js",
    "playwright/driver/node.exe:stream", "playwright/driver/package/cli.js.",
    "web/dist/config.json", ".env", "sqlite.db-wal", "user_data/Default/History",
    "User Data/Default/Login Data", "Default/Local State", "private/notes.txt",
    "other-browser.exe", "exports/orders.csv", "backup.yuban",
])
def test_driver_is_not_a_blanket_exception_for_local_files(files, name):
    entries, _ = files
    entries[check.INTERNAL+name] = b"private"
    with pytest.raises(ValueError):
        verify(entries)


def test_hook_ignores_nothing_extra_and_checks_installed_bytes(files, tmp_path):
    _, sources = files
    extra = tmp_path/"playwright/driver/local.js"
    extra.write_bytes(b"untracked")
    sources.append((str(extra), "playwright/driver"))
    with pytest.raises(ValueError):
        check.playwright_manifest()
    sources.pop()
    (tmp_path/CLI).write_bytes(b"modified")
    with pytest.raises(ValueError):
        check.playwright_manifest()
