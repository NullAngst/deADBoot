"""Android TV tab: get the box ready, connect to it over the network, push and install APKs."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLineEdit,
                             QListWidget, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ... import tvguide as guide
from ...tvconnect import TvConnector, TvResult, parse_address
from ..common import Tab, confirm_device, info, para, pick_files, warn
from ..installflow import InstallFlow


class TvTab(Tab):
    title = "Android TV"

    def __init__(self, app, parent=None):
        super().__init__(app, parent)
        self.handle = None          # the running connect, pair or search
        self.last_app = ""          # package of the last app installed from here, for the Open button
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        lay.addWidget(para(guide.INTRO))
        lay.addWidget(self._ready_box())
        lay.addWidget(self._connect_box())
        lay.addWidget(self._install_box())
        for text in (guide.TROUBLE, guide.AFTERWARDS):
            lay.addWidget(para(text))
        lay.addStretch(1)
        self.flow = InstallFlow(self, self, say=self.install_status.setText, changed=self.update_buttons)
        self.update_buttons()

    # ------------------------------------------------------------ layout

    def _ready_box(self) -> QGroupBox:
        box = QGroupBox("1. Get the TV ready (once)")
        lay = QVBoxLayout(box)
        self.kind = QComboBox()
        self.kind.addItems([label for label, _steps in guide.KINDS])
        row = QHBoxLayout()
        row.addWidget(self.kind)
        row.addStretch(1)
        lay.addLayout(row)
        self.steps = para(guide.KINDS[0][1], selectable=True)
        lay.addWidget(self.steps)
        self.kind.currentIndexChanged.connect(lambda i: self.steps.setText(guide.KINDS[i][1]))
        return box

    def _connect_box(self) -> QGroupBox:
        box = QGroupBox("2. Connect")
        lay = QVBoxLayout(box)
        lay.addWidget(para(guide.CONNECT_HELP))
        grid = QGridLayout()
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 1)
        self.address = QLineEdit(self.app.settings.tv_address)
        self.address.setPlaceholderText("TV's IP address, like 192.168.1.60")
        self.connect_btn = QPushButton("C&onnect")
        self.find_btn = QPushButton("&Find it for me")
        self.find_btn.setToolTip("Lists what announces adb on your network. Works for TVs with Wireless debugging on.")
        self.pair_address = QLineEdit()
        self.pair_address.setPlaceholderText("Pairing address with port, like 192.168.1.60:37811")
        self.code = QLineEdit()
        self.code.setPlaceholderText("6-digit code")
        self.pair_btn = QPushButton("&Pair")
        self.stop_btn = QPushButton("S&top")
        grid.addWidget(self.address, 0, 0, 1, 2)
        grid.addWidget(self.connect_btn, 0, 2)
        grid.addWidget(self.find_btn, 0, 3)
        grid.addWidget(para(guide.PAIR_HELP), 1, 0, 1, 4)
        grid.addWidget(self.pair_address, 2, 0)
        grid.addWidget(self.code, 2, 1)
        grid.addWidget(self.pair_btn, 2, 2)
        grid.addWidget(self.stop_btn, 2, 3)
        lay.addLayout(grid)
        self.found = QListWidget()
        self.found.setMaximumHeight(90)
        self.found.setVisible(False)
        self.found.setToolTip("Click one to fill in its address.")
        lay.addWidget(self.found)
        self.connect_status = para("", selectable=True)
        lay.addWidget(self.connect_status)
        self.connect_btn.clicked.connect(self.connect_tv)
        self.address.returnPressed.connect(self.connect_tv)
        self.pair_btn.clicked.connect(self.pair_tv)
        self.code.returnPressed.connect(self.pair_tv)
        self.find_btn.clicked.connect(self.find)
        self.stop_btn.clicked.connect(lambda: self.handle and self.handle.stop())
        self.found.itemClicked.connect(self.use_found)
        return box

    def _install_box(self) -> QGroupBox:
        box = QGroupBox("3. Push and install")
        lay = QVBoxLayout(box)
        lay.addWidget(para(guide.INSTALL_HELP))
        self.files = QListWidget()
        self.files.setMinimumHeight(70)
        self.files.setMaximumHeight(130)
        lay.addWidget(self.files)
        row = QHBoxLayout()
        self.add_btn = QPushButton("&Add APK or bundle...")
        self.clear_btn = QPushButton("C&lear")
        self.grant = QCheckBox("&Grant every permission it asks for")
        self.grant.setToolTip("Some phone apps ask for a permission, like storage, that a TV has no screen for.")
        for w in (self.add_btn, self.clear_btn, self.grant):
            row.addWidget(w)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.install_btn = QPushButton("Push and &install")
        self.open_btn = QPushButton("Op&en it on the TV")
        self.stop_install_btn = QPushButton("&Stop")
        for w in (self.install_btn, self.open_btn, self.stop_install_btn):
            row.addWidget(w)
        row.addStretch(1)
        lay.addLayout(row)
        self.install_status = para("", selectable=True)
        lay.addWidget(self.install_status)
        self.add_btn.clicked.connect(self.add)
        self.clear_btn.clicked.connect(self.files.clear)
        self.install_btn.clicked.connect(self.install)
        self.open_btn.clicked.connect(self.open_last)
        self.stop_install_btn.clicked.connect(lambda: self.flow.stop())
        return box

    # ------------------------------------------------------------ state

    def on_device(self, _dev) -> None:
        self.update_buttons()

    def update_buttons(self) -> None:
        connecting = self.handle is not None
        for w in (self.connect_btn, self.pair_btn, self.find_btn):
            w.setEnabled(not connecting)
        self.stop_btn.setEnabled(connecting)
        installing = self.flow.running
        dev = self.dev
        ready = bool(dev and dev.adb_ready)
        self.install_btn.setEnabled(ready and not installing)
        self.install_btn.setToolTip("" if ready else "Connect to the TV first.")
        self.stop_install_btn.setEnabled(installing)
        if self.flow.installed and not installing:
            app = self.flow.installed[-1].app
            if app.package and (app.tv_launcher or app.phone_launcher):
                self.last_app = app.package
        self.open_btn.setEnabled(ready and bool(self.last_app) and not installing)

    # ------------------------------------------------------------ connect

    def _start(self, text: str, work, done) -> None:
        """Run one connect, pair or search. work gets a TvConnector whose progress shows in the status line."""
        if self.handle is not None:
            return

        def finished(res) -> None:
            self.handle = None
            self.update_buttons()
            done(res)

        def failed(err: str) -> None:
            self.handle = None
            self.update_buttons()
            self.connect_status.setText("")
            self.job_failed(err)

        self.connect_status.setText(text)
        self.handle = self.app.jobs.run(
            lambda w: work(TvConnector(self.app.runner, w.cancel, w.progress.emit)), finished, failed,
            self.connect_status.setText)
        self.update_buttons()

    def connect_tv(self) -> None:
        address = self.address.text().strip()
        self._start("Connecting...", lambda c: c.connect(address), lambda res: self.connected(res, address))

    def pair_tv(self) -> None:
        address, code = self.pair_address.text().strip(), self.code.text()
        self._start("Pairing...", lambda c: c.pair(address, code), lambda res: self.connected(res, address))

    def connected(self, res: TvResult, address: str) -> None:
        self.connect_status.setText(res.text)
        if not res.ok:
            return
        self.code.clear()
        host = parse_address(address)[0]
        self.address.setText(host)
        if self.app.settings.tv_address != host:
            self.app.settings.tv_address = host         # without the port, since that one changes
            self.app.settings.save()
        self.app.window.select_serial(res.serial)

    def find(self) -> None:
        def done(services) -> None:
            self.found.clear()
            for s in services:
                self.found.addItem(f"{s.address}  {'pairing screen open' if 'pairing' in s.kind else s.name}")
            self.found.setVisible(bool(services))
            self.connect_status.setText("Click one to fill it in. Phones with Wireless debugging on are listed too."
                                        if services else guide.NONE_FOUND)
        self._start("Looking...", lambda c: c.discover(), done)

    def use_found(self, item) -> None:
        address, _sep, name = item.text().partition("  ")
        (self.pair_address if name == "pairing screen open" else self.address).setText(address)

    # ------------------------------------------------------------ install

    def add(self) -> None:
        self.drop_files(pick_files(self, "APK files or bundles", "Android packages (*.apk *.apks *.xapk);;All files (*)"))

    def drop_files(self, paths: list[str]) -> None:
        have = {self.files.item(i).text() for i in range(self.files.count())}
        skipped = []
        for p in dict.fromkeys(paths):
            if not p.lower().endswith((".apk", ".apks", ".xapk")):
                skipped.append(Path(p).name)
            elif p not in have:
                self.files.addItem(p)
        if skipped:
            warn(self, "Not an APK", ", ".join(skipped) + "\n\nThis tab installs .apk, .apks and .xapk files. To copy "
                                                          "other files to the TV, use the Files tab.")

    def install(self) -> None:
        paths = [Path(self.files.item(i).text()) for i in range(self.files.count())]
        dev = self.dev
        if not dev or self.flow.running:
            return
        if not paths:
            info(self, "Push and install", "Add an APK first.")
            return
        action = "Push and install:\n" + "\n".join(p.name for p in paths)
        if dev.tv is False:
            action += "\n\n" + guide.NOT_A_TV
        if confirm_device(self, dev, action):
            self.flow.install(dev, paths, {"reinstall": True, "grant": self.grant.isChecked()})

    def open_last(self) -> None:
        dev, package = self.dev, self.last_app
        if not dev or not package:
            return

        def done(r) -> None:
            self.install_status.setText("Dry run: the command is in the log." if r.dry else
                                        "Opened on the TV." if r.ok else f"The TV couldn't open {package}: {r.text[-300:]}")
        self.job(lambda w: self.app.ops(w).launch_app(package, tv=True), done, dev=dev)
