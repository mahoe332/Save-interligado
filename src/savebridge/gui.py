"""Interface gráfica PySide6 do SaveBridge (pt-BR).

Abas: Início, Biblioteca Steam, Jogos associados, Sincronização, Backups,
Configurações. Toda a lógica fica no núcleo; aqui só apresentação e
confirmações do usuário.
"""
from __future__ import annotations

import socket
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QScrollArea,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from . import __version__
from .adb_bridge import AdbBridge
from .automatch import build_matches, phone_only_matches
from .diagnostics import DetailLog, format_android_report, format_matches
from .db import Database, backup_base_dir, default_data_dir
from .discovery import discover_windows_saves
from .lan import DEFAULT_PORT, SaveBridgeServer
from .profiles import GameProfile, load_v03_profiles, suggest_matches
from .steam import games_to_csv, games_to_json, is_game_running, scan_steam
from .sync import execute_sync, mirror_is_complete, restore_backup

_VENDOR = Path(__file__).resolve().parents[1] / "vendor"
if _VENDOR.is_dir() and str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

STATUS_LABELS = {
    "compatible_direct": "Compatível — cópia direta validada",
    "conversion_available": "Conversão disponível — adaptador validado",
    "conversion_experimental": "Conversão experimental — requer confirmação",
    "path_unconfigured": "Caminho por configurar",
    "save_inaccessible": "Save inacessível",
    "incompatible": "Incompatível",
    "conflict": "Conflito",
    "validation_error": "Erro de validação",
}


def _local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class _AdbPairWorker(QThread):
    """Espera o celular ler o QR, pareia e conecta sozinho (mDNS + ADB)."""
    status = Signal(str)
    done = Signal(bool, str)

    def __init__(self, adb: AdbBridge, service: str, password: str):
        super().__init__()
        self.adb = adb
        self.service = service
        self.password = password
        self.stop = False

    def run(self):
        import time
        deadline = time.time() + 300
        paired = False
        paired_at = 0.0
        last_note = ""
        while time.time() < deadline and not self.stop:
            if self.adb.use_first_device():
                self.done.emit(True, self.adb.serial or "")
                return
            services = self.adb.mdns_services()
            for svc in services:
                if svc["type"] == "_adb-tls-pairing._tcp" and \
                        svc["name"] == self.service and not paired:
                    self.status.emit("Celular leu o QR. Pareando…")
                    ok, out = self.adb.pair(svc["addr"], self.password)
                    if ok:
                        paired = True
                        paired_at = time.time()
                        self.status.emit(
                            "Pareado. Procurando o celular para conectar… "
                            "mantenha a tela da Depuração sem fio aberta "
                            "no celular.")
                    else:
                        self.status.emit(f"Pareamento falhou: {out}")
                if paired and svc["type"] == "_adb-tls-connect._tcp":
                    ok, out = self.adb.connect(svc["addr"])
                    if ok:
                        self.done.emit(True, svc["addr"])
                        return
                    note = f"tentando conectar em {svc['addr']}: {out}"
                    if note != last_note:
                        last_note = note
                        self.status.emit(
                            "Pareado, mas a conexão ainda não respondeu. "
                            "Mantenha a Depuração sem fio ligada e a tela "
                            "dela aberta no celular; continuo tentando. "
                            "Ou digite o endereço abaixo.")
            if paired and time.time() - paired_at > 25 and not any(
                    svc["type"] == "_adb-tls-connect._tcp"
                    for svc in services):
                note = "sem anuncio de conexao"
                if note != last_note:
                    last_note = note
                    self.status.emit(
                        "Pareado, mas o celular não anunciou a conexão. "
                        "Volte à tela da Depuração sem fio no celular "
                        "(sem sair dela) ou digite abaixo o endereço "
                        "IP:porta que aparece nessa tela.")
            time.sleep(2)
        if not self.stop:
            self.done.emit(False, "tempo esgotado")


