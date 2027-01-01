"""Device operations shared by the tabs and by recipes.

Every operation runs through the runner. With planning=True nothing executes:
each command is recorded instead, which is how a recipe's plan and the
"show me the commands" view are produced from the same code that does the work.
"""

from __future__ import annotations

import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import debloat as debloat_mod
from . import apkinfo, hostplatform, packages, parsers
from .runner import Command, Result, remote_quote

ADB_MODES = {"device", "recovery", "sideload", "rescue"}
FASTBOOT_MODES = {"bootloader", "fastbootd"}
REBOOT_TARGETS = ("system", "bootloader", "fastbootd", "recovery", "sideload")
# fastboot errors that mean the phone dropped off USB mid-command. A reboot does that on purpose, and on
# Windows fastboot often reports it as a failed write before the phone has even started rebooting.
USB_DROPPED = re.compile(r"AdbWriteEndpointSync|AdbReadEndpointSync|semaphore timeout|write to device failed|"
                         r"status read failed|no such device|connection reset|protocol fault|"
                         r"failed to (?:read|write)", re.I)
# How adb sideload ends when recovery hangs up after reading what it needed. LineageOS's install pages list
# these as normal: https://wiki.lineageos.org/devices/raven/install/
SIDELOAD_HUNG_UP = re.compile(r"Total xfer|failed to read command: (?:Success|No error|Undefined error: 0)", re.I)
POLL_TIMEOUT_S = 30        # adb devices and fastboot devices answer in well under this unless adb is stuck
VISIBLE_WAIT_S = 30        # a phone that just rebooted can take this long to show up again
GONE_WAIT_S = 20           # how long a rebooting phone can take to drop off USB
SETTLE_S = 2.0             # pause after a phone reappears in fastboot, before the next command
CONFIRM_WAIT_S = 300       # time to answer the unlock or lock prompt on the phone
INSTALL_WAIT_S = 900       # after a sideload transfer, how long the phone may take to finish installing
RECOVERY_SEEN_S = 90       # after rebooting to recovery, how long to look for it before trusting the reboot

UNLOCK_PROMPT = """The phone is asking whether to unlock the bootloader.

1. Look at the phone. It shows a warning about unlocking the bootloader.
2. Press volume up or volume down until "Unlock the bootloader" is highlighted.
3. Press the power button once to select it.
4. The phone erases itself and comes back to the bootloader screen. That can take a minute.

deADBoot checks every few seconds and carries on by itself once the bootloader says it is unlocked. \
It waits up to 5 minutes. If you pick "Do not unlock", the step fails and you can Resume later."""

LOCK_PROMPT = """The phone is asking whether to lock the bootloader again.

1. Look at the phone. It shows a warning about locking the bootloader.
2. Press volume up or volume down until "Lock the bootloader" is highlighted.
3. Press the power button once to select it.
4. The phone erases itself and comes back to the bootloader screen.

deADBoot checks every few seconds and carries on by itself once the bootloader says it is locked. \
It waits up to 5 minutes."""

RECOVERY_HIDDEN_PROMPT = """deADBoot can't see the phone right now. That is normal in Lineage Recovery and most other \
recoveries: they keep adb off on their main menu. This step needs you to reboot recovery from the phone.

1. On the phone, in recovery, tap the back arrow (top left) until you are on the main menu: the screen \
with Apply update, Factory reset and Advanced. The volume keys move and power selects if touch doesn't work.
2. Tap Advanced.
3. Tap Reboot to recovery.
4. Wait for the phone to come back to the recovery main menu.
5. Click Continue here.

Why: after installing a ROM on an A/B phone, rebooting into recovery switches recovery to the slot the ROM \
went to. Add-ons such as MindTheGapps installed without that reboot can land on the wrong slot."""

SIDELOAD_PROMPT = """deADBoot is sending {name} to the phone.

1. Leave the phone alone and keep the cable plugged in.
2. The progress often stops around 47%. That is normal: the phone only reads the parts it needs.
3. If the phone says "Signature verification failed" and asks whether to install anyway, tap Yes. \
Add-ons such as MindTheGapps aren't signed with the ROM's key, so that warning is expected for them. \
Don't say Yes for the ROM itself.
4. Wait until the phone says "Install completed with status 0", or goes back to the recovery menu.

deADBoot carries on by itself once the phone has finished and left sideload mode."""
SHIZUKU_PKG = "moe.shizuku.privileged.api"
PLAY_PKG = "com.android.vending"
BOOTLOADER_ONLY = {"bootloader", "radio", "abl", "xbl", "tz"}
# Partitions that live inside super on dynamic-partition devices. Used when a bootloader doesn't
# answer getvar is-logical, which some don't outside fastbootd.
KNOWN_LOGICAL = {"system", "system_ext", "product", "vendor", "odm", "vendor_dlkm", "odm_dlkm", "system_dlkm"}
BY_NAME_DIRS = ("/dev/block/by-name", "/dev/block/bootdevice/by-name")


