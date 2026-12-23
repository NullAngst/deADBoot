"""Phones from before Android 8, and what adb says at the end of a sideload."""

from pathlib import Path

import pytest

from deadboot import hostplatform, parsers
from deadboot.ops import DeviceOps, OpError
from deadboot.runner import Result
from test_reboot_unlock_waits import ScriptedOps, clock  # noqa: F401

TOOLBOX_LS = """\
drwxrwx--x root     sdcard_rw          2014-03-01 10:00 DCIM
-rw-rw---- root     sdcard_rw   123456 2014-03-01 10:01 my photo.jpg
lrwxrwxrwx root     root              2014-03-01 10:02 sdcard -> /storage/emulated/legacy
"""


def test_folder_listing_from_android_5_and_older():
    got = {e.name: e for e in parsers.parse_ls_la(TOOLBOX_LS)}
    assert set(got) == {"DCIM", "my photo.jpg", "sdcard"}
    assert got["DCIM"].is_dir and got["my photo.jpg"].size == 123456
    assert got["sdcard"].link_target == "/storage/emulated/legacy"


def test_installed_apps_without_show_versioncode(window):
    def answer(_serial, line):
        if "--show-versioncode" in line:
            return Result(1, "", "Error: Unknown option: --show-versioncode")
        if "list packages -3" in line:
            return Result(0, "package:org.example.app  installer=null\n", "")
        return None

    window.answer = answer
    page = window.tabs_by_name["Apps"].installed
    page.refresh()
    assert window.spin(lambda: page.table.rowCount() == 1)


@pytest.mark.parametrize("ending", ["Success", "No error", "Undefined error: 0"])
def test_sideload_that_ends_the_way_lineage_calls_fine(runner, clock, ending):  # noqa: F811
    hung_up = Result(1, "serving: 'rom.zip'  (~47%)", f"adb: failed to read command: {ending}")
    ops = ScriptedOps(runner, clock, [None], {"adb sideload /x/rom.zip": [hung_up]})
    assert ops.sideload("/x/rom.zip").ok


def test_sideload_that_never_started_is_a_failure(runner, clock):  # noqa: F811
    ops = ScriptedOps(runner, clock, [None], {"adb sideload /x/rom.zip": [
        Result(1, "", "adb: sideload connection failed: closed")]})
    assert not ops.sideload("/x/rom.zip").ok


def test_removed_packages_are_skipped_the_second_time(runner, monkeypatch):
    """pm list packages -u also lists what was already removed, so running a list again failed on all of it."""
    ops = DeviceOps(runner, "SER1")
    monkeypatch.setattr(ops, "dynamic_protected", set)
    monkeypatch.setattr(ops, "qshell", lambda cmd, *_a, **_k: "package:android\n" +
                        ("package:com.gone\n" if " -u" in cmd else ""))
    s = ops.debloat(["com.gone"], "remove", set())
    assert s.skipped == ["com.gone"] and not s.failed and not s.done


def test_debloat_without_a_package_list_is_an_error(runner, monkeypatch):
    """It used to count every package as not installed and report success."""
    ops = DeviceOps(runner, "SER1")
    monkeypatch.setattr(ops, "dynamic_protected", set)
    monkeypatch.setattr(ops, "qshell", lambda *_a, **_k: "")
    with pytest.raises(OpError, match="package list"):
        ops.debloat(["com.x"], "remove", set())


def test_flash_script_on_windows_survives_a_download_called_1(monkeypatch):
    monkeypatch.setattr(hostplatform, "IS_WINDOWS", True)
    argv = hostplatform.script_command(Path("C:/Users/me (x)/caiman-install (1)/flash-all.bat"))
    assert argv == ["cmd", "/c", ".\\flash-all.bat"]
