"""The Android TV tab's work against a real Android TV emulator, connected over TCP like a box on the network.
CI only: same environment as test_emulator.py."""

import os
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytestmark = pytest.mark.skipif(os.environ.get("DEADBOOT_EMULATOR") != "1", reason="emulator tests run in CI")

from deadboot import apkinstall, parsers  # noqa: E402
from deadboot.actionlog import ActionLog  # noqa: E402
from deadboot.ops import DeviceOps  # noqa: E402
from deadboot.runner import Runner  # noqa: E402
from deadboot.settings import Settings  # noqa: E402
from deadboot.tools import Tools  # noqa: E402
from deadboot.tvconnect import TvConnector  # noqa: E402

APKS = Path(os.environ.get("DEADBOOT_TEST_APKS", "test-apks"))
TV_APP, PHONE_APP = "dev.deadboot.tvapp", "dev.deadboot.phoneapp"


@pytest.fixture(scope="module")
def runner():
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    runner = Runner(Tools(Settings()), ActionLog())
    runner.app = app
    return runner


@pytest.fixture(scope="module")
def tv(runner):
    """The emulator's adb port is 5555 on this machine, the one a TV listens on."""
    said = []
    res = TvConnector(runner, threading.Event(), said.append).connect("127.0.0.1")
    assert res.ok, res.text
    assert res.serial == "127.0.0.1:5555", res
    return DeviceOps(runner, res.serial)


def foreground(ops):
    return ops.qshell("dumpsys activity activities")


def test_it_is_recognized_as_a_tv(tv):
    assert parsers.is_tv(tv.qshell("pm list features"))
    assert tv.abi_list()


def test_push_install_and_open_a_tv_app_and_a_phone_app(tv):
    groups = apkinstall.split_by_app([APKS / "tvapp.apk", APKS / "phoneapp.apk"])
    assert len(groups) == 2
    for group, package, launcher in zip(groups, (TV_APP, PHONE_APP), (True, False)):
        done = apkinstall.install_app(tv, group, reinstall=True, grant=False)
        assert done.result.ok, done.result.text
        assert (done.app.package, done.app.tv_launcher) == (package, launcher)
        assert tv.package_installed(package)
        # What the tab tells the person about the home screen has to match what this TV's launcher would list.
        listed = tv.qshell("cmd package query-activities --brief -a android.intent.action.MAIN "
                           "-c android.intent.category.LEANBACK_LAUNCHER")
        assert (package in listed) is launcher, listed
        r = tv.launch_app(package, tv=True)
        assert r.ok, r.text
        assert package in foreground(tv)


def test_an_app_for_another_cpu_is_not_sent(tv, tmp_path):
    import shutil
    import zipfile
    apk = tmp_path / "other.apk"
    shutil.copy(APKS / "tvapp.apk", apk)
    with zipfile.ZipFile(apk, "a") as zf:
        zf.writestr("lib/riscv64/libx.so", b"x")
    done = apkinstall.install_app(tv, [apk], reinstall=True)
    assert done.wrong_cpu and "riscv64" in done.wrong_cpu


def test_updating_keeps_the_app(tv):
    done = apkinstall.install_app(tv, [APKS / "tvapp.apk"], reinstall=True)
    assert done.result.ok, done.result.text
    assert tv.uninstall(TV_APP, keep_data=False).ok and not tv.package_installed(TV_APP)
