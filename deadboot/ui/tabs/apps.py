"""Apps tab: installed packages, APK install with failure decoding, quick installs, and Debloat."""

from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                             QLabel, QLineEdit, QListWidget, QPushButton, QTableWidget, QTableWidgetItem,
                             QTabWidget, QVBoxLayout, QWidget)

from ... import debloat, downloads, hostplatform, parsers
from ...devicestate import DeviceState
from ...ops import SHIZUKU_PKG
from ..common import Tab, ask, confirm_device, info, para, pick_dir, pick_files, typed_confirm, warn

ADB_MODES = {"device"}


def unpack_bundle(path: Path, tmp: Path) -> tuple[list[str], list[Path]]:
    """.apks / .xapk bundles are zips of split APKs (xapk may carry OBB data). Returns (apks, obb files)."""
    with zipfile.ZipFile(path) as zf:
        zf.extractall(tmp)
    apks = sorted(str(p) for p in tmp.rglob("*.apk"))
    obbs = sorted(tmp.rglob("*.obb"))
    return apks, obbs


class InstalledPage(QWidget):
    def __init__(self, tab: "AppsTab"):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by package name")
        self.system = QCheckBox("Include &system apps")
        self.refresh_btn = tab.gate(QPushButton("&Refresh"), ADB_MODES)
        row.addWidget(self.filter, 1)
        row.addWidget(self.system)
        row.addWidget(self.refresh_btn)
        lay.addLayout(row)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Package", "Version code", "Installed by", "Type", "State"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        lay.addWidget(self.table, 1)
        act = QHBoxLayout()
        self.keep = QCheckBox("Keep &data when uninstalling")
        self.keep.setChecked(True)
        self.uninstall_btn = tab.gate(QPushButton("&Uninstall"), ADB_MODES)
        self.pull_btn = tab.gate(QPushButton("&Pull APK(s)..."), ADB_MODES)
        self.enable_btn = tab.gate(QPushButton("&Enable"), ADB_MODES)
        self.disable_btn = tab.gate(QPushButton("D&isable"), ADB_MODES)
        for w in (self.keep, self.uninstall_btn, self.pull_btn, self.enable_btn, self.disable_btn):
            act.addWidget(w)
        act.addStretch(1)
        lay.addLayout(act)
        self.rows: list[parsers.PackageEntry] = []
        self.refresh_btn.clicked.connect(self.refresh)
        self.filter.textChanged.connect(self.render)
        self.system.toggled.connect(self.refresh)
        self.uninstall_btn.clicked.connect(self.uninstall)
        self.pull_btn.clicked.connect(self.pull)
        self.enable_btn.clicked.connect(lambda: self.set_enabled(True))
        self.disable_btn.clicked.connect(lambda: self.set_enabled(False))

    def selected(self) -> list[str]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.table.item(r, 0).text() for r in rows]

    def refresh(self) -> None:
        dev = self.tab.dev
        if not dev or not dev.adb_ready:
            return
        include_system = self.system.isChecked()

        def work(w):
            ops = self.tab.app.ops(w)

            def listing(which: str) -> list[parsers.PackageEntry]:
                # --show-versioncode needs Android 8. Older versions print an error and no packages.
                found = parsers.parse_pm_list(ops.qshell(f"pm list packages {which} -i --show-versioncode"),
                                              system=which == "-s")
                return found or parsers.parse_pm_list(ops.qshell(f"pm list packages {which} -i"),
                                                      system=which == "-s")

            out = listing("-3")
            if include_system:
                out += listing("-s")
            disabled = parsers.parse_package_names(ops.qshell("pm list packages -d"))
            for p in out:
                p.enabled = p.name not in disabled
            return out

        def done(rows):
            self.rows = rows
            self.render()

        self.tab.job(work, done)

    def render(self) -> None:
        f = self.filter.text().strip().lower()
        rows = [r for r in self.rows if f in r.name.lower()]
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for c, t in enumerate((r.name, r.version_code, r.installer or "-", "system" if r.system else "user",
                                   "enabled" if r.enabled else "disabled")):
                self.table.setItem(i, c, QTableWidgetItem(t))
        self.table.setSortingEnabled(True)

    def uninstall(self) -> None:
        pkgs = self.selected()
        dev = self.tab.dev
        if not pkgs:
            return
        keep = self.keep.isChecked()
        listing = "\n".join(pkgs)
        if keep:
            if not confirm_device(self, dev, f"Uninstall, keeping data:\n{listing}"):
                return
        elif not typed_confirm(self, dev, "Uninstall and delete app data", listing,
                               ["The apps' data is deleted with them."]):
            return

        def work(w):
            ops = self.tab.app.ops(w)
            return [(p, ops.uninstall(p, keep)) for p in pkgs]

        self.tab.job(work, lambda res: (self.report(res), self.refresh()), dev=dev)

    def report(self, res) -> None:
        bad = [p for p, r in res if not r.ok or "Failure" in r.text]
        if bad:
            warn(self, "Some failed", "\n".join(bad))

    def set_enabled(self, enable: bool) -> None:
        pkgs = self.selected()
        dev = self.tab.dev
        if not pkgs or not confirm_device(self, dev, ("Enable" if enable else "Disable") + ":\n" +
                                          "\n".join(pkgs)):
            return

        def work(w):
            ops = self.tab.app.ops(w)
            verb = ["pm", "enable", "--user", "0"] if enable else ["pm", "disable-user", "--user", "0"]
            return [(p, ops.adb(["shell"] + verb + [p], writes=True)) for p in pkgs]

        self.tab.job(work, lambda res: (self.report(res), self.refresh()), dev=dev)

    def pull(self) -> None:
        pkgs = self.selected()
        dev = self.tab.dev
        if not pkgs:
            return
        dest = pick_dir(self, "Save APKs into which folder? (one folder per package)")
        if not dest:
            return

        def work(w):
            ops = self.tab.app.ops(w)
            done = []
            for p in pkgs:
                paths = ops.apk_paths(p)
                target = Path(dest) / p
                target.mkdir(parents=True, exist_ok=True)
                good = sum(ops.pull(rp, str(target / rp.rsplit("/", 1)[-1])).ok for rp in paths)
                done.append((p, good, len(paths)))
            return done

        def report(rows):
            text = "\n".join(f"{p}: {good} of {n} APK file(s)" for p, good, n in rows)
            (info if all(good == n for _p, good, n in rows) else warn)(self, "Pulled", text)

        self.tab.job(work, report, dev=dev)


