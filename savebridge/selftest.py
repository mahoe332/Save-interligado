"""Verificação rápida do executável compilado: interface, TLS, base de dados e cópia atómica."""
from __future__ import annotations

import os
import tempfile
import traceback
from pathlib import Path


def run(out: str = "") -> int:
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from PySide6.QtWidgets import QApplication

            from .app import App
            from .gui.main_window import MainWindow
            from .net.server import Server
            from .sync.sides import LocalSide

            qt = QApplication.instance() or QApplication([])
            app = App(Path(tmp))
            window = MainWindow(app)
            server = Server(app.hub, Path(tmp), "127.0.0.1", 0)
            server.start()
            server.stop()
            (Path(tmp) / "s").mkdir()
            side = LocalSide(Path(tmp) / "s")
            side.write("a.sav", b"x")
            assert side.read("a.sav") == b"x"
            window.close()
            qt.processEvents()
            app.db.close()
        report, code = "OK", 0
    except Exception:
        report, code = traceback.format_exc(), 1
    if out:  # o .exe sem consola não mostra o stdout
        Path(out).write_text(report, encoding="utf-8")
    else:
        print(report)
    return code
