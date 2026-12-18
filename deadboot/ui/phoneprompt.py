"""A window that tells the person what to do on the phone while a job waits for it.

Shown from worker threads through DeviceOps.on_prompt / on_prompt_done. It doesn't block: the job keeps
checking the phone and closes the window once the phone reaches the state it was waiting for. Stop cancels
the job.
"""

from __future__ import annotations

import threading

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QMessageBox, QWidget


class PhonePrompt(QObject):
    show_sig = pyqtSignal(str, object)     # text, cancel event of the job
    hide_sig = pyqtSignal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.parent_widget = parent
        self.box: QMessageBox | None = None
        self.show_sig.connect(self._show)
        self.hide_sig.connect(self._hide)

    def attach(self, ops) -> None:
        """Route a DeviceOps' prompts to this window."""
        ops.on_prompt = lambda text: self.show_sig.emit(text, ops.cancel)
        ops.on_prompt_done = self.hide_sig.emit

    def _show(self, text: str, cancel: threading.Event) -> None:
        self._hide()
        box = QMessageBox(self.parent_widget)
        box.setWindowTitle("Do this on the phone")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(text)
        stop = box.addButton("Stop", QMessageBox.ButtonRole.RejectRole)
        box.setWindowModality(Qt.WindowModality.NonModal)
        box.buttonClicked.connect(lambda b: cancel.set() if b is stop else None)
        box.show()
        self.box = box

    def _hide(self) -> None:
        if self.box is not None:
            self.box.close()
            self.box = None
