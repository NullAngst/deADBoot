"""Downloads that break off, and replacing platform-tools without losing the working copy."""

import io

import pytest

from deadboot import downloads, hostplatform


class Reply(io.BytesIO):
    def __init__(self, body, length):
        super().__init__(body)
        self.headers = {"Content-Length": str(length)}


def test_a_download_that_breaks_off_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads.urllib.request, "urlopen", lambda *_a, **_k: Reply(b"half", 8))
    with pytest.raises(downloads.DownloadError, match="4 of 8 bytes"):
        downloads.download("https://example.org/x", tmp_path / "x")
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def installed(tmp_path):
    target = tmp_path / "data" / "platform-tools"
    target.mkdir(parents=True)
    (target / "adb").write_text("old")
    return target


def test_a_bad_zip_keeps_the_working_tools(installed, tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    with pytest.raises(Exception):
        downloads._extract_zip(bad, installed)
    assert (installed / "adb").read_text() == "old"


def test_new_tools_replace_the_old_ones(installed, make_zip):
    stopped = []
    downloads._extract_zip(make_zip("pt.zip", {"platform-tools/adb": "new", "platform-tools/fastboot": "new"}),
                           installed, lambda: stopped.append((installed / "adb").read_text()))
    assert stopped == ["old"]                       # adb is stopped while the old copy is still in place
    assert (installed / "adb").read_text() == "new"
    assert [p.name for p in installed.parent.iterdir()] == ["platform-tools"]


def test_a_zip_without_a_top_folder(installed, make_zip):
    downloads._extract_zip(make_zip("sc.zip", {"scrcpy": "x", "adb": "new"}), installed)
    assert sorted(p.name for p in installed.iterdir()) == ["adb", "scrcpy"]


def test_tools_in_use_are_reported(installed, make_zip, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(downloads.time, "sleep", lambda _s: None)
    monkeypatch.setattr(Path, "rename", lambda *_a: (_ for _ in ()).throw(PermissionError("in use")))
    with pytest.raises(downloads.DownloadError, match="in use"):
        downloads._extract_zip(make_zip("pt.zip", {"platform-tools/adb": "new"}), installed)
    assert (installed / "adb").read_text() == "old"


def test_x86_phone_never_gets_the_x86_64_apk():
    assets = [{"name": n} for n in ("app-arm64-v8a.apk", "app-x86_64.apk", "app.apk")]
    assert downloads.pick_asset(assets, r"\.apk$", "x86", True)["name"] == "app.apk"
    assert downloads.pick_asset(assets, r"\.apk$", "x86_64", True)["name"] == "app-x86_64.apk"


def test_checksum_line_must_name_the_exact_file(monkeypatch):
    listing = f"{'a' * 64}  other-app.apk\n{'b' * 64}  ./app.apk\n"
    monkeypatch.setattr(downloads, "get_text", lambda _u: listing)
    got = downloads._project_checksum([{"name": "SHA256SUMS", "browser_download_url": "u"}], "app.apk")
    assert got == "b" * 64


def test_the_cache_folder_setting_is_used(tmp_path):
    default = hostplatform.cache_dir()
    try:
        hostplatform.use_cache_dir(str(tmp_path / "elsewhere"))
        assert hostplatform.cache_dir() == tmp_path / "elsewhere"
    finally:
        hostplatform.use_cache_dir("")
    assert hostplatform.cache_dir() == default
