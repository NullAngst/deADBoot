"""Per-device records: what deADBoot last flashed (for the relock rule) and debloat history."""

from __future__ import annotations

import datetime as _dt
import json
import threading
from pathlib import Path

from . import hostplatform

# Several jobs can hold a DeviceState for the same phone. Every change re-reads the file under this lock, so one
# job's save never puts back what another job changed.
_lock = threading.RLock()


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


class DeviceState:
    def __init__(self, serial: str, base: Path | None = None):
        self.serial = serial
        self.dir = (base / serial) if base else hostplatform.device_dir(serial)
        self.file = self.dir / "state.json"
        self.data = self._load()

    def _load(self) -> dict:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def reload(self) -> dict:
        with _lock:
            self.data = self._load()
            return self.data

    def _update(self, change) -> None:
        with _lock:
            change(self.reload())
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(self.file)

    # ------------------------------------------------------------ relock rule

    def record_flash(self, profile_id: str, kind: str, relock_supported: bool, what: str) -> None:
        self._update(lambda d: d.update(magisk_since_last_flash=False, last_flash={
            "profile": profile_id, "kind": kind, "relock_supported": relock_supported, "what": what,
            "time": _now()}))

    def record_magisk_flash(self) -> None:
        self._update(lambda d: d.update(magisk_since_last_flash=True, rooted_by_deadboot=True))

    def record_partial_flash(self, what: str) -> None:
        """A single-partition or loose-image flash, or a ROM flash that has only started: deADBoot no longer
        knows the device is relockable."""
        self._update(lambda d: d.update(last_flash={
            "profile": "", "kind": "partial", "relock_supported": False, "what": what, "time": _now()}))

    def record_change(self, what: str) -> None:
        """Something changed on top of the installed ROM (an add-on zip, the active slot). The ROM is still the
        same one, but what boots is no longer exactly what the project signed."""
        def change(d: dict) -> None:
            last = d.get("last_flash") or {"profile": "", "kind": "partial", "what": ""}
            before = last.get("what") or last.get("profile")
            d["last_flash"] = {**last, "relock_supported": False, "time": _now(),
                               "what": f"{before}, then {what}" if before else what}
        self._update(change)

    def relock_allowed(self) -> tuple[bool, str]:
        self.reload()
        last = self.data.get("last_flash")
        if not last:
            return False, ("deADBoot did not do the last flash on this device, so it cannot know what is on it. "
                           "Relocking is refused.")
        if self.data.get("magisk_since_last_flash"):
            return False, "A Magisk-patched image was flashed since the last ROM install. Relocking would brick."
        if not last.get("relock_supported"):
            return False, (f"The last flash ({last.get('what') or last.get('profile')}) is not a stock image or a "
                           "ROM whose profile supports relocking.")
        return True, f"The last flash was {last.get('what') or last.get('profile')}, which supports relocking."

    @property
    def installed_profile(self) -> str:
        return (self.reload().get("last_flash") or {}).get("profile", "")

    # ------------------------------------------------------------ debloat record

    def debloat_record(self) -> dict[str, dict]:
        return dict(self.reload().get("debloat", {}))

    def record_debloat(self, package: str, mode: str, model: str = "") -> None:
        entry = {"mode": mode, "model": model, "time": _now()}
        self._update(lambda d: d.setdefault("debloat", {}).update({package: entry}))

    def forget_debloat(self, package: str) -> None:
        self._update(lambda d: d.get("debloat", {}).pop(package, None))
