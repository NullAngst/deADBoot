"""Reading an APK: the manifests in fixtures/ were written by aapt2 and aapt."""

import zipfile

from conftest import FIX
from deadboot import apkinfo


def make_apk(path, manifest="manifest_tv_aapt2.bin", libs=()):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", (FIX / manifest).read_bytes() if manifest else b"junk")
        for abi in libs:
            zf.writestr(f"lib/{abi}/libx.so", b"x")
    return path


def test_a_tv_app(tmp_path):
    info = apkinfo.read_apk(make_apk(tmp_path / "a.apk", libs=("armeabi-v7a", "arm64-v8a")))
    assert info.package == "dev.deadboot.tvapp"
    assert info.tv_launcher and not info.phone_launcher
    assert info.abis == {"armeabi-v7a", "arm64-v8a"}


def test_a_phone_app(tmp_path):
    info = apkinfo.read_apk(make_apk(tmp_path / "a.apk", "manifest_phone_aapt.bin"))
    assert info.package == "dev.deadboot.phoneapp"
    assert info.phone_launcher and not info.tv_launcher and not info.abis


def test_names_stored_as_utf8():
    """Both tools above write UTF-16. The format allows UTF-8 as well, with short and long length fields."""
    import struct
    names = ["manifest", "package", "org.example." + "x" * 200, apkinfo.TV_LAUNCHER]
    body, offsets = b"", []
    for n in names:
        offsets.append(len(body))
        size = bytes([0x80 | len(n) >> 8, len(n) & 0xFF]) if len(n) > 127 else bytes([len(n)])
        body += size + size + n.encode() + b"\0"
    body += b"\0" * (-len(body) % 4)
    start = 28 + 4 * len(names)
    pool = struct.pack("<HHIIIIII", 1, 28, start + len(body), len(names), 0, 1 << 8, start, 0) + \
        struct.pack(f"<{len(names)}I", *offsets) + body
    none = 0xFFFFFFFF
    element = struct.pack("<HHIII", 0x0102, 16, 56, 1, none) + struct.pack("<IIHHHHHH", none, 0, 20, 20, 1, 0, 0, 0) + \
        struct.pack("<IIIHBBI", none, 1, 2, 8, 0, 3, 2)
    data = struct.pack("<HHI", 3, 8, 8 + len(pool) + len(element)) + pool + element
    info = apkinfo.read_manifest(data)
    assert info.package == names[2] and info.tv_launcher and not info.phone_launcher


def test_files_that_cannot_be_read_give_empty_answers(tmp_path):
    good = (FIX / "manifest_tv_aapt2.bin").read_bytes()
    broken = make_apk(tmp_path / "junk.apk", None, libs=("arm64-v8a",))
    assert apkinfo.read_apk(broken) == apkinfo.ApkInfo(abis={"arm64-v8a"})
    for cut in range(8, len(good), 37):         # a manifest that ends anywhere must not raise
        with zipfile.ZipFile(tmp_path / "cut.apk", "w") as zf:
            zf.writestr("AndroidManifest.xml", good[:cut])
        apkinfo.read_apk(tmp_path / "cut.apk")
    (tmp_path / "text.apk").write_text("not a zip")
    assert apkinfo.read_apk(tmp_path / "text.apk") == apkinfo.ApkInfo()
    assert apkinfo.read_apk(tmp_path / "missing.apk") == apkinfo.ApkInfo()
