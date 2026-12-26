"""Installs what the person picked, one app at a time: a single APK, a set of split APKs, or a bundle with OBB data."""

from __future__ import annotations

import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import apkinfo
from .apkinfo import ApkInfo
from .ops import DeviceOps
from .runner import Result

BUNDLES = (".apks", ".xapk")
ARM32 = {"armeabi-v7a", "armeabi"}


@dataclass
class Outcome:
    result: Result
    obbs: list[tuple[str, bool]] = field(default_factory=list)      # (file name, pushed)
    app: ApkInfo = field(default_factory=ApkInfo)
    wrong_cpu: str = ""         # set when nothing was sent, since the app has no code for this device's CPU


def unpack_bundle(path: Path, tmp: Path) -> tuple[list[str], list[Path]]:
    """.apks / .xapk bundles are zips of split APKs (xapk may carry OBB data). Returns (apks, obb files)."""
    with zipfile.ZipFile(path) as zf:
        zf.extractall(tmp)
    apks = sorted(str(p) for p in tmp.rglob("*.apk"))
    obbs = sorted(tmp.rglob("*.obb"))
    return apks, obbs


def split_by_app(paths: list[Path]) -> list[list[Path]]:
    """Group the picked files by the app they belong to. adb takes several APKs in one install only as the parts
    of one app. A bundle is an app of its own. APKs that can't be read stay together, as one app's parts."""
    groups: dict[str, list[Path]] = {}
    for p in paths:
        key = f"bundle {p}" if p.suffix.lower() in BUNDLES else apkinfo.read_apk(p).package
        groups.setdefault(key, []).append(p)
    return list(groups.values())


def cpu_problem(app: ApkInfo, supported: list[str]) -> str:
    """Why this app can't run on a device with these ABIs, or ''. Saves sending 100 MB over Wi-Fi to be told no."""
    if not app.abis or not supported or app.abis & set(supported):
        return ""
    text = (f"This download is for {', '.join(sorted(app.abis))}. This device only runs {', '.join(supported)} "
            "apps, so Android would refuse it. Nothing was sent.")
    if set(supported) <= ARM32:
        text += ("\n\nIt runs a 32-bit system, like most streaming boxes, even when its chip is 64-bit. Get the "
                 "armeabi-v7a build of the app (often called arm32, armv7 or 32-bit), or the universal one.")
    return text


def install_app(ops: DeviceOps, paths: list[Path], uninstall_first: str = "", **opts) -> Outcome:
    """Install one app from the files split_by_app put together."""
    apks: list[str] = []
    obbs: list[Path] = []
    tmp = Path(tempfile.mkdtemp(prefix="deadboot-bundle-"))
    try:
        for i, p in enumerate(paths):
            if p.suffix.lower() in BUNDLES:
                a, o = unpack_bundle(p, tmp / str(i))
                apks += a
                obbs += o
            else:
                apks.append(str(p))
        if not apks:
            raise RuntimeError("There are no APKs in that bundle.")
        app = apkinfo.merge([apkinfo.read_apk(Path(a)) for a in apks])
        problem = cpu_problem(app, ops.abi_list())
        if problem:
            return Outcome(Result(1, "", problem), app=app, wrong_cpu=problem)
        if uninstall_first:                 # only once the APKs are known to be there
            ops.uninstall(uninstall_first, keep_data=False)
        r = ops.install(apks, **opts)
        pushed = []
        if r.ok:
            for obb in obbs:
                # The full target path: adb creates missing folders for a file, not for "folder/".
                sent = ops.push(str(obb), f"/sdcard/Android/obb/{obb.parent.name}/{obb.name}")
                pushed.append((obb.name, sent.ok))
        return Outcome(r, pushed, app)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