class InstallPage(QWidget):
    def __init__(self, tab: "AppsTab"):
        super().__init__()
        self.tab = tab
        lay = QVBoxLayout(self)
        lay.addWidget(para("adb install uses the shell install path: no 'install unknown apps' toggle, "
                           "Play Protect left on, and exempt from Google's developer verification as of this "
                           "build. Pick one APK, several split APKs of one app, or an .apks / .xapk bundle."))
        row = QHBoxLayout()
        self.add_btn = QPushButton("&Add APK or bundle...")
        self.clear_btn = QPushButton("C&lear")
        row.addWidget(self.add_btn)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.files = QListWidget()
        lay.addWidget(self.files, 1)
        opts = QHBoxLayout()
        self.r = QCheckBox("Reinstall keeping data (-r)")
        self.r.setChecked(True)
        self.d = QCheckBox("Allow downgrade (-d)")
        self.g = QCheckBox("Grant all runtime permissions (-g)")
        self.b = QCheckBox("Bypass low-target-SDK block (Android 14+)")
        for w in (self.r, self.d):
            opts.addWidget(w)
        opts.addStretch(1)
        lay.addLayout(opts)
        opts = QHBoxLayout()
        for w in (self.g, self.b):
            opts.addWidget(w)
        opts.addStretch(1)
        lay.addLayout(opts)
        self.install_btn = tab.gate(QPushButton("&Install"), ADB_MODES)
        lay.addWidget(self.install_btn)

        lay.addWidget(para("<b>Quick installs</b> (current release, hash checked where the project publishes one)"))
        q = QHBoxLayout()
        self.quick: dict[str, QPushButton] = {}
        for key, label in (("shizuku", "Shi&zuku"), ("droidify", "Droid-&ify"), ("obtainium", "&Obtainium"),
                           ("installwithoptions", "Install &With Options"), ("magisk", "&Magisk")):
            b = tab.gate(QPushButton(label), ADB_MODES)
            b.clicked.connect(lambda _c=False, k=key: self.quick_install(k))
            self.quick[key] = b
            q.addWidget(b)
        q.addStretch(1)
        lay.addLayout(q)
        q = QHBoxLayout()
        self.shizuku_start = tab.gate(QPushButton("Start Shizuku (&activation)"), ADB_MODES)
        self.shizuku_start.clicked.connect(lambda: tab.app.window.tabs_by_name["F-Droid Setup"].start_shizuku())
        q.addWidget(self.shizuku_start)
        q.addWidget(para("The F-Droid Setup tab walks through Shizuku and a client step by step."), 1)
        lay.addLayout(q)

        self.add_btn.clicked.connect(self.add)
        self.clear_btn.clicked.connect(self.files.clear)
        self.install_btn.clicked.connect(lambda: self.install())

    def add(self) -> None:
        for p in pick_files(self, "APK files or bundles", "Android packages (*.apk *.apks *.xapk);;All files (*)"):
            self.files.addItem(p)

    def add_paths(self, paths: list[str]) -> None:
        for p in paths:
            self.files.addItem(p)

    def install(self, override: dict | None = None) -> None:
        paths = [Path(self.files.item(i).text()) for i in range(self.files.count())]
        if not paths:
            info(self, "Install", "Add an APK first.")
            return
        opts = dict(reinstall=self.r.isChecked(), downgrade=self.d.isChecked(), grant=self.g.isChecked(),
                    bypass_low_sdk=self.b.isChecked())
        opts.update(override or {})
        dev = self.tab.dev
        if not confirm_device(self, dev, "Install:\n" + "\n".join(p.name for p in paths)):
            return
        self.run_install(dev, paths, opts)

    def run_install(self, dev, paths: list[Path], opts: dict, uninstall_first: str = "") -> None:
        def work(w):
            ops = self.tab.app.ops(w)
            apks: list[str] = []
            obbs: list[Path] = []
            tmp = Path(tempfile.mkdtemp(prefix="deadboot-bundle-"))
            try:
                for i, p in enumerate(paths):
                    if p.suffix.lower() in (".apks", ".xapk"):
                        a, o = unpack_bundle(p, tmp / str(i))
                        apks += a
                        obbs += o
                    else:
                        apks.append(str(p))
                if not apks:
                    raise RuntimeError("There are no APKs in that bundle.")
                if uninstall_first:             # only once the APKs are known to be there
                    ops.uninstall(uninstall_first, keep_data=False)
                r = ops.install(apks, **opts)
                pushed = []
                if r.ok:
                    for obb in obbs:
                        # The full target path: adb creates missing folders for a file, not for "folder/".
                        sent = ops.push(str(obb), f"/sdcard/Android/obb/{obb.parent.name}/{obb.name}")
                        pushed.append((obb.name, sent.ok))
                return r, pushed
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

        self.tab.job(work, lambda res: self.after_install(dev, res, paths, opts), dev=dev)

    def after_install(self, dev, res, paths: list[Path], opts: dict) -> None:
        r, obbs = res
        if r.dry:
            info(self, "Dry run", "Dry-run mode: the install command was printed, not run.")
            return
        fail = parsers.decode_install_failure(r.text)
        if r.ok and not fail:
            lost = [name for name, sent in obbs if not sent]
            if lost:
                warn(self, "Installed", "The app is installed, but its OBB data could not be pushed: " +
                     ", ".join(lost))
            else:
                info(self, "Installed", "Installed." + (
                    f"\nOBB data pushed: {', '.join(name for name, _s in obbs)}" if obbs else ""))
            return
        if not fail:
            warn(self, "Install failed", r.text[-1500:])
            return
        if fail.suggestion == "bypass_low_sdk" and not opts.get("bypass_low_sdk"):
            if ask(self, "Old app", fail.sentence + "\n\nRetry with --bypass-low-target-sdk-block?"):
                self.run_install(dev, paths, {**opts, "bypass_low_sdk": True})
            return
        if fail.suggestion == "downgrade" and not opts.get("downgrade"):
            if ask(self, "Older version", fail.sentence + "\n\nRetry with downgrade allowed?"):
                self.run_install(dev, paths, {**opts, "downgrade": True})
            return
        if fail.suggestion == "uninstall_reinstall":
            m = re.search(r"Existing package (\S+)", r.text)
            pkg = m.group(1) if m else ""
            if pkg and typed_confirm(self, dev, f"Uninstall {pkg} (and its data), then install",
                                     fail.sentence, ["The installed app's data is deleted."]):
                self.run_install(dev, paths, opts, uninstall_first=pkg)
                return
        warn(self, fail.code, fail.sentence)

    def quick_install(self, key: str) -> None:
        dev = self.tab.dev
        if not confirm_device(self, dev, f"Download the current {key} release and install it"):
            return

        def work(w):
            ops = self.tab.app.ops(w)
            if key == "shizuku" and ops.package_installed(SHIZUKU_PKG):
                return "already", None
            names = downloads.package_names(downloads.load_sources().get(key, {}))
            other = ops.installed_variant(names[1:])
            if other and not ops.package_installed(names[0]):
                # Its other build (F-Droid) is on the phone under another name; installing this one
                # would leave two copies side by side.
                return "other", other
            fetched = downloads.fetch_source(key, hostplatform.cache_dir() / "apks", hostplatform.cache_dir(),
                                             ops.abi())
            self.tab.app.runner.line.emit(f"# {key} {fetched.version}: {fetched.detail}")
            return fetched, ops.install([str(fetched.path)], reinstall=True)

        def done(res):
            fetched, r = res
            if fetched == "already":
                info(self, "Shizuku", "Shizuku is already installed.")
                return
            if fetched == "other":
                info(self, key, f"{key} is already installed as {r} (its F-Droid build), which updates itself "
                                "or through F-Droid. Not installing a second copy. Uninstall that one first if "
                                "you want the GitHub build.")
                return
            note = "" if fetched.verified_by_project else f"\n\nNote: {fetched.detail}."
            if r.ok:
                info(self, "Installed", f"{key} {fetched.version} installed.{note}")
            else:
                f = parsers.decode_install_failure(r.text)
                warn(self, "Install failed", (f.sentence if f else r.text[-1500:]) + note)

        self.tab.job(work, done, dev=dev)