class _AdbAutoWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, adb: AdbBridge):
        super().__init__()
        self.adb = adb

    def run(self):
        serial = self.adb.auto_connect()
        self.done.emit(serial is not None, serial or "")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"SaveBridge {__version__}")
        self.resize(980, 640)
        self.db = Database()
        self.install = None
        self.server: SaveBridgeServer | None = None
        self.matches = []
        self._report_seen = 0
        self._sync_job = None
        self.adb = AdbBridge()
        self._adb_checked = False
        self._adb_auto_worker = None
        self._adb_auto_at = 0.0
        self._adb_candidate_cache = {}
        self._games_logged = False
        self.data_dir = default_data_dir()
        self.backup_dir = backup_base_dir()
        self.detail_log = DetailLog(
            self.data_dir / "savebridge-detalhado.log")
        self._diag_signature = ""
        import platform
        self.detail_log.write(
            f"=== SaveBridge {__version__} aberto | "
            f"{platform.system()} {platform.release()} | "
            f"dados em {self.data_dir} ===")

        self.setStyleSheet("""
            QWidget { font-size: 15px; background: #0f172a; color: #e8eefc;
                      font-family: "Segoe UI", sans-serif; }
            QLabel { background: transparent; color: #e8eefc; }
            QTabWidget::pane { border: none; background: #0f172a; }
            QTabBar::tab { padding: 12px 20px; font-size: 15px;
                           background: #16213c; color: #aebbd6;
                           border: none; border-radius: 10px;
                           margin: 4px 2px; }
            QTabBar::tab:selected { background: #24355c; color: #ffffff;
                                    font-weight: bold; }
            QTabBar::tab:hover { background: #1d2c4e; color: #ffffff; }
            QPushButton { padding: 12px 18px; border-radius: 12px;
                          border: 1px solid #33497a; background: #1b2a4a;
                          color: #e8eefc; font-size: 15px; }
            QPushButton:hover { background: #24355c; }
            QPushButton:pressed { background: #2c4170; }
            QPushButton:disabled { color: #71809f; background: #141f38; }
            QListWidget { border: 1px solid #26365c; border-radius: 14px;
                          padding: 10px; font-size: 15px;
                          background: #131e36; color: #e8eefc; }
            QListWidget::item { padding: 8px; border-radius: 8px; }
            QListWidget::item:selected { background: #24355c; }
            QTextEdit, QLineEdit, QTableWidget {
                border: 1px solid #26365c; border-radius: 12px;
                background: #131e36; color: #dbe5fa; font-size: 13px;
                padding: 6px; }
            QHeaderView::section { background: #1b2a4a; color: #e8eefc;
                                   padding: 8px; border: none; }
            QScrollArea { border: none; background: #0f172a; }
            QMessageBox { background: #16213c; }
        """)
        tabs = QTabWidget()
        tabs.addTab(self._dashboard_tab(), "Início")
        tabs.addTab(self._library_tab(), "Meus jogos da Steam")
        tabs.addTab(self._associations_tab(), "Ligar um jogo na mão")
        tabs.addTab(self._sync_tab(), "Sincronizar na mão")
        tabs.addTab(self._backups_tab(), "Cópias de segurança")
        tabs.addTab(self._settings_tab(), "Configurações")
        self.setCentralWidget(tabs)
        self.refresh_dashboard()
        # Automático desde a abertura: escaneia a Steam, liga o servidor e
        # a descoberta na rede para o celular achar este PC sozinho.
        self.do_scan(silent=True)
        self.ensure_server()
        self._phone_timer = QTimer(self)
        self._phone_timer.timeout.connect(self.check_phone)
        self._phone_timer.start(1500)

    # -- Início -----------------------------------------------------------
    def _status_card(self, title: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
            " stop:0 #1b2a4a, stop:1 #16213c);"
            " border: 1px solid #2c4170; border-radius: 16px; }"
            "QLabel { background: transparent; }")
        inner = QVBoxLayout(card)
        heading = QLabel(title)
        heading.setStyleSheet("font-size: 13px; color: #8fb3ff; letter-spacing: 1px;"
                              " font-weight: bold;")
        value = QLabel("…")
        value.setWordWrap(True)
        value.setStyleSheet("font-size: 17px; font-weight: bold;"
                            " color: #ffffff;")
        inner.addWidget(heading)
        inner.addWidget(value)
        return card, value

    def _dashboard_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(14)
        layout.setContentsMargins(22, 18, 22, 18)

        title = QLabel("🎮 Continue seu jogo no PC ou no celular")
        title.setStyleSheet("font-size: 30px; font-weight: bold;"
                            " color: #ffffff;")
        layout.addWidget(title)
        subtitle = QLabel(
            "1) Abra o SaveBridge no celular, na mesma rede Wi-Fi.  "
            "2) Espere os três cartões abaixo ficarem prontos.  "
            "3) Aperte o botão verde. O programa acha as pastas sozinho "
            "e faz cópia de segurança antes de trocar qualquer arquivo.")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #aebbd6; font-size: 16px;")
        layout.addWidget(subtitle)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        card1, self.steam_status = self._status_card("1 · SEUS JOGOS NO PC")
        card2, self.phone_status = self._status_card("2 · SEU CELULAR")
        card3, self.ready_status = self._status_card("3 · PRONTO PARA SINCRONIZAR")
        for card in (card1, card2, card3):
            cards.addWidget(card)
        layout.addLayout(cards)

        self.dashboard_label = QLabel()
        self.dashboard_label.setWordWrap(True)
        self.dashboard_label.setStyleSheet("color: #c6d4f2; font-size: 15px;")
        layout.addWidget(self.dashboard_label)

        self.big_sync_btn = QPushButton("SINCRONIZAR AGORA")
        self.big_sync_btn.setMinimumHeight(72)
        self.big_sync_btn.setStyleSheet(
            "font-size: 24px; font-weight: bold; color: white;"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
            " stop:0 #16a34a, stop:1 #22c55e); border: none;"
            " border-radius: 18px;")
        self.big_sync_btn.clicked.connect(self.do_sync_all)
        layout.addWidget(self.big_sync_btn)

        layout.addWidget(QLabel("<b>Jogos que eu encontrei</b>"))
        self.match_list = QListWidget()
        self.match_list.setMinimumHeight(110)
        layout.addWidget(self.match_list)

        layout.addWidget(QLabel(
            "<b>Jogos varridos no celular/Odin</b> "
            "(a varredura do app aparece aqui, com o resultado da "
            "última sincronização de cada um)"))
        self.phone_games_list = QListWidget()
        self.phone_games_list.setMinimumHeight(90)
        self.phone_games_list.addItem(
            "Ainda não recebi a varredura do celular. Abra o app e "
            "toque em “Varrer jogos e saves neste aparelho”.")
        layout.addWidget(self.phone_games_list)

        row = QHBoxLayout()
        scan_btn = QPushButton("Procurar jogos de novo")
        scan_btn.clicked.connect(self.do_scan)
        copy_log_btn = QPushButton("Copiar informações para enviar")
        copy_log_btn.setToolTip(
            "Copia o registro detalhado. Cole na conversa se algo "
            "não funcionar, para eu corrigir.")
        copy_log_btn.clicked.connect(self.do_copy_log)
        self.details_btn = QPushButton("Mostrar detalhes técnicos")
        self.details_btn.setCheckable(True)
        self.details_btn.toggled.connect(self._toggle_details)
        row.addWidget(scan_btn)
        adb_btn = QPushButton("Ligar celular (QR uma vez ou cabo)")
        adb_btn.setToolTip(
            "Para jogos cuja pasta o Android bloqueia: ligue uma vez "
            "pela Depuração sem fio (QR code) ou pelo cabo USB.")
        adb_btn.clicked.connect(self.do_adb_connect)
        row.addWidget(adb_btn)
        row.addWidget(copy_log_btn)
        row.addWidget(self.details_btn)
        row.addStretch()
        layout.addLayout(row)

        self.dashboard_log = QTextEdit(readOnly=True)
        self.dashboard_log.setVisible(False)
        self.dashboard_log.setMaximumHeight(180)
        layout.addWidget(self.dashboard_log)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def _toggle_details(self, shown: bool):
        self.dashboard_log.setVisible(shown)
        self.details_btn.setText(
            "Esconder detalhes técnicos" if shown
            else "Mostrar detalhes técnicos")

    def ensure_server(self):
        if self.server is not None:
            return True
        mirror = self.data_dir / "android-mirror"
        ssl_context, fingerprint = None, ""
        try:
            from .tls import server_context, short_fingerprint
            ssl_context, fingerprint = server_context(
                self.data_dir / "tls")
            self.log_detail(
                "Conversa com o celular criptografada (TLS). "
                f"Impressão digital deste PC: "
                f"{short_fingerprint(fingerprint)}…")
        except Exception as exc:
            self.log_detail(
                f"Não consegui ligar a criptografia ({exc}); seguindo "
                "sem ela nesta abertura, só na rede local.")
        self.server = SaveBridgeServer(
            self.db, mirror, port=DEFAULT_PORT,
            ssl_context=ssl_context, fingerprint=fingerprint)
        try:
            self.server.start()
            self.server.start_discovery()
        except OSError as exc:
            self.log(f"Não consegui ligar o servidor do celular: {exc}")
            self.server = None
            return False
        self.log(f"Aguardando o celular na rede local "
                 f"({_local_ip()}:{self.server.port}). Abra o SaveBridge "
                 "no celular; ele acha este PC sozinho.")
        return True


    def _maybe_auto_connect_adb(self, force: bool = False):
        """O pareamento por QR é uma vez só. Depois disso, com a
        Depuração sem fio ligada (ou o cabo ligado), o programa
        reconecta sozinho em segundo plano — sem QR, sem digitar nada."""
        import time
        if not self.adb.available or self.adb.serial:
            return
        if self._adb_auto_worker is not None and \
                self._adb_auto_worker.isRunning():
            return
        if not force and time.time() - self._adb_auto_at < 15:
            return
        blocked = any(m.status == "sem_save_celular" for m in self.matches)
        if not force and not blocked:
            return
        self._adb_auto_at = time.time()
        worker = _AdbAutoWorker(self.adb)
        self._adb_auto_worker = worker

        def finished(ok, info):
            if ok:
                self.log(f"Celular reconectado sozinho ({info}).")
                self.rebuild_matches()
                self.refresh_dashboard()
        worker.done.connect(finished)
        worker.start()

    def _pairing_code_hint(self) -> str:
        if not self.server.fingerprint:
            return ""
        from .tls import short_fingerprint
        return ("\n\nConfira se o celular mostra o código "
                f"{short_fingerprint(self.server.fingerprint)}.")

    def check_phone(self):
        if self.server is None:
            return
        for event in self.server.drain_events():
            self.log_detail(f"[rede] {event}")
        # Pedido de pareamento vindo do celular: confirmar aqui, sem código.
        for req in list(self.server.pending_pair_requests):
            answer = QMessageBox.question(
                self, "Parear celular",
                f"O aparelho “{req['device_name']}” quer parear com este PC. "
                "É o seu celular?" + self._pairing_code_hint())
            if answer == QMessageBox.Yes:
                self.server.approve_pairing(req["request_id"])
                self.log(f"Celular pareado: {req['device_name']}")
            else:
                self.server.deny_pairing(req["request_id"])
                self.log(f"Pareamento recusado: {req['device_name']}")
            self.refresh_dashboard()
        if self.server.report_version != self._report_seen:
            self._report_seen = self.server.report_version
            self.rebuild_matches()
        self._maybe_auto_connect_adb()
        if self.server.sync_requested:
            self.server.sync_requested = False
            self.log("Sincronização pedida pelo celular.")
            self.do_sync_all()
        self._advance_sync_job()


    # -- ligação ADB (QR code / cabo) --------------------------------------
    def do_adb_connect(self):
        if not self.adb.available:
            QMessageBox.warning(
                self, "Falta um componente",
                "Não achei o adb.exe dentro da pasta do SaveBridge. "
                "Extraia o zip inteiro de novo e abra por lá.")
            return
        if self.adb.use_first_device():
            self.log(f"Celular já ligado por ADB: {self.adb.serial}")
            self.rebuild_matches()
            self.refresh_dashboard()
            QMessageBox.information(
                self, "Celular ligado",
                "O celular já está ligado. Aperte SINCRONIZAR AGORA.")
            return
        import io
        import secrets
        import string
        alphabet = string.ascii_letters + string.digits
        service = "savebridge-" + "".join(
            secrets.choice(alphabet) for _ in range(10))
        password = "".join(secrets.choice(alphabet) for _ in range(12))
        dialog = QDialog(self)
        dialog.setWindowTitle("Ligar o celular")
        layout = QVBoxLayout(dialog)
        instructions = QLabel(
            "<b>Jeito sem fio — o QR é uma vez só:</b><br>"
            "Depois de parear, o programa reconecta sozinho sempre que "
            "a Depuração sem fio estiver ligada. Você não lê QR de novo "
            "nem digita endereço.<br>"
            "1) No celular, abra Configurações → Opções do desenvolvedor "
            "→ <b>Depuração sem fio</b> e ligue a chave.<br>"
            "2) Toque em <b>Parear dispositivo com QR code</b> e aponte "
            "a câmera para este código.<br>"
            "3) Pronto: eu pareio e conecto sozinho.<br><br>"
            "<b>Ou pelo cabo:</b> ligue o celular no PC com o cabo USB, "
            "aceite o aviso “Permitir depuração USB” no celular e "
            "feche esta janela — eu detecto sozinho.")
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        try:
            import segno
            buffer = io.BytesIO()
            segno.make(f"WIFI:T:ADB;S:{service};P:{password};;").save(
                buffer, kind="png", scale=7, border=2)
            pixmap = QPixmap()
            pixmap.loadFromData(buffer.getvalue())
            qr_label = QLabel()
            qr_label.setPixmap(pixmap)
            qr_label.setAlignment(Qt.AlignCenter)
            layout.addWidget(qr_label)
        except Exception as exc:  # QR é conveniência, cabo continua valendo
            layout.addWidget(QLabel(f"(não consegui gerar o QR: {exc})"))
        status = QLabel("Esperando o celular ler o código…")
        status.setWordWrap(True)
        layout.addWidget(status)
        manual_row = QHBoxLayout()
        manual_addr = QLineEdit()
        manual_addr.setPlaceholderText(
            "Endereço da tela Depuração sem fio (ex.: 192.168.1.50:37123)")
        manual_btn = QPushButton("Conectar")
        manual_row.addWidget(manual_addr)
        manual_row.addWidget(manual_btn)
        layout.addLayout(manual_row)
        layout.addWidget(QLabel(
            "Se ficar em “Pareado. Conectando…”, digite aqui o endereço "
            "IP:porta que a tela da Depuração sem fio mostra no celular "
            "e aperte Conectar."))
        worker = _AdbPairWorker(self.adb, service, password)
        worker.status.connect(status.setText)

        def finished(ok, info):
            if ok:
                status.setText("✓ Celular ligado!")
                self.log(f"Celular ligado por ADB: {info}")
                self.rebuild_matches()
                self.refresh_dashboard()
                QTimer.singleShot(900, dialog.accept)
            else:
                status.setText(
                    "Não consegui ligar. Confira se a Depuração sem fio "
                    "está ligada e tente de novo, ou use o cabo USB.")
                self.log_detail(f"ADB QR falhou: {info}")
        worker.done.connect(finished)

        def manual_connect():
            addr = manual_addr.text().strip()
            if not addr:
                status.setText("Digite o endereço IP:porta da tela da "
                               "Depuração sem fio.")
                return
            status.setText(f"Conectando em {addr}…")
            ok, out = self.adb.connect(addr)
            if ok or self.adb.use_first_device():
                finished(True, self.adb.serial or addr)
            else:
                status.setText(
                    f"Não conectou ({out}). Confira o endereço na tela "
                    "da Depuração sem fio — a porta muda cada vez que "
                    "ela é ligada.")
                self.log_detail(f"ADB manual falhou em {addr}: {out}")
        manual_btn.clicked.connect(manual_connect)
        manual_addr.returnPressed.connect(manual_connect)
        dialog.finished.connect(lambda: setattr(worker, "stop", True))
        worker.start()
        dialog.exec()

    def _inject_adb_candidates(self, apps, wanted: set):
        """Só os jogos casados com a Steam e sem save acessível ganham
        candidato via ADB (antes varria os 129 apps e travava a tela)."""
        if not wanted or not self.adb.available:
            return apps
        if not self.adb.serial:
            self.adb.use_first_device()
        if not self.adb.serial:
            return apps
        for app in apps:
            if app["package"] not in wanted or app.get("save_candidates"):
                continue
            if app["package"] in self._adb_candidate_cache:
                candidate = self._adb_candidate_cache[app["package"]]
            else:
                title = next((m.title for m in self.matches
                              if m.android_package == app["package"]),
                             app.get("name", ""))
                pc_hint = next((m.windows_path for m in self.matches
                                if m.android_package == app["package"]
                                and m.windows_path), "")
                pc_files = []
                if pc_hint:
                    from pathlib import Path as _P
                    hint_dir = _P(pc_hint)
                    if hint_dir.is_dir():
                        pc_files = [f.name for f in hint_dir.iterdir()
                                    if f.is_file() and f.suffix.lower()
                                    in (".sav", ".save", ".sjson",
                                        ".bin", ".dat", ".profile")]
                candidate = self.adb.candidate_for_package(
                    app["package"], title, pc_save_path=pc_hint,
                    pc_save_files=pc_files)
                self._adb_candidate_cache[app["package"]] = candidate
                for line in getattr(self.adb, "last_scan_detail", []):
                    self.log_detail(f"varredura {app['package']}: {line}")
                self.log_detail(
                    f"run-as {app['package']}: "
                    + self.adb.run_as_probe(app["package"]))
                self.log_detail(
                    f"flags {app['package']}: "
                    + self.adb.package_flags(app["package"]))
                if candidate:
                    self.log_detail(
                        f"ADB achou save de {app['package']}: "
                        f"{candidate['path']} "
                        f"({len(candidate['files'])} arquivo(s): "
                        + ", ".join(f["rel"]
                                    for f in candidate["files"][:20]) + ")")
                else:
                    self.log_detail(
                        f"ADB não achou save de {app['package']}. "
                        "Conteúdo das pastas dele:\n"
                        + self.adb.describe_package_folder(app["package"])
                        + "\nConfiguração/logs do jogo:\n"
                        + (self.adb.config_hints(app["package"])
                           or "(sem .ini/.log)")
                        + "\nArquivos de save recentes no aparelho:\n"
                        + self.adb.recent_save_files())
            if candidate:
                app["save_candidates"] = [candidate]
        return apps

    def rebuild_matches(self):
        if not self.install:
            return
        if self.server is not None:
            self.server.steam_titles = [g.name
                                        for g in self.install.games]
        apps = self.server.android_apps if self.server else []
        known = {}
        for assoc in self.db.list_associations():
            if not assoc["confirmed"]:
                continue
            entry = {"android_package": assoc["android_package"]}
            if assoc.get("profile_json"):
                try:
                    import json as _json
                    paths = _json.loads(assoc["profile_json"]).get(
                        "windows", {}).get("save_paths", [])
                    if paths:
                        entry["windows_path"] = paths[0]
                except (ValueError, AttributeError):
                    pass
            known[str(assoc["steam_app_id"])] = entry
        pc_saves = self.backup_dir.parent / "pc-saves"
        self.matches = build_matches(self.install.games, apps,
                                     self.install.root, known=known,
                                     pc_saves_root=pc_saves)
        used = {m.android_package for m in self.matches
                if m.android_package}
        wanted = {m.android_package for m in self.matches
                  if m.status == "sem_save_celular" and m.android_package}
        # Jogos do celular sem correspondente na Steam instalada também
        # entram na varredura: sincronizam com a pasta do programa.
        wanted |= {a["package"] for a in apps
                   if a.get("is_game") and a["package"] not in used
                   and not a.get("save_candidates")}
        if wanted:
            apps = self._inject_adb_candidates(apps, wanted)
        self.matches = build_matches(self.install.games, apps,
                                     self.install.root, known=known,
                                     pc_saves_root=pc_saves)
        used = {m.android_package for m in self.matches
                if m.android_package
                and m.status != "sem_correspondencia"}
        self.matches += phone_only_matches(apps, used, pc_saves)
        self.match_list.clear()
        friendly = {
            "pronto": "✓ Pronto para sincronizar",
            "sem_save_pc": "⚠ Achei no celular, falta achar a pasta no PC",
            "sem_save_celular": "⚠ Achei o jogo no celular, mas a pasta "
                                "de save dele não está acessível",
            "ambiguo": "? Não tenho certeza de qual é — não vou adivinhar",
        }
        shown = 0
        for match in self.matches:
            if match.status == "sem_correspondencia":
                continue
            shown += 1
            self.match_list.addItem(
                f"{match.title}  —  {friendly.get(match.status, match.status)}")
        if apps and shown == 0:
            self.match_list.addItem(
                "Nenhum jogo do celular combinou com os da Steam ainda. "
                "Aperte “Copiar informações para enviar” e cole na "
                "conversa que eu descubro o motivo.")
        self._fill_phone_games(apps)
        ready = [m for m in self.matches if m.ready]
        running = [m.title for m in ready if self._game_running(m)]
        if running:
            answer = QMessageBox.question(
                self, "Jogo aberto?",
                "Estes jogos parecem abertos no PC: "
                + ", ".join(running)
                + ".\n\nTrocar o save com o jogo aberto pode fazer ele "
                "sobrescrever o progresso ao fechar. Se o jogo NÃO "
                "está aberto, pode seguir mesmo assim.\n\n"
                "Sincronizar mesmo assim?")
            if answer != QMessageBox.Yes:
                return
        if apps:
            self.log(f"Celular reportou {len(apps)} app(s). "
                     f"{len(ready)} jogo(s) prontos para sincronizar "
                     "com um clique.")
            for match in ready:
                self.log(f"  ✓ {match.title}: PC {match.windows_path} | "
                         f"celular {match.android_path}")
            report = self.server.android_report if self.server else {}
            signature = str((len(apps),
                             sum(len(a.get("save_candidates", []))
                                 for a in apps),
                             tuple((m.steam_app_id, m.status)
                                   for m in self.matches),
                             report.get("all_files_access")))
            if signature != self._diag_signature:
                self._diag_signature = signature
                self.log_detail(format_android_report(report, apps))
                self.log_detail(format_matches(
                    self.matches, self.install.games, apps))
            else:
                self.log_detail("relatório do celular igual ao anterior; "
                                "diagnóstico completo já está acima.")
        self.refresh_dashboard()

    def do_sync_all(self):
        try:
            self._do_sync_all()
        except Exception:
            import traceback
            self.log_detail("ERRO ao sincronizar:\n" +
                            traceback.format_exc())
            self._sync_job = None
            self.big_sync_btn.setEnabled(True)
            QMessageBox.warning(
                self, "Algo deu errado",
                "A sincronização falhou antes de trocar qualquer "
                "arquivo. Aperte “Copiar informações para enviar” e "
                "cole na conversa que eu corrijo.")

    def _do_sync_all(self):
        import time as _t
        if self._sync_job is not None and \
                _t.time() - self._sync_job.get("started", 0) > 240:
            self._sync_job = None
            self.big_sync_btn.setEnabled(True)
        if self._sync_job is not None:
            self.log("Já há uma sincronização em andamento.")
            QMessageBox.information(
                self, "Já está sincronizando",
                "Uma sincronização já está em andamento. Espere ela "
                "terminar (o registro em “Mostrar detalhes técnicos” "
                "mostra o andamento).")
            return
        self.dashboard_label.setText("Sincronizando… procurando os jogos "
                                     "e o celular.")
        if not self.ensure_server():
            return
        if not self.install:
            self.do_scan()
        self.rebuild_matches()
        if not any(m.ready for m in self.matches) and \
                any(m.status == "sem_save_celular" for m in self.matches) and \
                self.adb.available and not self.adb.serial:
            self.log("Tentando reconectar ao celular sozinho…")
            if self.adb.auto_connect():
                self.log(f"Celular reconectado ({self.adb.serial}).")
                self.rebuild_matches()
        ready = [m for m in self.matches if m.ready]
        running = [m.title for m in ready if self._game_running(m)]
        if running:
            answer = QMessageBox.question(
                self, "Jogo aberto?",
                "Estes jogos parecem abertos no PC: "
                + ", ".join(running)
                + ".\n\nTrocar o save com o jogo aberto pode fazer ele "
                "sobrescrever o progresso ao fechar. Se o jogo NÃO "
                "está aberto, pode seguir mesmo assim.\n\n"
                "Sincronizar mesmo assim?")
            if answer != QMessageBox.Yes:
                return
        self.log_detail(
            f"SINCRONIZAR apertado: {len(ready)} pronto(s) de "
            f"{len(self.matches)} jogo(s); apps do celular: "
            f"{len(self.server.android_apps)}")
        if not ready:
            if not self.server.android_apps:
                QMessageBox.information(
                    self, "Celular ainda não apareceu",
                    "Abra o SaveBridge no celular, na mesma rede Wi-Fi "
                    "deste PC. Ele acha o PC sozinho, escaneia os jogos "
                    "e aí é só apertar SINCRONIZAR de novo.")
            elif any(m.status == "sem_save_celular"
                     for m in self.matches):
                self.dashboard_label.setText(
                    "Falta ligar o celular pelo QR (uma vez) ou cabo "
                    "para eu alcançar a pasta do jogo.")
                self.do_adb_connect()
                self.rebuild_matches()
                if any(m.ready for m in self.matches):
                    self._do_sync_all()
            else:
                QMessageBox.information(
                    self, "Nenhum jogo pronto ainda",
                    "Veja a lista na tela inicial: cada jogo mostra o "
                    "motivo (save não achado no PC ou no celular, ou "
                    "correspondência ambígua). Nada foi alterado.")
            return
        job_ids = {}
        for match in ready:
            mirror = self.data_dir / "android-mirror" / match.steam_app_id
            if mirror.is_dir():
                import shutil
                shutil.rmtree(mirror, ignore_errors=True)
            mirror.mkdir(parents=True, exist_ok=True)
            if match.android_path.startswith("adb://"):
                remote = match.android_path[len("adb://"):]
                # A conexão ADB pode ter caído entre a varredura e o
                # clique: reconecta antes de trazer, senão a listagem
                # volta vazia e parece save incompleto.
                if not self.adb.serial:
                    self.adb.use_first_device() or self.adb.auto_connect()
                sent = self._run_bg(self.adb.pull_folder, remote, mirror)
                if sent == 0 and match.android_files:
                    self.log_detail(
                        f"{match.title}: listagem vazia no pull "
                        f"(serial={self.adb.serial}); reconectando e "
                        "tentando de novo.")
                    self.adb.serial = ""
                    if self.adb.auto_connect() or \
                            self.adb.use_first_device():
                        sent = self._run_bg(self.adb.pull_folder, remote, mirror)
                self.log(f"{match.title}: {sent} arquivo(s) trazidos "
                         "do celular pelo ADB.")
                for err in self.adb.last_pull_errors:
                    self.log_detail(f"  falha ao trazer {err}")
                expected = match.android_files or sent
                complete = sent >= expected and not \
                    self.adb.last_pull_errors
                if not complete:
                    self.log(
                        f"{match.title}: só vieram {sent} de {expected} "
                        "arquivo(s) do celular — não vou sincronizar "
                        "com o save incompleto. Confira a conexão e "
                        "tente de novo; nada foi alterado.")
                fake_id = f"adb-{match.steam_app_id}"
                self.server.job_results[fake_id] = {"ok": complete}
                job_ids[match.steam_app_id] = fake_id
            else:
                job_ids[match.steam_app_id] = self.server.queue_job({
                    "type": "upload", "android_path": match.android_path,
                    "mirror": match.steam_app_id, "title": match.title})
        import time as _time
        self._sync_job = {"stage": "upload", "ready": ready,
                          "job_ids": job_ids, "started": _time.time()}
        self.big_sync_btn.setEnabled(False)
        self.log(f"Sincronizando {len(ready)} jogo(s): pedindo os saves "
                 "ao celular…")
        if self.server is not None:
            import time as _t
            self.server.last_summary = {
                "status": "rodando",
                "summary": f"Sincronizando {len(ready)} jogo(s)…",
                "at": int(_t.time())}

    def _run_bg(self, fn, *args):
        """Roda fn fora da thread da tela, mantendo a janela viva."""
        import threading
        box = {}
        def work():
            try:
                box["result"] = fn(*args)
            except Exception as exc:  # noqa: BLE001
                box["error"] = exc
        t = threading.Thread(target=work, daemon=True)
        t.start()
        from PySide6.QtWidgets import QApplication
        while t.is_alive():
            QApplication.processEvents()
            t.join(0.05)
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def _game_running(self, match) -> bool:
        """O jogo está aberto no PC? Só conta processo de verdade com
        o executável dentro da pasta do jogo. A marca "Running" da
        Steam no registo fica presa depois de fechar/crash, então ela
        sozinha não bloqueia — só corrobora com a lista de processos."""
        import os
        import subprocess
        if os.name != "nt" or not self.install:
            return False
        game = next((g for g in self.install.games
                     if str(g.app_id) == str(match.steam_app_id)), None)
        if not game or not game.install_dir:
            return False
        from pathlib import Path as _P
        install_dir = str(_P(game.install_dir)).casefold().rstrip("\\/")
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | "
                 "ForEach-Object { $_.ExecutablePath }"],
                capture_output=True, timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            paths = out.stdout.decode("utf-8", "replace").casefold()
            if any(line.strip().startswith(install_dir + "\\")
                   for line in paths.splitlines()):
                return True
            if paths.strip():
                return False  # lista boa e nada do jogo: fechado
        except Exception:
            pass
        # Reserva: marca da Steam + nome do .exe na lista de processos.
        registry_running = False
        try:
            import winreg
            with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    rf"Software\Valve\Steam\Apps\{int(match.steam_app_id)}"
            ) as key:
                registry_running = bool(
                    winreg.QueryValueEx(key, "Running")[0])
        except Exception:
            pass
        if not registry_running:
            return False
        exes = {p.name.casefold()
                for p in _P(game.install_dir).glob("*.exe")}
        try:
            out = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            listing = out.stdout.decode("utf-8", "replace").casefold()
        except Exception:
            return False
        return any(f'"{exe}"' in listing for exe in exes)

    def _last_sync_results(self) -> dict:
        import json as _json
        try:
            return _json.loads(
                self.db.get_setting("last_sync_results", "{}") or "{}")
        except ValueError:
            return {}

    def _fill_phone_games(self, apps):
        if not hasattr(self, "phone_games_list"):
            return
        self.phone_games_list.clear()
        by_package = {m.android_package: m for m in self.matches
                      if m.android_package}
        results = self._last_sync_results()
        shown = 0
        for app in apps or []:
            match = by_package.get(app.get("package", ""))
            if not app.get("is_game") and match is None:
                continue
            shown += 1
            name = app.get("name") or app.get("package", "?")
            if match is not None:
                state = {
                    "pronto": "✓ pronto para sincronizar",
                    "sem_save_celular": "⚠ save não achado no aparelho",
                    "sem_save_pc": "⚠ falta achar a pasta no PC",
                    "ambiguo": "? correspondência incerta",
                }.get(match.status, match.status)
                line = f"🎮 {name}  ·  na sua Steam: {match.title}" \
                    f"  —  {state}"
                result = results.get(match.title)
                if result:
                    line += f"  ·  última sincronização: {result}"
            else:
                line = f"🎮 {name}  ·  sem correspondente na Steam"
            self.phone_games_list.addItem(line)
        if shown == 0:
            self.phone_games_list.addItem(
                "A varredura do celular não achou jogos ainda. Toque "
                "em “Varrer jogos e saves neste aparelho” no app.")

    def _finish_sync_summary(self, job, ok_titles):
        failed = job.get("failed", [])
        lines = []
        if ok_titles:
            lines.append("✓ Sincronizados com sucesso:\n"
                         + "\n".join(f"  • {t}" for t in ok_titles))
        if failed:
            lines.append("✗ Não sincronizados (nada foi alterado "
                         "neles):\n"
                         + "\n".join(f"  • {t}" for t in failed))
        if not lines:
            lines.append("Nenhum jogo foi sincronizado.")
        summary = "\n\n".join(lines)
        import json as _json
        import time as _time
        results = self._last_sync_results()
        stamp = _time.strftime("%d/%m %H:%M")
        for title in ok_titles:
            results[title] = f"✓ deu certo ({stamp})"
        for title in failed:
            results[title] = f"✗ não sincronizou ({stamp})"
        self.db.set_setting("last_sync_results", _json.dumps(results))
        if self.server is not None:
            import time as _t
            self.server.last_summary = {
                "ok": bool(ok_titles) and not failed,
                "summary": summary, "at": int(_t.time())}
            self._fill_phone_games(self.server.android_apps)
        self.log("Resumo da sincronização:\n" + summary)
        self._sync_job = None
        self.big_sync_btn.setEnabled(True)
        self.fill_backups()
        self.refresh_dashboard()
        QMessageBox.information(
            self, "Resumo da sincronização",
            summary + "\n\nBackup dos dois lados guardado na aba "
            "Cópias de segurança.")

    def _advance_sync_job(self):
        if self._sync_job is None or self.server is None:
            return
        import time as _time
        job = self._sync_job
        if _time.time() - job["started"] > 240:
            self.log("O celular não respondeu a tempo. Confira se o "
                     "SaveBridge continua aberto nele e tente de novo.")
            self._sync_job = None
            self.big_sync_btn.setEnabled(True)
            return
        pending = [jid for jid in job["job_ids"].values()
                   if jid not in self.server.job_results]
        if pending:
            return
        if job["stage"] == "upload":
            failed_ids = {appid for appid, jid in job["job_ids"].items()
                          if not self.server.job_results.get(
                              jid, {}).get("ok", True)}
            failed_ids |= {
                m.steam_app_id for m in job["ready"]
                if not m.android_path.startswith("adb://")
                and not mirror_is_complete(
                    self.data_dir / "android-mirror" / m.steam_app_id,
                    m.android_files)}
            job["failed"] = [m.title for m in job["ready"]
                             if m.steam_app_id in failed_ids]
            if failed_ids:
                # Save que não veio NÃO sincroniza: espelho vazio
                # faria o PC "vencer" e sobrescrever o celular.
                job["ready"] = [m for m in job["ready"]
                                if m.steam_app_id not in failed_ids]
                self.log("Não sincronizei "
                         + ", ".join(job["failed"])
                         + ": o save não veio completo do celular. "
                         "Nada foi alterado nesses jogos.")
                if not job["ready"]:
                    self._finish_sync_summary(job, [])
                    return
            # Saves do celular já estão no espelho: sincroniza com o PC.
            job["done"] = []
            for match in job["ready"]:
                assoc_id = self.db.save_association(
                    match.steam_app_id, match.android_package, match.title,
                    confidence=match.confidence, confirmed=True)
                mirror = self.data_dir / "android-mirror" / match.steam_app_id
                mirror.mkdir(parents=True, exist_ok=True)
                manifest = self.db.get_manifest(assoc_id)
                # Recompilado de PC tem os mesmos arquivos nos dois
                # lados; baseado em ROM, o save costuma ser outro
                # formato (SRAM/estado). Sem nenhum arquivo ou
                # extensão em comum, avisa antes de substituir.
                def _names(folder):
                    folder = Path(folder)
                    return {f.name.lower() for f in folder.rglob("*")
                            if f.is_file()} if folder.is_dir() else set()
                phone_names = _names(mirror)
                pc_names = _names(match.windows_path)
                if phone_names and pc_names and \
                        not (phone_names & pc_names) and \
                        not ({n.rsplit(".", 1)[-1] for n in phone_names}
                             & {n.rsplit(".", 1)[-1] for n in pc_names}):
                    answer = QMessageBox.question(
                        self, "Formatos diferentes?",
                        f"{match.title}: os arquivos de save do celular "
                        f"({', '.join(sorted(phone_names)[:5])}) não têm "
                        f"nada em comum com os do PC "
                        f"({', '.join(sorted(pc_names)[:5])}).\n\n"
                        "Isso acontece quando o jogo do celular é "
                        "baseado em ROM, não na versão de PC — aí o "
                        "save de um lado pode não servir no outro.\n\n"
                        "Sincronizar mesmo assim? (backup dos dois "
                        "lados é guardado antes)")
                    if answer != QMessageBox.Yes:
                        self.log(f"{match.title}: formatos diferentes, "
                                 "pulado; nada foi alterado.")
                        job.setdefault("failed", []).append(match.title)
                        continue
                preview = execute_sync(
                    mirror, match.windows_path,
                    self.backup_dir,
                    last_manifest=manifest,
                    direction="bidirectional", dry_run=True)
                resolve = None
                force = None
                sides = {side for _rel, side in preview.plan.copies}
                if preview.plan.conflicts or len(sides) > 1:
                    box = QMessageBox(self)
                    box.setWindowTitle("Qual save vale?")
                    from .progress import compare_progress
                    phone_p, pc_p, verdict = compare_progress(
                        mirror, match.windows_path)
                    box.setText(
                        f"{match.title}: o save do celular e o do PC "
                        "estão diferentes.\n\n"
                        f"📱 Celular: {phone_p.describe()}\n"
                        f"💻 PC: {pc_p.describe()}\n\n"
                        f"{verdict}\n\n"
                        "Qual você quer manter nos dois? O outro fica "
                        "guardado na pasta de backups do programa "
                        "(mobile/ e pc/).")
                    btn_phone = box.addButton("O do celular",
                                              QMessageBox.AcceptRole)
                    btn_pc = box.addButton("O do PC", QMessageBox.AcceptRole)
                    box.addButton("Pular este jogo", QMessageBox.RejectRole)
                    box.exec()
                    if box.clickedButton() is btn_phone:
                        resolve = force = "android"
                    elif box.clickedButton() is btn_pc:
                        resolve = force = "windows"
                    else:
                        self.log(f"{match.title}: pulado por você; "
                                 "nada foi alterado.")
                        continue
                result = execute_sync(
                    mirror, match.windows_path,
                    self.backup_dir,
                    last_manifest=manifest,
                    direction="bidirectional", resolve_conflicts=resolve,
                    force_side=force, game_label=match.title)
                if result.new_manifest:
                    self.db.set_manifest(assoc_id, result.new_manifest)
                for backup in result.backups:
                    self.db.add_backup(assoc_id, "sync", backup)
                applied = "; ".join(result.applied) or "já estava igual"
                self.log(f"{match.title}: {applied}")
                for error in result.errors:
                    self.log(f"{match.title}: erro — {error}")
                self.db.log_sync(assoc_id, "bidirectional",
                                 "erro" if result.errors else "ok",
                                 f"{match.title}: {applied}")
                if not result.errors:
                    job["done"].append(match)
            if not job["done"]:
                self._finish_sync_summary(job, [])
                return
            # Devolve ao celular o resultado (o que veio do PC).
            job["job_ids"] = {}
            for m in job["done"]:
                if m.android_path.startswith("adb://"):
                    remote = m.android_path[len("adb://"):]
                    mirror = (self.data_dir / "android-mirror" /
                              m.steam_app_id)
                    local_count = sum(1 for f in mirror.rglob("*")
                                      if f.is_file())
                    sent = self._run_bg(self.adb.push_folder, mirror, remote)
                    self.log(f"{m.title}: {sent} de {local_count} "
                             "arquivo(s) devolvidos ao celular pelo ADB "
                             "(com cópia de segurança da pasta lá).")
                    if sent < local_count:
                        self.log(
                            f"{m.title}: ATENÇÃO — nem todos os arquivos "
                            "chegaram ao celular. A cópia de segurança "
                            "da pasta continua lá e no PC; tente "
                            "sincronizar de novo.")
                    fake_id = f"adb-dl-{m.steam_app_id}"
                    self.server.job_results[fake_id] = {
                        "ok": sent >= local_count}
                    job["job_ids"][m.steam_app_id] = fake_id
                else:
                    job["job_ids"][m.steam_app_id] = self.server.queue_job({
                        "type": "download", "android_path": m.android_path,
                        "mirror": m.steam_app_id, "title": m.title})
            job["stage"] = "download"
            job["started"] = _time.time()
            self.log("Enviando o resultado de volta ao celular…")
            return
        if job["stage"] == "download":
            from .sync import prune_backups
            prune_backups(self.backup_dir, keep=3)
            self._adb_candidate_cache.clear()
            ok_titles = [m.title for m in job.get("done", [])
                         if self.server.job_results.get(
                             job["job_ids"].get(m.steam_app_id, ""),
                             {}).get("ok", True)]
            failed_titles = list(job.get("failed", [])) + [
                m.title for m in job.get("done", [])
                if m.title not in ok_titles]
            self._finish_sync_summary(
                {"failed": failed_titles}, ok_titles)

    def refresh_dashboard(self):
        games = self.db.list_games()
        pairings = self.db.list_pairings()
        history = self.db.sync_history(limit=1)
        ready = [m for m in self.matches if m.ready]
        running = [m.title for m in ready if self._game_running(m)]
        if running:
            answer = QMessageBox.question(
                self, "Jogo aberto?",
                "Estes jogos parecem abertos no PC: "
                + ", ".join(running)
                + ".\n\nTrocar o save com o jogo aberto pode fazer ele "
                "sobrescrever o progresso ao fechar. Se o jogo NÃO "
                "está aberto, pode seguir mesmo assim.\n\n"
                "Sincronizar mesmo assim?")
            if answer != QMessageBox.Yes:
                return
        apps = self.server.android_apps if self.server else []
        if games:
            self.steam_status.setText(f"✓ {len(games)} jogos encontrados")
        else:
            self.steam_status.setText("Procurando seus jogos…")
        if apps:
            name = pairings[0]["name"] if pairings else "celular"
            self.phone_status.setText(f"✓ {name} ligado")
        elif pairings:
            self.phone_status.setText(
                "Abra o SaveBridge no celular para ligar")
        else:
            self.phone_status.setText(
                "Abra o SaveBridge no celular (mesma rede Wi-Fi)")
        if ready:
            self.ready_status.setText(
                f"✓ {len(ready)} jogo(s) — pode apertar o botão")
        elif apps:
            self.ready_status.setText(
                "Nenhum jogo pronto ainda (veja a lista abaixo)")
        else:
            self.ready_status.setText("Esperando o celular…")
        last = history[0]["detail"] if history else "nenhuma ainda"
        self.dashboard_label.setText(
            f"Última sincronização: {last}. "
            "Nada é trocado sem cópia de segurança, e se os dois lados "
            "estiverem diferentes o programa pergunta qual vale.")

    def log(self, text: str):
        self.dashboard_log.append(text)
        self.detail_log.write(text)

    def log_detail(self, text: str):
        self.detail_log.write(text)

    def do_copy_log(self):
        QApplication.clipboard().setText(self.detail_log.read())
        self.log("Log detalhado copiado. É só colar na conversa.")

    def do_open_log(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.detail_log.path)))

    def do_scan(self, silent: bool = False):
        self.install = scan_steam(self.db.get_setting("steam_path") or None)
        if not self.install.root:
            if silent:
                self.log("Steam não encontrada automaticamente; informe a "
                         "pasta em Configurações.")
            else:
                QMessageBox.warning(self, "Steam não encontrada",
                                    "\n".join(self.install.errors))
            return
        self.db.upsert_games(self.install.games)
        self.log(f"Steam em {self.install.root}: {len(self.install.games)} jogo(s) "
                 f"em {len(self.install.libraries)} biblioteca(s).")
        if not self._games_logged:
            self._games_logged = True
            self.log_detail("=== Jogos Steam instalados ===")
            for game in self.install.games:
                self.log_detail(f"  {game.app_id}  {game.name}  "
                                f"[{game.install_dir}]")
        self.fill_library()
        self.refresh_dashboard()

    def do_pairing(self):
        if not self.ensure_server():
            QMessageBox.critical(self, "Erro de rede",
                                 "Não consegui ligar o servidor local.")
            return
        code = self.server.pairing.new_code()
        self.log(f"Pareamento aberto por 5 minutos. No companion Android, informe "
                 f"o endereço {_local_ip()}:{self.server.port} e o código {code}.")
        QMessageBox.information(
            self, "Parear Android",
            f"Endereço: {_local_ip()}:{self.server.port}\nCódigo: {code}\n\n"
            "O código vale por 5 minutos e só pode ser usado uma vez.")

    # -- Biblioteca ---------------------------------------------------------
    def _library_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        row = QHBoxLayout()
        scan_btn = QPushButton("Atualizar lista")
        scan_btn.clicked.connect(self.do_scan)
        json_btn = QPushButton("Guardar lista (JSON)")
        json_btn.clicked.connect(lambda: self.export_library("json"))
        csv_btn = QPushButton("Guardar lista (CSV)")
        csv_btn.clicked.connect(lambda: self.export_library("csv"))
        discover_btn = QPushButton("Achar a pasta de save deste jogo")
        discover_btn.clicked.connect(self.do_discover)
        for btn in (scan_btn, json_btn, csv_btn, discover_btn):
            row.addWidget(btn)
        layout.addLayout(row)
        self.library_table = QTableWidget(0, 4)
        self.library_table.setHorizontalHeaderLabels(
            ["App ID", "Jogo", "Pasta de instalação", "Biblioteca"])
        self.library_table.horizontalHeader().setStretchLastSection(True)
        self.library_table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.library_table)
        self.fill_library()
        return widget

    def fill_library(self):
        games = self.install.games if self.install else []
        if not games:
            rows = self.db.list_games()
            self.library_table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                for j, key in enumerate(("app_id", "name", "install_dir", "library_path")):
                    self.library_table.setItem(i, j, QTableWidgetItem(str(row[key] or "")))
            return
        self.library_table.setRowCount(len(games))
        for i, game in enumerate(games):
            for j, value in enumerate((game.app_id, game.name,
                                       game.install_dir, game.library_path)):
                self.library_table.setItem(i, j, QTableWidgetItem(value))

    def _selected_game(self):
        row = self.library_table.currentRow()
        if row < 0 or not self.install:
            return None
        app_id = self.library_table.item(row, 0).text()
        return next((g for g in self.install.games if g.app_id == app_id), None)

    def export_library(self, fmt: str):
        if not self.install:
            self.do_scan()
        if not self.install:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar biblioteca", f"steam-games.{fmt}", f"*.{fmt}")
        if path:
            content = games_to_json(self.install.games) if fmt == "json" \
                else games_to_csv(self.install.games)
            Path(path).write_text(content, encoding="utf-8")
            self.log(f"Biblioteca exportada para {path}")

    def do_discover(self):
        game = self._selected_game()
        if game is None:
            QMessageBox.information(self, "Selecione um jogo",
                                    "Atualize a lista e selecione um jogo primeiro.")
            return
        candidates = discover_windows_saves(game, self.install.root)
        if not candidates:
            QMessageBox.information(
                self, "Nenhuma pasta encontrada",
                "Não achei pasta de save provável. Você pode indicar a pasta "
                "manualmente na aba Sincronização.")
            return
        text = "\n\n".join(f"[{c.confidence:.0%}] {c.path}\n{c.reason}"
                           for c in candidates)
        QMessageBox.information(self, f"Saves prováveis — {game.name}", text)
        self.windows_dir_edit.setText(candidates[0].path)

    # -- Associações --------------------------------------------------------
    def _associations_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        form = QFormLayout()
        self.assoc_title = QLineEdit()
        self.assoc_app_id = QLineEdit()
        self.assoc_package = QLineEdit()
        self.assoc_confidence = QLabel("—")
        form.addRow("Título do jogo", self.assoc_title)
        form.addRow("Steam App ID", self.assoc_app_id)
        form.addRow("Package Android (ex.: com.exemplo.jogo)", self.assoc_package)
        form.addRow("Confiança da correspondência", self.assoc_confidence)
        layout.addLayout(form)
        row = QHBoxLayout()
        suggest_btn = QPushButton("Achar na minha Steam")
        suggest_btn.clicked.connect(self.do_suggest)
        save_btn = QPushButton("Salvar ligação")
        save_btn.clicked.connect(self.do_save_association)
        import_btn = QPushButton("Importar perfis da v0.3…")
        import_btn.clicked.connect(self.do_import_v03)
        row.addWidget(suggest_btn)
        row.addWidget(save_btn)
        row.addWidget(import_btn)
        layout.addLayout(row)
        self.assoc_list = QListWidget()
        layout.addWidget(self.assoc_list)
        self.fill_associations()
        return widget

    def fill_associations(self):
        self.assoc_list.clear()
        for assoc in self.db.list_associations():
            mark = "confirmada" if assoc["confirmed"] else "não confirmada"
            self.assoc_list.addItem(
                f"{assoc['title'] or assoc['steam_app_id']} — Steam {assoc['steam_app_id']}"
                f" ↔ {assoc['android_package']} ({mark}, "
                f"confiança {assoc['confidence'] or 0:.0%})")

    def do_suggest(self):
        if not self.install:
            self.do_scan()
        if not self.install:
            return
        matches = suggest_matches(self.assoc_title.text(), self.install.games)
        if not matches:
            QMessageBox.information(self, "Sem sugestão",
                                    "Nenhum jogo da biblioteca parece corresponder. "
                                    "Informe o App ID manualmente.")
            return
        confidence, game = matches[0]
        self.assoc_app_id.setText(game.app_id)
        self.assoc_confidence.setText(
            f"{confidence:.0%} para “{game.name}” — confira antes de salvar")
        if len(matches) > 1:
            others = ", ".join(g.name for _, g in matches[1:])
            self.log(f"Outras possibilidades: {others}")

    def do_save_association(self):
        profile = GameProfile(title=self.assoc_title.text().strip(),
                              steam_app_id=self.assoc_app_id.text().strip(),
                              android_packages=[self.assoc_package.text().strip()])
        errors = profile.validate()
        if errors:
            QMessageBox.warning(self, "Associação inválida", "\n".join(errors))
            return
        self.db.save_association(profile.steam_app_id, profile.android_packages[0],
                                 profile.title, confirmed=True, profile=profile)
        self.fill_associations()
        self.refresh_dashboard()
        self.log(f"Associação salva: {profile.title} ↔ {profile.android_packages[0]}")

    def do_import_v03(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Perfis da v0.3", "savebridge-profiles.json",
            "JSON (*.json)")
        if not path:
            return
        try:
            imported = load_v03_profiles(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Não consegui ler os perfis", str(exc))
            return
        count = 0
        for item in imported:
            if not item["android_package"]:
                continue  # sem package não há associação; caminho fica no arquivo
            profile = GameProfile(
                title=item["title"], steam_app_id=item["steam_app_id"],
                android_packages=[item["android_package"]],
                windows_save_paths=item["windows_paths"],
                notes=item["notes"])
            self.db.save_association(
                item["steam_app_id"], item["android_package"], item["title"],
                confidence=1.0, confirmed=True, profile=profile)
            count += 1
        self.fill_associations()
        self.rebuild_matches()
        self.log(f"Perfis da v0.3 importados: {count} associação(ões) com "
                 "a pasta do PC confirmada por você. A confirmação vale "
                 "para o caminho; o formato continua por validar no "
                 "primeiro teste.")

    # -- Sincronização --------------------------------------------------------
    def _sync_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        form = QFormLayout()
        self.android_dir_edit = QLineEdit(str(self.data_dir / "android-mirror"))
        self.windows_dir_edit = QLineEdit()
        self.direction_combo = QComboBox()
        self.direction_combo.addItem("Bidirecional", "bidirectional")
        self.direction_combo.addItem("Android → Windows", "android_to_windows")
        self.direction_combo.addItem("Windows → Android", "windows_to_android")
        form.addRow("Pasta do save Android (espelho local)", self.android_dir_edit)
        form.addRow("Pasta do save Windows/Steam", self.windows_dir_edit)
        form.addRow("Direção", self.direction_combo)
        layout.addLayout(form)
        row = QHBoxLayout()
        for label, edit in (("Escolher pasta Android…", self.android_dir_edit),
                            ("Escolher pasta Windows…", self.windows_dir_edit)):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, e=edit: self._pick_dir(e))
            row.addWidget(btn)
        layout.addLayout(row)
        row2 = QHBoxLayout()
        dry_btn = QPushButton("Simular sem trocar nada")
        dry_btn.clicked.connect(lambda: self.do_sync(dry_run=True))
        run_btn = QPushButton("Sincronizar com cópia de segurança")
        run_btn.clicked.connect(lambda: self.do_sync(dry_run=False))
        row2.addWidget(dry_btn)
        row2.addWidget(run_btn)
        layout.addLayout(row2)
        self.sync_log = QTextEdit(readOnly=True)
        layout.addWidget(self.sync_log)
        return widget

    def _pick_dir(self, edit: QLineEdit):
        path = QFileDialog.getExistingDirectory(self, "Escolher pasta", edit.text())
        if path:
            edit.setText(path)

    def do_sync(self, dry_run: bool):
        android_dir = self.android_dir_edit.text().strip()
        windows_dir = self.windows_dir_edit.text().strip()
        if not android_dir or not windows_dir:
            QMessageBox.warning(self, "Pastas faltando",
                                "Informe as pastas dos dois lados.")
            return
        if self.install:
            for game in self.install.games:
                if windows_dir.lower().startswith(game.install_dir.lower()) \
                        and is_game_running(game):
                    QMessageBox.warning(
                        self, "Jogo em execução",
                        f"“{game.name}” parece estar aberto. Feche o jogo antes "
                        "de sincronizar para não corromper o save.")
                    return
        direction = self.direction_combo.currentData()
        result = execute_sync(android_dir, windows_dir,
                              self.backup_dir,
                              direction=direction, dry_run=dry_run)
        for line in result.plan.describe():
            self.sync_log.append(line)
        if dry_run:
            self.sync_log.append("(simulação — nada foi alterado)")
            return
        if result.plan.conflicts and direction == "bidirectional":
            answer = QMessageBox.question(
                self, "Conflito de save",
                "Os dois lados mudaram desde a última sincronização.\n"
                "Sim = o save do Android vence. Não = o do Windows vence.\n"
                "Cancelar = não mexer nos arquivos em conflito.")
            # QMessageBox.question não tem Cancelar aqui; usamos os botões padrão.
            resolve = "android" if answer == QMessageBox.Yes else "windows"
            result = execute_sync(android_dir, windows_dir,
                                  self.backup_dir,
                                  direction=direction, resolve_conflicts=resolve)
        for backup in result.backups:
            self.db.add_backup(None, "sync", backup)
            self.sync_log.append(f"backup criado: {backup}")
        for applied in result.applied:
            self.sync_log.append(f"aplicado: {applied}")
        for error in result.errors:
            self.sync_log.append(f"erro: {error}")
        self.db.log_sync(None, direction,
                         "erro" if result.errors else "ok",
                         f"{len(result.applied)} arquivo(s) sincronizado(s)")
        self.fill_backups()
        self.refresh_dashboard()

    # -- Backups --------------------------------------------------------------
    def _backups_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(QLabel(
            f"As cópias ficam na pasta do programa: {self.backup_dir} "
            "(mobile = save que estava no celular/Odin; "
            "pc = save que estava no PC)."))
        self.backup_list = QListWidget()
        layout.addWidget(self.backup_list)
        row = QHBoxLayout()
        refresh_btn = QPushButton("Atualizar")
        refresh_btn.clicked.connect(self.fill_backups)
        restore_btn = QPushButton("Voltar para esta cópia…")
        restore_btn.clicked.connect(self.do_restore)
        open_btn = QPushButton("Abrir pasta de backups")
        open_btn.clicked.connect(self.do_open_backups)
        row.addWidget(refresh_btn)
        row.addWidget(restore_btn)
        row.addWidget(open_btn)
        layout.addLayout(row)
        self.fill_backups()
        return widget

    def fill_backups(self):
        if not hasattr(self, "backup_list"):
            return
        self.backup_list.clear()
        backup_dir = self.backup_dir
        copies = []
        if backup_dir.is_dir():
            for side in ("mobile", "pc"):
                side_dir = backup_dir / side
                if not side_dir.is_dir():
                    continue
                for game_dir in side_dir.iterdir():
                    if not game_dir.is_dir():
                        continue
                    copies += [d for d in game_dir.iterdir() if d.is_dir()]
            # Cópias antigas (antes da divisão mobile/pc) continuam visíveis.
            copies += [d for d in backup_dir.iterdir()
                       if d.is_dir() and d.name not in ("mobile", "pc")]
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QListWidgetItem
        for path in sorted(copies, key=lambda d: d.name, reverse=True):
            parts = path.parts
            if len(parts) >= 3 and parts[-3] in ("mobile", "pc"):
                icon = "📱" if parts[-3] == "mobile" else "💻"
                label = f"{icon} {parts[-2]} — {path.name}"
            else:
                label = f"🗂 {path.name}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.backup_list.addItem(item)

    def do_open_backups(self):
        import os
        import subprocess
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(self.backup_dir)  # noqa: S606 - pasta do usuário
        else:
            subprocess.Popen(["xdg-open", str(self.backup_dir)])

    def do_restore(self):
        item = self.backup_list.currentItem()
        if item is None:
            QMessageBox.information(self, "Selecione um backup", "Nenhum backup selecionado.")
            return
        target = QFileDialog.getExistingDirectory(
            self, "Restaurar para qual pasta?", self.windows_dir_edit.text())
        if not target:
            return
        from PySide6.QtCore import Qt
        source = item.data(Qt.UserRole) or item.text()
        if QMessageBox.question(
                self, "Confirmar restauração",
                f"Restaurar {item.text()} para {target}?\n"
                "Os arquivos atuais serão sobrescritos pelos do backup.") \
                != QMessageBox.Yes:
            return
        restore_backup(source, target)
        QMessageBox.information(self, "Restaurado", "Backup restaurado.")

    # -- Configurações ----------------------------------------------------------
    def _settings_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        form = QFormLayout()
        self.steam_path_edit = QLineEdit(self.db.get_setting("steam_path", "") or "")
        self.steam_path_edit.setPlaceholderText("vazio = detectar automaticamente")
        form.addRow("Pasta da Steam", self.steam_path_edit)
        layout.addLayout(form)
        save_btn = QPushButton("Salvar configurações")
        save_btn.clicked.connect(self.do_save_settings)
        layout.addWidget(save_btn)
        revoke_btn = QPushButton("Desligar celulares pareados")
        revoke_btn.clicked.connect(self.do_revoke)
        layout.addWidget(revoke_btn)
        layout.addWidget(QLabel(
            f"Dados locais: {self.data_dir}\n"
            "Os saves nunca saem dos seus aparelhos. O servidor LAN só aceita "
            "conexões de aparelhos pareados com código."))
        layout.addStretch()
        return widget

    def do_save_settings(self):
        self.db.set_setting("steam_path", self.steam_path_edit.text().strip())
        self.log("Configurações salvas.")

    def do_revoke(self):
        for pairing in self.db.list_pairings():
            self.db.delete_pairing(pairing["device_id"])
        self.refresh_dashboard()
        QMessageBox.information(self, "Pareamentos revogados",
                                "Todos os aparelhos Android foram despareados.")

    def closeEvent(self, event):
        if self.server:
            self.server.stop_discovery()
            self.server.stop()
        super().closeEvent(event)


def run_gui() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("SaveBridge")
    app.setStyle("Fusion")
    from PySide6.QtGui import QColor, QPalette
    palette = QPalette()
    for role, color in (
            (QPalette.Window, "#0f172a"), (QPalette.Base, "#131e36"),
            (QPalette.WindowText, "#e8eefc"), (QPalette.Text, "#e8eefc"),
            (QPalette.Button, "#1b2a4a"), (QPalette.ButtonText, "#e8eefc"),
            (QPalette.Highlight, "#24355c"),
            (QPalette.HighlightedText, "#ffffff")):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    window = MainWindow()
    window.show()
    return app.exec()
