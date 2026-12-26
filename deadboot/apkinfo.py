"""What an APK says about itself: its package name, the CPUs it has code for and where its icon shows up.

Reads just enough of the binary AndroidManifest.xml for that. aapt could tell more, but it is a separate download
that platform-tools doesn't include. Nothing here is needed to install an APK, so a file that can't be read gives
empty answers and Android has the last word.
"""

from __future__ import annotations

import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

PHONE_LAUNCHER = "android.intent.category.LAUNCHER"
TV_LAUNCHER = "android.intent.category.LEANBACK_LAUNCHER"

XML_FILE, STRING_POOL, START_ELEMENT = 0x0003, 0x0001, 0x0102
UTF8_FLAG = 1 << 8
TYPE_STRING = 3
NO_STRING = 0xFFFFFFFF


@dataclass
class ApkInfo:
    package: str = ""
    abis: set[str] = field(default_factory=set)     # empty: no native code, so it runs on any CPU
    tv_launcher: bool = False
    phone_launcher: bool = False
    readable: bool = False


def _pool(data: bytes, at: int) -> list[str]:
    header, _size, count, _styles, flags, start = struct.unpack_from("<2xHIIIII", data, at)
    out = []
    for i in range(count):
        pos = at + start + struct.unpack_from("<I", data, at + header + 4 * i)[0]
        if flags & UTF8_FLAG:
            pos += 2 if data[pos] & 0x80 else 1             # length in characters, not needed
            size = data[pos]
            pos += 1
            if size & 0x80:
                size = (size & 0x7F) << 8 | data[pos]
                pos += 1
            out.append(data[pos:pos + size].decode("utf-8", "replace"))
        else:
            size = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            if size & 0x8000:
                size = (size & 0x7FFF) << 16 | struct.unpack_from("<H", data, pos)[0]
                pos += 2
            out.append(data[pos:pos + 2 * size].decode("utf-16-le", "replace"))
    return out


def _package(data: bytes, at: int, strings: list[str]) -> str | None:
    """The package attribute when this element is <manifest>, else None."""
    header = struct.unpack_from("<H", data, at + 2)[0]
    body = at + header
    name, first, size, count = struct.unpack_from("<4xIHHH", data, body)
    if strings[name] != "manifest":
        return None
    for i in range(count):
        attr, raw, kind, value = struct.unpack_from("<4xII3xBI", data, body + first + i * size)
        if strings[attr] == "package":
            ref = raw if raw != NO_STRING else value if kind == TYPE_STRING else NO_STRING
            return strings[ref] if ref != NO_STRING else ""
    return ""


def read_manifest(data: bytes) -> ApkInfo:
    kind, header, total = struct.unpack_from("<HHI", data, 0)
    if kind != XML_FILE:
        raise ValueError("not a binary AndroidManifest.xml")
    info = ApkInfo(readable=True)
    strings: list[str] = []
    at = header
    while at + 8 <= min(total, len(data)):
        kind, _header, size = struct.unpack_from("<HHI", data, at)
        if size < 8:
            break
        if kind == STRING_POOL:
            strings = _pool(data, at)
        elif kind == START_ELEMENT:
            info.package = _package(data, at, strings) or ""
            break                           # <manifest> is the outermost element
        at += size
    # A category's name is only in the file when the manifest uses it.
    info.tv_launcher = TV_LAUNCHER in strings
    info.phone_launcher = PHONE_LAUNCHER in strings
    return info


def read_apk(path: Path) -> ApkInfo:
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            manifest = zf.read("AndroidManifest.xml")
    except (OSError, KeyError, RuntimeError, NotImplementedError, zipfile.BadZipFile):
        return ApkInfo()
    try:
        info = read_manifest(manifest)
    except (struct.error, IndexError, ValueError):
        info = ApkInfo()                    # some packers damage the manifest on purpose
    info.abis = {n.split("/")[1] for n in names if n.startswith("lib/") and n.count("/") == 2 and n.endswith(".so")}
    return info


def merge(infos: list[ApkInfo]) -> ApkInfo:
    """One app's split APKs as a whole."""
    return ApkInfo(next((i.package for i in infos if i.package), ""),
                   set().union(*(i.abis for i in infos)) if infos else set(),
                   any(i.tv_launcher for i in infos), any(i.phone_launcher for i in infos),
                   any(i.readable for i in infos))