class DebloatPage(QWidget):
    """Carrier and vendor bloat. Ticks live in self.marked, so filtering and searching never lose them."""

    COLS = ("Package", "Type", "State", "Note")

    def __init__(self, tab: "AppsTab"):
        super().__init__()
        self.tab = tab
        self.common = debloat.load_common()
        lay = QVBoxLayout(self)
        lay.addWidget(para(
            "Removes carrier and vendor bloat without root. Both methods are reversible without a factory reset. "
            "Removing the wrong vendor service can break a camera, a fingerprint reader or OTA updates: disable "
            "first, live with it a few days, then remove. Packages on the do-not-touch list can't be ticked. "
            "adb has no command for app display names, so packages are listed by name."))
        row = QHBoxLayout()
        self.load_btn = tab.gate(QPushButton("&Load packages"), ADB_MODES)
        self.mark_btn = tab.gate(QPushButton("&Mark common bloat"), ADB_MODES)
        self.mark_btn.setToolTip("Ticks packages on the common bloat list (Facebook, Amazon, TikTok, carrier "
                                 "extras, silent app installers...). Nothing is removed until you press "
                                 "Disable or Remove.")
        self.clear_btn = QPushButton("&Clear ticks")
        self.only_marked = QCheckBox("Show &ticked only")
        for w in (self.load_btn, self.mark_btn, self.clear_btn, self.only_marked):
            row.addWidget(w)
        row.addStretch(1)
        self.count_lab = QLabel("")
        row.addWidget(self.count_lab)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.vendor = QComboBox()
        self.vendor.addItems(list(debloat.VENDOR_PREFIXES))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search packages")
        row.addWidget(QLabel("Vendor:"))
        row.addWidget(self.vendor)
        row.addWidget(self.search, 1)
        lay.addLayout(row)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(list(self.COLS))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.table, 1)
        act = QHBoxLayout()
        self.disable_btn = tab.gate(QPushButton("&Disable ticked"), ADB_MODES)
        self.remove_btn = tab.gate(QPushButton("&Remove ticked for user 0"), ADB_MODES)
        self.remove_btn.setProperty("danger", True)
        self.restore_btn = tab.gate(QPushButton("Re&store ticked"), ADB_MODES)
        for w in (self.disable_btn, self.remove_btn, self.restore_btn):
            act.addWidget(w)
        act.addStretch(1)
        lay.addLayout(act)
        act = QHBoxLayout()
        self.restore_all_btn = tab.gate(QPushButton("Restore &all recorded"), ADB_MODES)
        self.reapply_btn = tab.gate(QPushButton("Re-a&pply recorded list"), ADB_MODES)
        self.export_btn = tab.gate(QPushButton("&Export list..."), None)
        self.import_btn = tab.gate(QPushButton("&Import list..."), ADB_MODES)
        for w in (self.restore_all_btn, self.reapply_btn, self.export_btn, self.import_btn):
            act.addWidget(w)
        act.addStretch(1)
        lay.addLayout(act)
        self.data: list[tuple[str, str, str]] = []     # (package, state, type)
        self.guard: set[str] = set()
        self.marked: set[str] = set()
        self.load_btn.clicked.connect(self.load)
        self.mark_btn.clicked.connect(self.mark_common)
        self.clear_btn.clicked.connect(self.clear_marks)
        self.only_marked.toggled.connect(self.render)
        self.vendor.currentTextChanged.connect(self.render)
        self.search.textChanged.connect(self.render)
        self.table.itemChanged.connect(self.item_changed)
        self.disable_btn.clicked.connect(lambda: self.apply("disable"))
        self.remove_btn.clicked.connect(lambda: self.apply("remove"))
        self.restore_btn.clicked.connect(self.restore_selected)
        self.restore_all_btn.clicked.connect(self.restore_all)
        self.reapply_btn.clicked.connect(self.reapply)
        self.export_btn.clicked.connect(self.export)
        self.import_btn.clicked.connect(self.import_list)
        self.update_count()

    def state(self) -> DeviceState:
        return DeviceState(self.tab.dev.serial)

    def reset(self) -> None:
        self.data = []
        self.marked.clear()
        self.table.setRowCount(0)
        self.update_count()

    def load(self) -> None:
        common = self.common
        record = self.state().debloat_record() if self.tab.dev else {}

        def work(w):
            ops = self.tab.app.ops(w)
            # -u includes packages already removed for user 0, so they can be restored from here.
            system = parsers.parse_package_names(ops.qshell("pm list packages -s -u"))
            third = parsers.parse_package_names(ops.qshell("pm list packages -3 -u"))
            disabled = parsers.parse_package_names(ops.qshell("pm list packages -d"))
            installed = parsers.parse_package_names(ops.qshell("pm list packages"))
            guard = self.tab.app.protected | ops.dynamic_protected()
            # User apps only appear when they are known bloat (TikTok, Candy Crush and friends that carrier
            # installers drop in during setup) or already in this device's debloat record.
            wanted_user = {p for p in third if common.group(p) or p in record}
            rows = []
            for p in sorted(system | wanted_user):
                st = "removed" if p not in installed else "disabled" if p in disabled else "enabled"
                rows.append((p, st, "user" if p in third else "system"))
            return rows, guard

        def done(res):
            self.data, self.guard = res
            known = {p for p, _s, _t in self.data}
            self.marked &= known - self.guard
            self.render()

        self.tab.job(work, done)

    def mark_common(self) -> None:
        if not self.data:
            info(self, "Mark common bloat", "Press Load packages first.")
            return
        hits = [p for p, _s, _t in self.data if p not in self.guard and self.common.group(p)]
        new = [p for p in hits if p not in self.marked]
        self.marked.update(hits)
        self.vendor.setCurrentText("All")
        self.search.clear()
        self.render()
        if not hits:
            info(self, "Mark common bloat", "Nothing on this phone matches the common bloat list.")
            return
        groups = sorted({self.common.group(p) for p in hits})
        info(self, "Mark common bloat",
             f"Ticked {len(new)} package(s) from the common bloat list ({len(hits)} match in total), in: "
             f"{', '.join(groups)}.\n\nNothing has been removed. Ticked packages are listed first. Scroll "
             "through, untick anything you use, tick anything else you want gone, then press Disable ticked "
             "or Remove ticked.")

    def clear_marks(self) -> None:
        self.marked.clear()
        self.render()

    def item_changed(self, it: QTableWidgetItem) -> None:
        if it.column() != 0 or not (it.flags() & Qt.ItemFlag.ItemIsUserCheckable):
            return
        if it.checkState() == Qt.CheckState.Checked:
            self.marked.add(it.text())
        else:
            self.marked.discard(it.text())
        self.update_count()

    def update_count(self) -> None:
        self.count_lab.setText(f"{len(self.marked)} ticked")

    def render(self) -> None:
        vendor = self.vendor.currentText()
        q = self.search.text().strip().lower()
        only = self.only_marked.isChecked()
        record = self.state().debloat_record() if self.tab.dev else {}
        rows = [(p, s, t) for p, s, t in self.data
                if debloat.matches_vendor(p, vendor) and q in p.lower() and (not only or p in self.marked)]
        rows.sort(key=lambda r: (r[0] not in self.marked, r[0]))     # ticked first
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for i, (p, s, t) in enumerate(rows):
            it = QTableWidgetItem(p)
            notes = []
            if p in self.guard:
                it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                notes.append("do-not-touch")
            else:
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if p in self.marked else Qt.CheckState.Unchecked)
                group = self.common.group(p)
                if group:
                    notes.append(group)
                if p in record:
                    notes.append(f"recorded: {record[p]['mode']}")
            self.table.setItem(i, 0, it)
            self.table.setItem(i, 1, QTableWidgetItem(t))
            self.table.setItem(i, 2, QTableWidgetItem(s))
            self.table.setItem(i, 3, QTableWidgetItem("; ".join(notes)))
        self.table.blockSignals(False)
        self.update_count()

    def checked(self) -> list[str]:
        return sorted(p for p in self.marked if p not in self.guard)

    def apply(self, mode: str, pkgs: list[str] | None = None) -> None:
        pkgs = pkgs if pkgs is not None else self.checked()
        pkgs = [p for p in pkgs if p not in self.guard]
        if not pkgs:
            info(self, "Debloat", "Tick the packages first.")
            return
        listing = "\n".join(pkgs)
        dev = self.tab.dev
        if mode == "disable":
            if not confirm_device(self, dev, f"Disable {len(pkgs)} package(s) (pm disable-user):\n{listing}"):
                return
        elif not typed_confirm(self, dev, f"Remove {len(pkgs)} package(s) for user 0 (pm uninstall -k --user 0)",
                               listing, ["Reversible with Restore, but a wrong vendor service can break features."]):
            return
        record, model = DeviceState(dev.serial), dev.model

        def work(w):
            ops = self.tab.app.ops(w)
            return ops.debloat(pkgs, mode, self.tab.app.protected, record, model)

        def done(s):
            if self.tab.app.runner.dry_run:
                info(self, "Dry run", "Dry-run mode: the commands were printed in the log, not run.")
                return
            msg = f"{len(s.done)} {mode}d."
            if s.refused:
                msg += f"\nRefused (do-not-touch): {', '.join(s.refused)}"
            if s.skipped:
                msg += f"\nNot installed: {', '.join(s.skipped)}"
            if s.failed:
                msg += f"\nFailed: {', '.join(s.failed)}"
            self.marked -= set(s.done)
            info(self, "Debloat", msg)
            self.load()

        self.tab.job(work, done, dev=dev)

    def _restore(self, dev, pkgs: list[str]) -> None:
        st = DeviceState(dev.serial)
        rec = st.debloat_record()
        states = {p: s for p, s, _t in self.data}

        def work(w):
            ops = self.tab.app.ops(w)
            out, bad = [], []
            for p in pkgs:
                mode = rec.get(p, {}).get("mode") or ("disable" if states.get(p) == "disabled" else "remove")
                r = ops.restore_package(p, mode)
                if r.ok and "Failure" not in r.text and "not installed" not in r.text.lower():
                    if not r.dry:
                        st.forget_debloat(p)
                    out.append(p)
                else:
                    bad.append(p)
            return out, bad

        def done(res):
            ok, bad = res
            if self.tab.app.runner.dry_run:
                info(self, "Dry run", "Dry-run mode: the commands were printed in the log, not run.")
                return
            self.marked -= set(ok)
            msg = f"Restored {len(ok)} package(s)."
            if bad:
                msg += ("\nCould not restore: " + ", ".join(bad) + "\nA user app that was fully uninstalled "
                        "has to be reinstalled from its store.")
            info(self, "Restored", msg)
            self.load()

        self.tab.job(work, done, dev=dev)

    def restore_selected(self) -> None:
        pkgs = self.checked()
        dev = self.tab.dev
        if pkgs and confirm_device(self, dev, "Restore:\n" + "\n".join(pkgs)):
            self._restore(dev, pkgs)

    def restore_all(self) -> None:
        pkgs = list(self.state().debloat_record())
        dev = self.tab.dev
        if not pkgs:
            info(self, "Restore", "Nothing recorded for this device.")
            return
        if confirm_device(self, dev, "Restore every recorded package:\n" + "\n".join(pkgs)):
            self._restore(dev, pkgs)

    def reapply(self) -> None:
        rec = self.state().debloat_record()
        removes = [p for p, v in rec.items() if v["mode"] == "remove"]
        disables = [p for p, v in rec.items() if v["mode"] == "disable"]
        if removes:
            self.apply("remove", removes)
        if disables and self.tab.dev:           # the first dialog can outlast the phone's connection
            self.apply("disable", disables)
        if not rec:
            info(self, "Re-apply", "Nothing recorded for this device.")

    def export(self) -> None:
        if not self.tab.dev:
            return
        rec = self.state().debloat_record()
        model = (self.tab.dev.model or "device").replace(" ", "_")
        default = hostplatform.recipes_dir() / "lists" / f"{model}-bloat.txt"
        path, _ = QFileDialog.getSaveFileName(self, "Export removal list", str(default), "Text (*.txt)")
        if path:
            debloat.write_list(Path(path), list(rec), f"Debloat list exported from {self.tab.dev.model}\n"
                                                      "Use it in a recipe's debloat step or import it here.")
            info(self, "Exported", f"{len(rec)} package(s) written to {path}")

    def import_list(self) -> None:
        path = pick_files(self, "Debloat list", "Text (*.txt);;All files (*)")
        if not path:
            return
        if not self.data:
            info(self, "Import", "Press Load packages first, then import.")
            return
        wanted = debloat.read_list(Path(path[0]))
        hits = {p for p, _s, _t in self.data if p in wanted and p not in self.guard}
        self.marked |= hits
        self.render()
        info(self, "Imported", f"Ticked {len(hits)} of {len(wanted)} listed packages. Review, then Disable or "
                               "Remove.")


class AppsTab(Tab):
    title = "Apps"

    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        lay = QVBoxLayout(self)
        self.sub = QTabWidget()
        self.installed = InstalledPage(self)
        self.install = InstallPage(self)
        self.debloat = DebloatPage(self)
        self.sub.addTab(self.installed, "Installed")
        self.sub.addTab(self.install, "Install")
        self.sub.addTab(self.debloat, "Debloat")
        lay.addWidget(self.sub)

    def on_device(self, dev) -> None:
        self.installed.table.setRowCount(0)
        self.debloat.reset()
        if dev and dev.adb_ready:
            self.installed.refresh()

    def drop_files(self, paths: list[str]) -> None:
        self.install.add_paths(paths)
        self.sub.setCurrentWidget(self.install)
