"""Janela principal (português europeu)."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFormLayout, QInputDialog, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QProgressBar, QTabWidget, QVBoxLayout,
                               QWidget)

from .. import __version__, profiles
from ..app import App
from ..net.server import DEFAULT_PORT, Server
from ..net.tls import lan_addresses
from ..steam.library import export_library
from ..sync import engine
from .profile_dialog import ProfileDialog
from .tasks import PairingPrompt, background
from .widgets import buttons, fill, selected, table

DIRECTIONS = (("Bidirecional", engine.BOTH), ("Android → Windows", engine.TO_WINDOWS),
              ("Windows → Android", engine.TO_ANDROID))
ACTIONS = {engine.TO_WINDOWS: "Android → Windows", engine.TO_ANDROID: "Windows → Android",
           engine.CONFLICT: "CONFLITO", engine.EQUAL: "Igual", engine.DELETED: "Apagado",
           engine.SKIPPED: "Ignorado"}
AUTO_INTERVAL_MS = 30_000


class MainWindow(QMainWindow):
    def __init__(self, app: App):
        super().__init__()
        self.app, self.server, self.plan, self.resolutions = app, None, None, {}
        self.busy = False
        app.hub.confirm_pairing = PairingPrompt(self)
        self.setWindowTitle(f"SaveBridge {__version__}")
        self.resize(980, 640)
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        for title, builder in (("Painel", self._dashboard), ("Biblioteca Steam", self._library),
                               ("Android", self._android), ("Jogos associados", self._games),
                               ("Sincronização", self._sync), ("Backups", self._backups),
                               ("Definições", self._settings)):
            page = QWidget()
            builder(QVBoxLayout(page))
            self.tabs.addTab(page, title)
        self.tabs.currentChanged.connect(lambda _: self.refresh())
        self.refresh_timer = QTimer(self, interval=3000, timeout=self.refresh_status)
        self.auto_timer = QTimer(self, interval=AUTO_INTERVAL_MS, timeout=self.run_auto)
        self.refresh_timer.start()
        self.auto_timer.start()
        self.refresh()

    # ---------- utilitários
    def warn(self, text: str):
        self.statusBar().showMessage(text[:200], 8000)
        box = QMessageBox(QMessageBox.Warning, "SaveBridge", text, QMessageBox.Ok, self)
        box.setTextFormat(Qt.PlainText)
        box.exec()

    def confirm(self, text: str) -> bool:
        box = QMessageBox(QMessageBox.Question, "Confirmar", text, QMessageBox.Yes | QMessageBox.No, self)
        box.setTextFormat(Qt.PlainText)
        box.setDefaultButton(QMessageBox.No)
        return box.exec() == QMessageBox.Yes

    def work(self, function, done):
        """Corre uma operação de cada vez fora da thread da interface."""
        if self.busy:
            return self.warn("Aguarde que a operação atual termine.")
        self.busy = True
        self.progress.setRange(0, 0)

        def finish(callback, value):
            self.busy = False
            self.progress.setRange(0, 1)
            self.progress.setValue(1)
            callback(value)

        background(function, lambda v: finish(done, v), lambda t: finish(self.warn, t))

    # ---------- páginas
    def _dashboard(self, layout):
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.recent = table(["Data (UTC)", "Direção", "Resultado"])
        layout.addWidget(self.recent)

    def _library(self, layout):
        layout.addWidget(buttons(("Procurar jogos", self.scan), ("Exportar JSON/CSV", self.export_games)))
        self.games = table(["Jogo", "App ID", "Instalado", "Pasta"])
        layout.addWidget(self.games)

    def _android(self, layout):
        layout.addWidget(buttons(("Ligar servidor", self.start_server), ("Emparelhar", self.pair),
                                 ("Revogar dispositivo", self.revoke)))
        self.pair_info = QLabel("O servidor está desligado.")
        self.pair_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.pair_info.setTextFormat(Qt.PlainText)
        self.pair_info.setWordWrap(True)
        self.qr = QLabel()
        layout.addWidget(self.pair_info)
        layout.addWidget(self.qr)
        self.devices = table(["Dispositivo", "Estado", "Jogo fechado confirmado"])
        self.apps = table(["Aplicação", "Package", "Versão"])
        layout.addWidget(self.devices, 1)
        layout.addWidget(self.apps, 2)

    def _games(self, layout):
        layout.addWidget(buttons(("Novo", self.new_profile), ("Editar", self.edit_profile),
                                 ("Remover", self.delete_profile), ("Importar", self.import_profile),
                                 ("Exportar", self.export_profile)))
        self.profiles = table(["Jogo", "App ID", "Package Android", "Estado", "Pasta Windows"])
        layout.addWidget(self.profiles)

    def _sync(self, layout):
        self.choice = QComboBox()
        self.direction = QComboBox()
        for label, value in DIRECTIONS:
            self.direction.addItem(label, value)
        self.choice.currentIndexChanged.connect(lambda _: self.clear_plan())
        self.direction.currentIndexChanged.connect(lambda _: self.clear_plan())
        layout.addWidget(self.choice)
        layout.addWidget(self.direction)
        layout.addWidget(buttons(("Analisar (simulação)", self.analyse),
                                 ("Conflito: usar Android", lambda: self.resolve("android")),
                                 ("Conflito: usar Windows", lambda: self.resolve("windows")),
                                 ("Sincronizar", self.synchronise)))
        self.diff = table(["Ficheiro", "Ação", "Motivo"])
        layout.addWidget(self.diff)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.outcome = QLabel()
        self.outcome.setTextFormat(Qt.PlainText)
        self.outcome.setWordWrap(True)
        layout.addWidget(self.outcome)

    def _backups(self, layout):
        layout.addWidget(buttons(("Repor no Windows", lambda: self.restore("windows")),
                                 ("Repor no Android", lambda: self.restore("android")),
                                 ("Abrir pasta", self.open_backup)))
        self.history = table(["Data (UTC)", "Jogo", "Direção", "Resultado", "Backup"])
        layout.addWidget(self.history)

    def _settings(self, layout):
        form = QFormLayout()
        layout.addLayout(form)
        self.steam_dir = QLineEdit(self.app.db.get("steam_dir", ""))
        self.backup_dir = QLineEdit(str(self.app.backups))
        self.port = QLineEdit(str(self.app.db.get("port", DEFAULT_PORT)))
        form.addRow("Pasta da Steam (vazio = automático)", self.steam_dir)
        form.addRow("Pasta de backups", self.backup_dir)
        form.addRow("Porta de rede", self.port)
        form.addRow("Idioma", QLabel("Português (Portugal)"))
        form.addRow("Confirmação", QLabel("Sempre na primeira sincronização e em perfis por validar."))
        layout.addWidget(buttons(("Guardar", self.save_settings)))
        layout.addStretch()

    # ---------- atualização
    def refresh(self):
        all_profiles = self.app.db.profiles()
        titles = {p["id"]: p["game"]["title"] for p in all_profiles}
        fill(self.profiles, [[p["game"]["title"], p["game"]["steam_app_id"],
                              ", ".join(p["game"]["android_packages"]), profiles.state_label(p),
                              ", ".join(p["windows"]["save_paths"])] for p in all_profiles],
             [p["id"] for p in all_profiles])
        current = self.choice.currentData()
        self.choice.blockSignals(True)
        self.choice.clear()
        for p in all_profiles:
            self.choice.addItem(f"{p['game']['title']} — {profiles.state_label(p)}", p["id"])
        self.choice.setCurrentIndex(max(0, self.choice.findData(current)) if all_profiles else -1)
        self.choice.blockSignals(False)
        history = self.app.db.history()
        fill(self.history, [[h["at"], titles.get(h["profile_id"], "?"), h["direction"], h["summary"],
                             h["backup_dir"]] for h in history], history)
        fill(self.recent, [[h["at"], h["direction"], h["summary"]] for h in history[:8]])
        self.refresh_status()

    def refresh_status(self):
        devices = self.app.db.devices()
        online = [d for d in devices if self.app.hub.online(d["id"])]
        rows = [[d["name"], "ligado" if d in online else "desligado",
                 "sim" if d in online and self.app.hub.device(d["id"]).games_closed else "não"] for d in devices]
        keep = self.devices.currentRow()
        fill(self.devices, rows, [d["id"] for d in devices])
        if 0 <= keep < len(rows):
            self.devices.selectRow(keep)
        apps = [a for d in online for a in self.app.hub.device(d["id"]).apps]
        fill(self.apps, [[a["label"], a["package"], a["version"]] for a in apps])
        scan = self.app.scan
        steam = "por analisar" if not scan else f"{len(scan.games)} jogo(s)" if scan.roots else "não encontrada"
        self.status.setText(f"Android: {len(online)} ligado(s) de {len(devices)} emparelhado(s)\n"
                            f"Steam: {steam}\nJogos associados: {len(self.app.db.profiles())}")

    # ---------- Steam
    def scan(self):
        def done(result):
            fill(self.games, [[g.name, g.appid, "sim" if g.installed else "não", g.game_dir] for g in result.games])
            self.refresh()
            if not result.roots:
                self.warn("Não encontrei a Steam. Indique a pasta em Definições.")
            elif result.errors:
                self.warn("Análise concluída com avisos:\n" + "\n".join(result.errors[:10]))

        self.work(self.app.scan_steam, done)

    def export_games(self):
        if not self.app.scan:
            return self.warn("Procure primeiro os jogos.")
        name, _ = QFileDialog.getSaveFileName(self, "Exportar", "savebridge-steam-library.json", "JSON (*.json)")
        if name:
            try:
                export_library(self.app.scan, Path(name))
            except OSError as exc:
                self.warn(str(exc))

    # ---------- Android
    def start_server(self):
        if self.server:
            return
        try:
            self.server = Server(self.app.hub, self.app.folder, port=int(self.app.db.get("port", DEFAULT_PORT)))
            self.server.start()
        except (OSError, ValueError) as exc:
            self.server = None
            return self.warn(f"Não foi possível ligar o servidor: {exc}")
        self.pair_info.setText(f"Servidor ligado em {', '.join(lan_addresses())}:{self.server.port}")

    def pair(self):
        self.start_server()
        if not self.server:
            return
        code = self.app.hub.start_pairing()
        address, ok = QInputDialog.getItem(self, "Emparelhar", "Endereço deste PC na rede do telemóvel:",
                                           lan_addresses(), 0, False)
        if not ok:
            return
        uri = self.server.pairing_uri(address, code)
        self.pair_info.setText(f"Endereço: {address}:{self.server.port}   Código: {code}   (válido 5 minutos)\n"
                               f"Impressão digital (compare no telemóvel): {self.server.fingerprint[:16]}\n"
                               "Leia o QR com a câmara do telemóvel ou introduza os dados na aplicação.")
        import qrcode

        matrix = qrcode.QRCode(border=4)
        matrix.add_data(uri)
        matrix.make()
        cells = matrix.get_matrix()
        image = QImage(len(cells), len(cells), QImage.Format_RGB32)
        for y, row in enumerate(cells):
            for x, dark in enumerate(row):
                image.setPixel(x, y, 0xFF000000 if dark else 0xFFFFFFFF)
        self.qr.setPixmap(QPixmap.fromImage(image).scaled(220, 220))

    def revoke(self):
        device_id = selected(self.devices)
        if device_id and self.confirm("Revogar o acesso deste dispositivo?"):
            self.app.hub.revoke(device_id)
            self.refresh_status()

    # ---------- perfis
    def new_profile(self):
        if not self.app.scan or not self.app.scan.games:
            return self.warn("Procure primeiro os jogos na Biblioteca Steam.")
        if ProfileDialog(self.app, profiles.new_profile("?", "0"), self).exec():
            self.refresh()

    def edit_profile(self, profile_id=None):
        profile_id = profile_id or selected(self.profiles)
        if profile_id and ProfileDialog(self.app, self.app.db.profile(profile_id), self).exec():
            self.clear_plan()
            self.refresh()

    def delete_profile(self):
        profile_id = selected(self.profiles)
        if profile_id and self.confirm("Remover este perfil? Os saves e os backups não são apagados."):
            self.app.db.delete_profile(profile_id)
            self.clear_plan()
            self.refresh()

    def import_profile(self):
        name, _ = QFileDialog.getOpenFileName(self, "Importar perfil", "", "JSON (*.json)")
        if not name:
            return
        try:
            profile = profiles.import_profile(Path(name))
        except (OSError, ValueError) as exc:
            return self.warn(str(exc))
        paths = "\n".join(profile["windows"]["save_paths"]) or "(nenhuma)"
        if self.confirm(f"Importar «{profile['game']['title']}»?\nPasta Windows indicada:\n{paths}\n"
                        "Confirme que é realmente a pasta de saves deste jogo."):
            self.app.db.save_profile(profile)
            self.refresh()

    def export_profile(self):
        profile_id = selected(self.profiles)
        if not profile_id:
            return
        name, _ = QFileDialog.getSaveFileName(self, "Exportar perfil", "perfil.json", "JSON (*.json)")
        if name:
            try:
                profiles.export_profile(self.app.db.profile(profile_id), Path(name))
            except OSError as exc:
                self.warn(str(exc))

    # ---------- sincronização
    def clear_plan(self):
        self.plan, self.resolutions = None, {}
        self.diff.setRowCount(0)
        self.outcome.setText("")

    def analyse(self):
        profile_id = self.choice.currentData()
        if not profile_id:
            return self.warn("Crie primeiro um jogo associado.")
        profile, direction, chosen = self.app.db.profile(profile_id), self.direction.currentData(), dict(self.resolutions)

        def done(plan):
            if (self.choice.currentData(), self.direction.currentData()) != (profile_id, direction):
                return  # a seleção mudou durante a análise
            self.plan = plan
            fill(self.diff, [[i.relpath, ACTIONS[i.action], i.reason] for i in plan.items],
                 [i.relpath for i in plan.items])
            summary = self.app.execute(plan, dry_run=True).message
            self.outcome.setText(f"{summary} Conflitos: {len(plan.of(engine.CONFLICT))}. " + " ".join(plan.warnings))

        self.work(lambda: self.app.plan(profile, direction, chosen), done)

    def resolve(self, side: str):
        rel = selected(self.diff)
        if not rel:
            return self.warn("Selecione um ficheiro na lista.")
        self.resolutions[rel] = side
        self.analyse()

    def synchronise(self):
        plan = self.plan
        if not plan:
            return self.warn("Faça primeiro a análise.")
        ops = plan.of(*engine.WRITES)
        lines = "\n".join(f"{ACTIONS[i.action]}: {i.relpath}" for i in ops[:15])
        text = f"{plan.profile['game']['title']}: escrever {len(ops)} ficheiro(s)? É feito backup antes.\n{lines}"
        if not plan.profile["compatibility"]["validated"]:
            text = "ATENÇÃO: este perfil ainda não está validado. O jogo pode não aceitar o save.\n\n" + text
        if not self.confirm(text):
            return

        def done(result):
            self.clear_plan()
            self.outcome.setText(result.message)
            self.refresh()

        self.work(lambda: self.app.execute(plan, dry_run=False, confirmed=True, allow_experimental=True), done)

    def run_auto(self):
        if self.busy or not any(p["sync"]["auto"] for p in self.app.db.profiles()):
            return

        def done(messages):
            if messages:
                self.statusBar().showMessage(" | ".join(messages), 10000)

        self.work(self.app.auto_sync_all, done)

    # ---------- backups
    def restore(self, side: str):
        row = selected(self.history)
        if not row or not row["backup_dir"]:
            return self.warn("Selecione uma linha do histórico que tenha backup.")
        if not self.confirm(f"Repor os ficheiros do lado {side} a partir deste backup?"):
            return
        try:
            profile = self.app.db.profile(row["profile_id"])
        except KeyError:
            return self.warn("O perfil já não existe; copie os ficheiros da pasta de backup.")

        def done(files):
            self.refresh()
            QMessageBox.information(self, "SaveBridge", f"{len(files)} ficheiro(s) repostos.")

        self.work(lambda: self.app.restore(profile, Path(row["backup_dir"]), side), done)

    def open_backup(self):
        row = selected(self.history)
        folder = Path(row["backup_dir"]) if row and row["backup_dir"] else self.app.backups
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def save_settings(self):
        port = self.port.text().strip()
        if not port.isdigit() or not 1024 <= int(port) <= 65535:
            return self.warn("A porta tem de estar entre 1024 e 65535.")
        self.app.db.set("port", int(port))
        self.app.db.set("steam_dir", self.steam_dir.text().strip())
        self.app.db.set("backup_dir", self.backup_dir.text().strip())
        self.statusBar().showMessage("Guardado. A porta nova aplica-se no próximo arranque.", 6000)

    def closeEvent(self, event):
        if self.busy:
            self.warn("Há uma operação em curso. Aguarde antes de fechar.")
            return event.ignore()
        self.refresh_timer.stop()
        self.auto_timer.stop()
        if self.server:
            self.server.stop()
            self.server = None
        event.accept()


def run() -> int:
    qt = QApplication.instance() or QApplication(sys.argv)
    qt.setStyle("Fusion")
    window = MainWindow(App())
    window.show()
    return qt.exec()
