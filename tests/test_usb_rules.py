"""The udev rules file deADBoot shows."""

import shutil
import subprocess

import pytest

from deadboot import usbhelp


def test_no_rule_ends_in_a_comment():
    """udev only knows comments on their own line. It dropped every rule in the file."""
    lines = usbhelp.rules_file_content("plugdev").splitlines()
    rules = [ln for ln in lines if not ln.startswith("#")]
    assert len(rules) == len(usbhelp.VENDORS) and not any("#" in ln for ln in rules)


def test_udev_accepts_the_file(tmp_path):
    if not shutil.which("udevadm") or subprocess.run(["udevadm", "verify", "--help"], capture_output=True).returncode:
        pytest.skip("needs udevadm verify (systemd 254 or newer)")
    f = tmp_path / "51-android.rules"
    f.write_text(usbhelp.rules_file_content("root"))
    r = subprocess.run(["udevadm", "verify", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_opensuse_group():
    assert usbhelp.rules_group(None, "zypper") == "adbusers"
    assert usbhelp.rules_group(None, "apt") == "plugdev"
