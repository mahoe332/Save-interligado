"""Trabalho em segundo plano e perguntas feitas a partir de outras threads."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QMessageBox


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, function):
        super().__init__()
        self.function, self.signals = function, _Signals()

    def run(self):
        try:
            self.signals.done.emit(self.function())
        except Exception as exc:
            self.signals.failed.emit(str(exc))


class _Relay(QObject):
    """Entrega o resultado sempre na thread da interface."""

    def __init__(self, task, done, failed, registry):
        super().__init__()
        self.done_cb, self.failed_cb, self.registry = done, failed, registry
        task.signals.done.connect(self.on_done, Qt.QueuedConnection)
        task.signals.failed.connect(self.on_failed, Qt.QueuedConnection)

    @Slot(object)
    def on_done(self, value):
        self.registry.discard(self)
        self.done_cb(value)

    @Slot(str)
    def on_failed(self, text):
        self.registry.discard(self)
        self.failed_cb(text)


_running: set = set()


def background(function, done, failed):
    task = _Task(function)
    _running.add(_Relay(task, done, failed, _running))
    QThreadPool.globalInstance().start(task)


class PairingPrompt(QObject):
    asked = Signal(str, str, object)

    def __init__(self, parent):
        super().__init__(parent)
        self.asked.connect(self.show, Qt.QueuedConnection)

    def __call__(self, name: str, address: str) -> bool:
        """Chamado pela thread do servidor; bloqueia até o utilizador responder."""
        answer = {"ok": False, "event": threading.Event()}
        self.asked.emit(name, address, answer)
        answer["event"].wait(60)
        return answer["ok"]

    @Slot(str, str, object)
    def show(self, name, address, answer):
        box = QMessageBox(QMessageBox.Question, "Emparelhar dispositivo",
                          f"Aceitar «{name}» ({address})?", QMessageBox.Yes | QMessageBox.No, self.parent())
        box.setTextFormat(Qt.PlainText)
        box.setDefaultButton(QMessageBox.No)
        answer["ok"] = box.exec() == QMessageBox.Yes
        answer["event"].set()
