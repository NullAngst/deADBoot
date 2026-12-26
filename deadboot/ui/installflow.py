"""Installs APKs on one device and deals with what comes back: the offers to retry, and one summary at the end.

The Apps tab and the Android TV tab both use this.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QTimer

from .. import apkinstall, parsers, tvguide
from ..apkinstall import Outcome
from .common import Tab, ask, info, typed_confirm, warn

HINT_AFTER_MS = 45_000


def summary(outcome: Outcome, names: str, is_tv: bool) -> str:
    text = f"{names}: installed."
    if outcome.obbs:
        text += f" OBB data pushed: {', '.join(name for name, _sent in outcome.obbs)}."
    if is_tv and outcome.app.readable:
        text += " " + (tvguide.IN_TV_LAUNCHER if outcome.app.tv_launcher else tvguide.NOT_IN_TV_LAUNCHER)
    return text


class InstallFlow:
    def __init__(self, parent, tab: Tab, say: Callable[[str], None] | None = None,
                 changed: Callable[[], None] | None = None):
        self.parent = parent
        self.tab = tab
        self.say = say or (lambda text: tab.app.runner.line.emit(f"# {text}"))
        self.changed = changed or (lambda: None)        # called when an install starts and when all are over
        self.handle = None
        self.dev = None
        self.todo: list[tuple[list[Path], dict]] = []
        self.installed: list[Outcome] = []
        self.lines: list[str] = []
        self.dry = False
        self.hint = QTimer(parent)
        self.hint.setSingleShot(True)
        self.hint.timeout.connect(lambda: self.say(tvguide.STILL_INSTALLING))

    @property
    def running(self) -> bool:
        return self.dev is not None

    def install(self, dev, paths: list[Path], opts: dict) -> None:
        """Install the picked files on dev, app by app. The person has already confirmed."""
        if self.running or dev is None:
            return
        self.dev = dev
        self.todo = [(group, opts) for group in apkinstall.split_by_app(paths)]
        self.installed, self.lines, self.dry = [], [], False
        self._next()

    def stop(self) -> None:
        self.todo.clear()
        if self.handle:
            self.handle.stop()

    def _next(self) -> None:
        if not self.todo:
            self._finish()
            return
        paths, opts = self.todo.pop(0)
        self._run(paths, opts)

    def _run(self, paths: list[Path], opts: dict, uninstall_first: str = "") -> None:
        names = ", ".join(p.name for p in paths)
        self.say(f"Installing {names} on {self.dev.confirm_name}...")
        self.hint.start(HINT_AFTER_MS)
        self.handle = self.tab.job(
            lambda w: apkinstall.install_app(self.tab.app.ops(w), paths, uninstall_first, **opts),
            lambda outcome: self._after(outcome, paths, opts), dev=self.dev, failed=self._broke)
        self.changed()

    def _broke(self, err: str) -> None:
        self.hint.stop()
        self.todo.clear()
        self.tab.job_failed(err)
        self._finish()

    def _finish(self) -> None:
        self.dev, self.handle = None, None
        self.changed()
        if self.dry:
            self.say("Dry run: nothing was installed.")
            info(self.parent, "Dry run", "Dry-run mode: the install command was printed in the log, not run.")
        elif self.lines:
            info(self.parent, "Installed", "\n\n".join(self.lines))

    def _after(self, outcome: Outcome, paths: list[Path], opts: dict) -> None:
        self.hint.stop()
        r = outcome.result
        names = ", ".join(p.name for p in paths)
        if r.dry:
            self.dry = True
            self._next()
            return
        if self.handle and self.handle.cancel.is_set():
            self.todo.clear()
            self.say("Stopped. An app that was already sent may still finish installing.")
            self._finish()
            return
        if outcome.wrong_cpu:
            self.say(f"{names}: wrong CPU, not sent.")
            warn(self.parent, "Wrong download for this device", f"{names}\n\n{outcome.wrong_cpu}")
            self._next()
            return
        fail = parsers.decode_install_failure(r.text)
        if r.ok and not fail:
            self.installed.append(outcome)
            lost = [name for name, sent in outcome.obbs if not sent]
            if lost:
                warn(self.parent, "Installed", f"{names} is installed, but its OBB data could not be pushed: " +
                     ", ".join(lost))
            else:
                self.lines.append(summary(outcome, names, self.dev.tv))
            self.say(f"{names}: installed.")
            self._next()
            return
        self.say(f"{names}: not installed.")
        if not self._retry(fail, r, paths, opts, names):
            self._next()

    def _retry(self, fail, r, paths: list[Path], opts: dict, names: str) -> bool:
        """Explain the failure. True when the person took an offer, so the same app is being installed again."""
        if not fail:
            warn(self.parent, "Install failed", f"{names}\n\n{r.text[-1500:] or 'adb gave no reason.'}")
            return False
        if fail.suggestion == "bypass_low_sdk" and not opts.get("bypass_low_sdk"):
            if ask(self.parent, "Old app", f"{names}\n\n{fail.sentence}\n\nRetry with "
                                           "--bypass-low-target-sdk-block?"):
                self._run(paths, {**opts, "bypass_low_sdk": True})
                return True
            return False
        if fail.suggestion == "downgrade" and not opts.get("downgrade"):
            if ask(self.parent, "Older version", f"{names}\n\n{fail.sentence}\n\nRetry with downgrade allowed?"):
                self._run(paths, {**opts, "downgrade": True})
                return True
            return False
        if fail.suggestion == "uninstall_reinstall":
            m = re.search(r"Existing package (\S+)", r.text)
            pkg = m.group(1) if m else ""
            if pkg and typed_confirm(self.parent, self.dev, f"Uninstall {pkg} (and its data), then install",
                                     fail.sentence, ["The installed app's data is deleted."]):
                self._run(paths, opts, uninstall_first=pkg)
                return True
        warn(self.parent, fail.code, f"{names}\n\n{fail.sentence}")
        return False