class OpError(RuntimeError):
    pass


@dataclass
class PlanItem:
    text: str
    kind: str = "cmd"         # cmd, note, wait
    writes: bool = False
    wipes: bool = False
    step: int = -1


@dataclass
class DebloatSummary:
    done: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


class DeviceOps:
    def __init__(self, runner, serial: str, planning: bool = False, cancel: threading.Event | None = None,
                 mode_hint: str = "device"):
        self.runner = runner
        self.serial = serial
        self.planning = planning
        self.cancel = cancel or threading.Event()
        self.plan: list[PlanItem] = []
        self.step_no = -1
        self.mode_hint = mode_hint     # planning: the mode we assume the device is in
        # Dry run: the mode the phone would be in after the reboots printed so far. None until the first one.
        # From then on the phone isn't asked anything, since it never actually left its real mode.
        self.dry_mode: str | None = None
        self.on_status: Callable[[str], None] | None = None
        self.on_prompt: Callable[[str], None] | None = None       # show "do this on the phone" instructions
        self.on_prompt_done: Callable[[], None] | None = None

    # ------------------------------------------------------------ plumbing

    @property
    def dry(self) -> bool:
        """Dry run: commands that change the phone are printed, not run, so nothing may wait for their effect."""
        return not self.planning and bool(self.runner.dry_run)

    @property
    def _blind(self) -> bool:
        """The phone's answers would say nothing about the step being shown."""
        return self.planning or self.dry_mode is not None

    def status(self, text: str) -> None:
        if self.planning:
            return
        if self.on_status:
            self.on_status(text)
        self.runner.line.emit(f"# {text}")

    def prompt(self, text: str) -> None:
        """Instructions for the person while a step waits on the phone. Also goes to the log."""
        if self.planning:
            return
        for line in text.splitlines():
            if line.strip():
                self.runner.line.emit(f"# {line}")
        if self.on_prompt:
            self.on_prompt(text)

    def prompt_done(self) -> None:
        if not self.planning and self.on_prompt_done:
            self.on_prompt_done()

    def note(self, text: str, kind: str = "note") -> None:
        if self.planning:
            self.plan.append(PlanItem(text, kind=kind, step=self.step_no))
        else:
            self.runner.line.emit(f"# {text}")

    def _exec(self, cmd: Command, wipes: bool = False, on_line=None) -> Result:
        if self.planning:
            self.plan.append(PlanItem(self.runner.display(cmd), writes=cmd.writes, wipes=wipes, step=self.step_no))
            return Result(0, "", "", dry=True)
        if self.cancel.is_set():
            return Result(-15, "", "cancelled")
        return self.runner.run_blocking(cmd, on_line=on_line, cancel=self.cancel)

    def _query(self, cmd: Command) -> Result | None:
        """Read-only lookups. Skipped in planning and after a dry-run reboot: they'd describe the phone as it
        is now, not as it would be at this step."""
        if self._blind:
            return None
        return self.runner.run_blocking(cmd, quiet=True, cancel=self.cancel)

    def adb(self, args: list[str], writes: bool = False, wipes: bool = False, timeout: float | None = None,
            on_line=None) -> Result:
        return self._exec(Command("adb", args, self.serial, writes=writes, timeout_s=timeout), wipes, on_line)

    def fastboot(self, args: list[str], writes: bool = False, wipes: bool = False, on_line=None) -> Result:
        return self._exec(Command("fastboot", args, self.serial, writes=writes), wipes, on_line)

    def shell(self, remote: str, writes: bool = False, timeout: float | None = None) -> Result:
        return self.adb(["shell", remote], writes=writes, timeout=timeout)

    def qshell(self, remote: str, timeout: float | None = 30) -> str:
        r = self._query(Command("adb", ["shell", remote], self.serial, timeout_s=timeout))
        return r.out if r else ""

    # ------------------------------------------------------------ state

    def getprop(self) -> dict[str, str]:
        r = self._query(Command("adb", ["shell", "getprop"], self.serial, timeout_s=30))
        return parsers.parse_getprop(r.out) if r else {}

    def prop(self, name: str) -> str:
        return self.qshell(remote_quote("getprop", name)).strip()

    def getvar(self, name: str) -> str | None:
        r = self._query(Command("fastboot", ["getvar", name], self.serial, timeout_s=20))
        if r is None:
            return None
        vals = parsers.parse_getvar(r.text)
        if name in vals:
            return vals[name]
        for k, v in vals.items():
            if k.lower() == name.lower():
                return v
        return None

    def getvar_all(self) -> dict[str, str]:
        r = self._query(Command("fastboot", ["getvar", "all"], self.serial, timeout_s=60))
        return parsers.parse_getvar(r.text) if r else {}

    def state(self) -> str | None:
        """Current mode of this serial, from adb devices and fastboot devices. Not cut short by Stop: half an
        answer looks like a phone that went away, which the waits below would take for success."""
        if self.planning:
            return self.mode_hint
        if self.dry_mode is not None:
            return self.dry_mode
        r = self.runner.run_blocking(Command("adb", ["devices", "-l"], timeout_s=POLL_TIMEOUT_S), quiet=True)
        for d in parsers.parse_adb_devices(r.out):
            if d.serial == self.serial:
                return d.state
        if self.runner.tools.available("fastboot"):
            r = self.runner.run_blocking(Command("fastboot", ["devices"], timeout_s=POLL_TIMEOUT_S), quiet=True)
            for d in parsers.parse_fastboot_devices(r.text):
                if d.serial == self.serial:
                    if d.state == "bootloader":
                        uv = self.getvar("is-userspace")
                        return "fastbootd" if (uv or "").lower() == "yes" else "bootloader"
                    return d.state
        return None

    def wait_for(self, want: str, timeout: float = 300, poll: float = 1.5) -> bool:
        """Wait until the device reaches a mode. 'fastboot' accepts bootloader or fastbootd."""
        if self.planning:
            self.mode_hint = "device" if want == "system" else want
            return True
        if self.dry_mode is not None:
            self.dry_mode = {"system": "device", "fastboot": "bootloader"}.get(want, want)
            return True
        accept = {want}
        if want == "fastboot":
            accept = FASTBOOT_MODES
        if want == "system":
            accept = {"device"}
        self.status(f"Waiting for the device to reach {want} mode")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.cancel.is_set():
                return False
            if self.state() in accept:
                return True
            self.cancel.wait(poll)
        return False

    def battery(self) -> int | None:
        if self.planning:
            return None
        return parsers.battery_level(self.qshell("dumpsys battery"))

    def lock_state(self) -> str:
        """'locked', 'unlocked' or 'unknown', from adb props or fastboot getvar."""
        st = self.state()
        if st in FASTBOOT_MODES:
            v = (self.getvar("unlocked") or "").lower()
            return "unlocked" if v == "yes" else "locked" if v == "no" else "unknown"
        if st in ADB_MODES:
            p = self.getprop()
            if p.get("ro.boot.flash.locked") in ("0", "1"):
                return "locked" if p["ro.boot.flash.locked"] == "1" else "unlocked"
            vb = p.get("ro.boot.vbmeta.device_state", "")
            if vb in ("locked", "unlocked"):
                return vb
        return "unknown"

    # ------------------------------------------------------------ reboot

    def wait_visible(self, timeout: float = VISIBLE_WAIT_S) -> str | None:
        """Wait until the phone shows up in adb or fastboot in any mode, and return that mode."""
        if self.planning:
            return self.mode_hint
        deadline = time.monotonic() + timeout
        while True:
            st = self.state()
            if st is not None or time.monotonic() >= deadline or self.cancel.is_set():
                return st
            self.cancel.wait(1.5)

    def wait_left(self, mode: str, timeout: float) -> bool:
        """Wait until the phone is no longer in this mode (gone, or in any other mode)."""
        if self.planning:
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.cancel.is_set():
                return False
            if self.state() != mode:
                return True
            self.cancel.wait(2)
        return False

    def wait_gone(self, timeout: float = GONE_WAIT_S) -> bool:
        """Wait until the phone drops off USB, as it does when it starts rebooting."""
        if self.planning:
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.cancel.is_set():
                return False
            if self.state() is None:
                return True
            self.cancel.wait(1)
        return False

    def reboot(self, to: str, wait: bool = True) -> Result:
        if to not in REBOOT_TARGETS:
            raise OpError(f"unknown reboot target {to}")
        mode = self.state()
        if mode is None and not self.planning:
            # Right after a reboot the phone can be invisible for a few seconds. Guessing "booted" here sent
            # adb reboot to a phone that was sitting in fastboot.
            self.status("The phone isn't showing up yet; waiting for it")
            mode = self.wait_visible()
            if mode is None:
                return Result(1, "", "The phone isn't showing up in adb or fastboot. Check the cable (and on "
                                     "Windows the driver), then Resume.")
        mode = mode or "device"
        if mode in FASTBOOT_MODES:
            args = {"system": ["reboot"], "bootloader": ["reboot", "bootloader"],
                    "fastbootd": ["reboot", "fastboot"], "recovery": ["reboot", "recovery"]}.get(to)
            if args is None:
                raise OpError("From fastboot, go to recovery first, then choose Apply from ADB for sideload.")
            res = self.fastboot(args, writes=True)
            if not self.planning and not res.ok and USB_DROPPED.search(res.text):
                if self.wait_gone(10):
                    self.status("fastboot lost the phone as it rebooted, which is normal; carrying on")
                    res = Result(0, res.out, "")
                elif self.state() == mode:
                    self.status("The reboot command didn't reach the phone; trying once more")
                    res = self.fastboot(args, writes=True)
        else:
            args = {"system": ["reboot"], "bootloader": ["reboot", "bootloader"],
                    "fastbootd": ["reboot", "fastboot"], "recovery": ["reboot", "recovery"],
                    "sideload": ["reboot", "sideload"]}[to]
            res = self.adb(args, writes=True)
        if self.dry and res.ok:
            self.dry_mode = {"system": "device"}.get(to, to)
            return res
        if res.ok and wait and to == "recovery":
            return self._wait_recovery(res, mode)
        if res.ok and wait:
            target = {"system": "device"}.get(to, to)
            if target == mode:
                # Same mode before and after: without this the wait passes at once, while the phone is still
                # going down, and the next command finds no phone.
                self.wait_gone()
            if not self.wait_for(target, timeout=240):
                text = f"device did not reach {to} mode in time"
                if target in FASTBOOT_MODES:
                    # adb works through Windows' own driver and fastboot doesn't, so this can be the first sign.
                    text += (". If the phone's own screen says Fastboot, it got there and deADBoot can't see it. On "
                             "Windows that is a missing fastboot driver, on Linux missing USB permissions. Leave the "
                             "phone there and press USB help in the top bar for the steps.")
                return Result(1, res.out, text)
            if target in FASTBOOT_MODES and not self.planning:
                self.cancel.wait(SETTLE_S)
        return res

    def ensure_bootloader(self) -> Result:
        """Get the phone to the bootloader, unless it is there already."""
        if self.state() == "bootloader":
            return Result(0, "", "")
        return self.reboot("bootloader")

    def _wait_recovery(self, res: Result, mode: str) -> Result:
        """After a reboot to recovery. Many recoveries (Lineage Recovery among them) keep adb off on their
        main menu, so the phone can be in recovery and still invisible. Trust the reboot once the phone was
        seen going down."""
        if self.planning:
            self.mode_hint = "recovery"
            return res
        went_down = self.wait_gone()
        if not went_down and mode == "recovery":
            return Result(1, res.out, "The phone didn't go down after the reboot command. Reboot it to recovery "
                                      "from its own menu, then Resume.")
        self.status("Waiting for the phone to come up in recovery")
        deadline = time.monotonic() + RECOVERY_SEEN_S
        while time.monotonic() < deadline:
            if self.cancel.is_set():
                return Result(-15, "", "cancelled")
            if self.state() in ("recovery", "sideload"):
                return res
            self.cancel.wait(1.5)
        if went_down:
            self.status("The phone rebooted and should be in recovery now. Recovery keeps adb off on its main "
                        "menu, so deADBoot can't see it there. That is normal; the next step says what to pick.")
            return res
        return Result(1, res.out, "The phone didn't reboot into recovery. Reboot it to recovery from its own "
                                  "menu, then Resume.")

    def _wait_lock_state(self, want: str, verb: str) -> Result:
        """After flashing unlock or lock: wait for the person to answer the prompt on the phone."""
        if self.planning:
            self.note(f"Waits up to {CONFIRM_WAIT_S // 60} minutes for you to confirm the {verb} on the phone")
            return Result(0, "", "", dry=True)
        if self.dry:
            self.status(f"A real run waits here for you to confirm the {verb} on the phone")
            return Result(0, "", "", dry=True)
        self.prompt(UNLOCK_PROMPT if want == "unlocked" else LOCK_PROMPT)
        try:
            deadline = time.monotonic() + CONFIRM_WAIT_S
            while time.monotonic() < deadline:
                if self.cancel.is_set():
                    return Result(-15, "", "cancelled")
                if self.lock_state() == want:
                    self.status(f"Bootloader is {want}")
                    if self.state() in FASTBOOT_MODES:
                        self.cancel.wait(SETTLE_S)
                    return Result(0, f"bootloader {want}", "")
                self.cancel.wait(3)
        finally:
            self.prompt_done()
        return Result(1, "", f"The bootloader still isn't {want} after {CONFIRM_WAIT_S // 60} minutes. If the "
                             f"phone is showing the {verb} prompt, answer it there, then Resume. If you chose "
                             f"not to {verb}, Abandon.")

    # ------------------------------------------------------------ fastboot actions

    def _slot_suffix(self) -> str:
        cur = (self.getvar("current-slot") or "").strip().lstrip("_")
        return f"_{cur}" if cur in ("a", "b") else ""

    def flash(self, partition: str, image: str, slots: str = "active", disable_verity: bool = False) -> Result:
        """Flash one partition, rebooting between bootloader and fastbootd as the partition needs."""
        # fastboot only acts on these flags for vbmeta images; keep them off every other partition.
        extra = ["--disable-verity", "--disable-verification"] if disable_verity and \
            partition.startswith("vbmeta") else []
        if self._blind:
            target = partition if slots != "active" else f"{partition}_<active slot>"
            args = extra + ["flash"] + (["--slot=all"] if slots == "all" else []) + [target, image]
            self.note(f"(reboots to fastbootd first if {partition} is a logical partition)")
            return self.fastboot(args, writes=True)
        mode = self.state()
        answer = self.getvar(f"is-logical:{partition}")
        if answer is None and mode == "bootloader" and partition in KNOWN_LOGICAL and \
                self.getvar("super-partition-name") is not None:
            answer = "yes"
        logical = (answer or "").lower() == "yes"
        if logical and mode == "bootloader":
            self.status(f"{partition} is a logical partition; it is flashed from fastbootd")
            r = self.reboot("fastbootd")
            if not r.ok:
                return r
            if self.dry:
                return self.flash(partition, image, slots, disable_verity)
        elif partition in BOOTLOADER_ONLY and mode == "fastbootd":
            r = self.reboot("bootloader")
            if not r.ok:
                return r
        has_slot = (self.getvar(f"has-slot:{partition}") or "").lower() == "yes"
        if has_slot and slots == "all":
            args = extra + ["flash", "--slot=all", partition, image]
        elif has_slot and slots == "active":
            suffix = self._slot_suffix()
            self.status(f"Writing {partition}{suffix} (active slot)")
            args = extra + ["flash", f"{partition}{suffix}", image]
        else:
            args = extra + ["flash", partition, image]
        return self.fastboot(args, writes=True)

    def boot_image(self, image: str) -> Result:
        r = self.fastboot(["boot", image], writes=True)
        if self.dry:
            self.dry_mode = "device"
        return r

    def has_recovery_partition(self) -> bool | None:
        """Ask the bootloader whether a recovery partition exists. None while planning.

        Many A/B devices, Pixels included, have none: recovery lives in boot or vendor_boot. has-slot only
        proves anything when it says yes, since some bootloaders answer no for partitions that don't exist."""
        if self._blind:
            return None
        if (self.getvar("has-slot:recovery") or "").strip().lower() == "yes":
            return True
        for var in ("partition-size:recovery", "partition-type:recovery"):
            if (self.getvar(var) or "").strip():
                return True
        return False

    def has_init_boot(self) -> str | None:
        """'yes' or 'no' from the bootloader, or None when it doesn't answer at all."""
        var = self.getvar("has-slot:init_boot")
        if var is not None or self.getvar("product") is None:
            return var
        # Phones without A/B slots don't know has-slot. Ask about the partition itself.
        return "yes" if self.getvar("partition-size:init_boot") else "no"

    def install_recovery(self, image: str) -> tuple[Result, str]:
        """Get the ROM's recovery running, starting from the bootloader.

        Returns the result and the partition written, or that a failed flash may have half written ('' when
        the image was only booted).
        - vendor_boot image: flashed to vendor_boot (active slot). fastboot boot can't start one.
        - boot/recovery image, device has a recovery partition: booted once, nothing written.
        - boot/recovery image, no recovery partition: flashed to boot (active slot), which is what
          LineageOS's install pages say for these devices.
        Flashing ends with a reboot to recovery that doesn't wait for adb, since recovery only
        shows up to adb once Apply from ADB is chosen."""
        kind = packages.image_header_kind(Path(image))
        if not kind and not self.planning:
            return Result(1, "", f"{Path(image).name} is not an Android boot, recovery or vendor_boot image "
                                 "(no ANDROID! or VNDRBOOT header). Nothing was written."), ""
        if kind == "vendor_boot":
            part = "vendor_boot"
            self.note("This is a vendor_boot image: it is flashed to vendor_boot, then the phone reboots to "
                      "recovery.")
        else:
            has_rec = self.has_recovery_partition()
            if has_rec is None:
                self.note("If the phone has a recovery partition, the image is only booted once "
                          f"(fastboot boot {image}) and the commands below don't run. Phones without one "
                          "(A/B devices such as Pixels) carry recovery in boot, so it is flashed "
                          "there:")
            elif has_rec:
                self.status("The phone has a recovery partition; booting the image once, nothing is written")
                r = self.boot_image(image)
                if self.dry:
                    self.dry_mode = "recovery"
                return r, ""
            else:
                self.status("No recovery partition on this phone (recovery lives in boot); flashing the "
                            "image to boot")
            part = "boot"
        r = self.flash(part, image, "active")
        if not r.ok:
            return r, part
        rb = self.reboot("recovery", wait=False)
        if not rb.ok:
            return Result(rb.code, r.out, f"{part} was flashed, but the reboot to recovery failed: "
                                          f"{rb.text}"), part
        return r, part

    def set_active_slot(self, slot: str) -> Result:
        if slot not in ("a", "b"):
            raise OpError("slot must be a or b")
        return self.fastboot([f"--set-active={slot}"], writes=True)

    def unlock(self, code: str = "") -> Result:
        """Unlock, then wait for the person to confirm on the phone. Skips the command if already unlocked."""
        if not self.planning and self.lock_state() == "unlocked":
            self.status("Bootloader is already unlocked; nothing to do")
            return Result(0, "already unlocked", "")
        if code:
            r = self.fastboot(["oem", "unlock", code], writes=True, wipes=True)
        else:
            r = self.fastboot(["flashing", "unlock"], writes=True, wipes=True)
            if not self.planning and not r.ok and \
                    re.search(r"unknown|not (supported|recognized)|invalid", r.text, re.I):
                self.status("flashing unlock is not supported here; trying the older oem unlock")
                r = self.fastboot(["oem", "unlock"], writes=True, wipes=True)
        # The prompt can re-enumerate the phone, which fastboot reports as a dropped connection.
        if r.ok or (not self.planning and USB_DROPPED.search(r.text)):
            return self._wait_lock_state("unlocked", "unlock")
        return r

    def lock(self) -> Result:
        """Lock, then wait for the person to confirm on the phone. Skips the command if already locked."""
        if not self.planning and self.lock_state() == "locked":
            self.status("Bootloader is already locked; nothing to do")
            return Result(0, "already locked", "")
        r = self.fastboot(["flashing", "lock"], writes=True, wipes=True)
        if r.ok or (not self.planning and USB_DROPPED.search(r.text)):
            return self._wait_lock_state("locked", "lock")
        return r

    def fastboot_update(self, zip_path: str, wipe: bool) -> Result:
        r = self.fastboot((["-w"] if wipe else []) + ["update", zip_path], writes=True, wipes=wipe)
        if self.dry:
            self.dry_mode = "device"         # fastboot update ends with a reboot
        return r

    def flash_all(self, script_dir: str, keep_data: bool = False) -> Result:
        """Run the package's own flash-all script against this serial."""
        name = hostplatform.flash_all_script_name()
        script = Path(script_dir) / name
        if not self.planning and not script.is_file():
            return Result(1, "", f"{name} not found in {script_dir}")
        run = script
        if keep_data:
            run = script.with_name(script.stem + ".deadboot-keepdata" + script.suffix)
            if not self.planning:
                text = script.read_text(encoding="utf-8", errors="replace")
                run.write_text(strip_wipe(text), encoding="utf-8")
            self.note("Using a copy of the script with the -w wipe flag removed. Keeping data across a "
                      "downgrade or a ROM switch usually fails.")
        cmd = Command("script", [str(run)], self.serial, writes=True, cwd=str(script.parent))
        r = self._exec(cmd, wipes=not keep_data)
        if self.dry:
            self.dry_mode = "bootloader"
        return r

    # ------------------------------------------------------------ recovery

    def sideload(self, zip_path: str, accept_unsigned: bool = False) -> Result:
        if accept_unsigned:
            self.note("Recovery may warn the package is not signed with its key. That is expected for "
                      "Google apps packages and Magisk: choose Yes on the phone.")
        if self.dry:
            self.dry_mode = "recovery"
            return self.adb(["sideload", zip_path], writes=True)
        self.prompt(SIDELOAD_PROMPT.format(name=Path(zip_path).name))
        try:
            r = self.adb(["sideload", zip_path], writes=True, timeout=None)
            if not self.planning and not r.ok and SIDELOAD_HUNG_UP.search(r.text):
                # Recovery closes the connection once it has read what it needs; adb then exits non-zero.
                # adb can't tell that from a failed install, so the phone's own screen has the last word.
                self.status("adb lost the connection at the end, which is normal. Check that the phone says "
                            "Install completed with status 0")
                r = Result(0, r.out, r.err)
            if self.planning:
                self.note("Then waits for the phone to finish installing and leave sideload mode")
            elif r.ok:
                # adb is done once the phone stops reading, but the phone is still installing. A reboot sent
                # now would land mid-install.
                self.status("Transfer finished. Waiting for the phone to finish installing")
                if not self.wait_left("sideload", INSTALL_WAIT_S):
                    self.status("The phone is still in sideload mode. Carrying on.")
            return r
        finally:
            self.prompt_done()

    # ------------------------------------------------------------ apps

    def install(self, apks: list[str], reinstall: bool = False, downgrade: bool = False,
                grant: bool = False, bypass_low_sdk: bool = False) -> Result:
        flags = []
        if reinstall:
            flags.append("-r")
        if downgrade:
            flags.append("-d")
        if grant:
            flags.append("-g")
        if bypass_low_sdk:
            flags.append("--bypass-low-target-sdk-block")
        verb = "install" if len(apks) == 1 else "install-multiple"
        return self.adb([verb] + flags + list(apks), writes=True)

    def uninstall(self, package: str, keep_data: bool) -> Result:
        if keep_data:
            return self.adb(["shell", "pm", "uninstall", "-k", package], writes=True)
        return self.adb(["uninstall", package], writes=True, wipes=True)

    def package_installed(self, package: str) -> bool:
        if self.planning:
            return False
        return bool(parsers.parse_pm_path(self.qshell(remote_quote("pm", "path", package))))

    def apk_paths(self, package: str) -> list[str]:
        return parsers.parse_pm_path(self.qshell(remote_quote("pm", "path", package)))

    def abi(self) -> str:
        return self.prop("ro.product.cpu.abi") if not self.planning else ""

    def abi_list(self) -> list[str]:
        """Every kind of native code this device runs, best first. Empty when it didn't say."""
        listed = self.prop("ro.product.cpu.abilist") if not self.planning else ""
        return [a.strip() for a in (listed or self.abi()).split(",") if a.strip()]

    def has_play(self) -> bool:
        return self.package_installed(PLAY_PKG)

    def installed_variant(self, packages: list[str]) -> str:
        """The first of these package names that is installed, or ''. Apps like Obtainium have a GitHub
        build and an F-Droid build under different names."""
        for p in packages:
            if self.package_installed(p):
                return p
        return ""

    def wait_for_package(self, package: str, timeout: float = 300, poll: float = 3) -> bool:
        """Wait for an install the person does on the phone (a Play Store listing)."""
        if self.planning:
            return True
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.package_installed(package):
                return True
            if self.cancel.wait(poll):
                return False
        return False

    def launch_app(self, package: str, tv: bool = False) -> Result:
        """Open an app's main screen. On a TV its TV screen comes first, with the phone one as the fallback."""
        r = Result(1)
        for category in ([apkinfo.TV_LAUNCHER] if tv else []) + [apkinfo.PHONE_LAUNCHER]:
            r = self.shell(remote_quote("monkey", "-p", package, "-c", category, "1"), writes=True, timeout=30)
            if r.dry or (r.ok and "No activities found" not in r.text):
                break
        return r

    def root_available(self) -> bool:
        if self.planning:
            return False
        out = self.qshell("su -c id", timeout=25)
        return "uid=0" in out

    def push(self, local: str, remote: str) -> Result:
        return self.adb(["push", local, remote], writes=True)

    def pull(self, remote: str, local: str, preserve: bool = False) -> Result:
        return self.adb(["pull"] + (["-a"] if preserve else []) + [remote, local])

    def open_play_listing(self, package: str) -> Result:
        return self.shell(remote_quote("am", "start", "-a", "android.intent.action.VIEW", "-d",
                                       f"market://details?id={package}"), writes=True)

    # ------------------------------------------------------------ debloat

    def dynamic_protected(self) -> set[str]:
        if self.planning:
            return set()
        out = set()
        home = self.qshell("cmd package resolve-activity --brief -a android.intent.action.MAIN "
                           "-c android.intent.category.HOME")
        lines = [ln.strip() for ln in home.splitlines() if "/" in ln]
        if lines:
            out.add(debloat_mod.component_package(lines[-1]))
        ime = self.qshell("settings get secure default_input_method").strip()
        if ime and ime != "null":
            out.add(debloat_mod.component_package(ime))
        return out

    def installed_package_names(self) -> set[str]:
        """Packages installed for the user, disabled ones included. Not pm's -u, which also lists packages
        that were already removed: a second debloat run then failed on every one of them."""
        return parsers.parse_package_names(self.qshell("pm list packages"))

    def debloat(self, packages: list[str], mode: str, protected: set[str], record=None,
                model: str = "") -> DebloatSummary:
        if mode not in ("remove", "disable"):
            raise OpError("debloat mode must be remove or disable")
        summary = DebloatSummary()
        guard = set(protected) | self.dynamic_protected()
        installed = self.installed_package_names()
        if not installed and not self._blind:
            raise OpError("The phone did not return its package list, so nothing was changed.")
        if self.planning:
            self.note("Packages on the list that are not installed are skipped and listed in the summary.")
        for pkg in packages:
            if pkg in guard:
                summary.refused.append(pkg)
                if self.planning:
                    self.note(f"refused (do-not-touch list): {pkg}")
                continue
            if not self._blind and pkg not in installed:
                summary.skipped.append(pkg)
                continue
            args = debloat_mod.remove_cmd(pkg) if mode == "remove" else debloat_mod.disable_cmd(pkg)
            r = self.adb(args, writes=True)
            ok = r.ok and ("Failure" not in r.text) and ("Error" not in r.text)
            if ok:
                summary.done.append(pkg)
                if record is not None and not r.dry:
                    record.record_debloat(pkg, mode, model)
            else:
                summary.failed.append(pkg)
        return summary

    def restore_package(self, pkg: str, mode: str) -> Result:
        return self.adb(debloat_mod.restore_cmd(pkg, mode), writes=True)

    # ------------------------------------------------------------ shizuku

    def shizuku_starter(self) -> tuple[str | None, str]:
        """Find Shizuku's own start method from the installed package. Returns (remote command, how)."""
        paths = self.apk_paths(SHIZUKU_PKG)
        if paths:
            base_dir = paths[0].rsplit("/", 1)[0]
            found = self.qshell(f"ls {base_dir}/lib/*/libshizuku.so 2>/dev/null").split()
            libs = [f for f in found if f.endswith("libshizuku.so")]
            if libs:
                return libs[0], "Shizuku's bundled starter (libshizuku.so) from the installed package"
        scripts = ("/storage/emulated/0/Android/data/moe.shizuku.privileged.api/start.sh",
                   "/sdcard/Android/data/moe.shizuku.privileged.api/start.sh")
        for attempt in range(2):
            for script in scripts:
                if self.qshell(f"[ -f {script} ] && echo yes").strip() == "yes":
                    return f"sh {script}", "the start.sh script Shizuku writes when its app is opened"
            if attempt == 0 and paths:
                # Shizuku writes start.sh the first time its app opens. Open it once and look again.
                self.status("Opening the Shizuku app once so it writes its start script")
                self.shell(remote_quote("monkey", "-p", SHIZUKU_PKG, "-c", "android.intent.category.LAUNCHER", "1"),
                           writes=True, timeout=30)
                self.cancel.wait(4)
        return None, ("Could not find Shizuku's start method. Open the Shizuku app on the phone once, "
                      "then try again.")

    def shizuku_running(self) -> bool:
        if self.planning:
            return False
        return bool(self.qshell("pidof shizuku_server").strip())

    def shizuku_start(self, root: bool = False) -> Result:
        if self.planning:
            how = "su -c <Shizuku starter>" if root else "<Shizuku starter found from the installed package>"
            return self.shell(how, writes=True)
        starter, how = self.shizuku_starter()
        if not starter:
            return Result(1, "", how)
        self.status(f"Starting Shizuku with {how}" + (" in root mode" if root else ""))
        remote = f"su -c {remote_quote(starter)}" if root else starter
        r = self.shell(remote, writes=True, timeout=60)
        if r.dry:
            return r
        if r.ok or "shizuku_starter exit with 0" in r.text or "info: shizuku_starter" in r.text:
            time.sleep(1.5)
            if self.shizuku_running():
                return Result(0, r.out, r.err)
        return Result(r.code or 1, r.out, r.err or "Shizuku did not start; see the log.")

    # ------------------------------------------------------------ magisk helpers

    def read_partition_as_root(self, partition: str, slot_suffix: str, local: str) -> Result:
        remote_tmp = f"/data/local/tmp/deadboot-{partition}.img"
        name = f"{partition}{slot_suffix}"
        # /dev/block/by-name is the usual place; older Qualcomm devices only have bootdevice/by-name.
        find = " || ".join(f"{{ [ -e {d}/{name} ] && src={d}/{name}; }}" for d in BY_NAME_DIRS)
        script = (f"{find}; [ -n \"$src\" ] || {{ echo 'no by-name entry for {name}' >&2; exit 1; }}; "
                  f"dd if=\"$src\" of={remote_tmp} && chmod 644 {remote_tmp}")
        r = self.shell(f"su -c {remote_quote(script)}", writes=False, timeout=120)
        if not r.ok:
            return r
        # Pull next to the target and rename, so a dropped cable can't leave half an image saved as the stock one.
        part = Path(local + ".part")
        p = self.pull(remote_tmp, str(part))
        self.shell(f"su -c {remote_quote(f'rm -f {remote_tmp}')}")
        if p.ok and part.is_file():
            part.replace(local)
        else:
            part.unlink(missing_ok=True)
        return p

    def partition_names(self) -> set[str] | None:
        """Partition names from /dev/block/by-name over adb, or None when the shell user can't list it."""
        if self.planning:
            return None
        for d in BY_NAME_DIRS:
            out = self.qshell(f"ls {d} 2>/dev/null")
            names = {ln.strip() for ln in out.split() if ln.strip()}
            # A readable listing always has some boot partition; anything else means it wasn't readable.
            if any(n.startswith("boot") for n in names):
                return names
        return None

    def list_download_dir(self) -> list[str]:
        """File names in Download, newest first."""
        return [ln.strip() for ln in self.qshell("ls -1t /sdcard/Download/").splitlines() if ln.strip()]


def strip_wipe(script_text: str) -> str:
    """Remove fastboot's -w (wipe) flag from a flash-all script's update call."""
    out = []
    for line in script_text.splitlines(keepends=True):
        if "fastboot" in line and "update" in line:
            line = re.sub(r"(\s)-w(\s)", r"\1\2", line)
        out.append(line)
    return "".join(out)


def extract_zip_to(zip_path: Path, dest: Path) -> Path:
    """Extract a factory image's outer zip (the folder holding flash-all) with Python's zipfile."""
    import zipfile
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with zipfile.ZipFile(zip_path) as zf:
        root = dest.resolve()
        for info in zf.infolist():
            out = (dest / info.filename).resolve()
            if out != root and not out.is_relative_to(root):
                raise OpError(f"unsafe path in zip: {info.filename}")
        zf.extractall(dest)
    return dest


def find_script_dir(root: Path) -> Path | None:
    name = hostplatform.flash_all_script_name()
    for p in root.rglob(name):
        return p.parent
    return None
