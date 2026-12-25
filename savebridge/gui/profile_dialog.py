"""Perfil de jogo: associação, caminhos, compatibilidade."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout)

from .. import matching, profiles
from ..adapters import list_adapters
from ..discovery import discover
from ..steam.library import steam_accounts
from .tasks import background


class ProfileDialog(QDialog):
    def __init__(self, app, profile: dict, parent=None):
        super().__init__(parent)
        self.app, self.profile = app, profile
        self.setWindowTitle("Perfil de jogo")
        self.resize(640, 0)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self.game = QComboBox()
        for game in (app.scan.games if app.scan else []):
            self.game.addItem(f"{game.name} ({game.appid})", game)
        current = profile["game"]["steam_app_id"]
        index = next((i for i in range(self.game.count()) if self.game.itemData(i).appid == current), -1)
        if index < 0 and current != "0":
            self.game.addItem(f"{profile['game']['title']} ({current})", None)
            index = self.game.count() - 1
        self.game.setCurrentIndex(index)
        form.addRow("Jogo Steam", self.game)

        self.folder = QComboBox()
        self.folder.addItem("— por configurar —", ("", "", ""))
        for device in app.db.devices():
            state = app.hub.devices.get(device["id"])
            for item in (state.folders if state else []):
                self.folder.addItem(f"{item['label']} — {item['package']} [{device['name']}]",
                                    (device["id"], item["id"], item["package"]))
        android = profile["android"]
        if android["folder_id"]:
            found = next((i for i in range(self.folder.count())
                          if self.folder.itemData(i)[1] == android["folder_id"]), -1)
            if found < 0:
                package = (profile["game"]["android_packages"] or [""])[0]
                self.folder.addItem("Pasta guardada (telemóvel desligado)",
                                    (android["device_id"], android["folder_id"], package))
                found = self.folder.count() - 1
            self.folder.setCurrentIndex(found)
        self.folder.currentIndexChanged.connect(self.suggest)
        form.addRow("Pasta Android", self.folder)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        form.addRow("", self.hint)

        self.path = QLineEdit((profile["windows"]["save_paths"] or [""])[0])
        browse, find = QPushButton("Escolher…"), QPushButton("Procurar candidatos")
        browse.clicked.connect(self.browse)
        find.clicked.connect(self.find)
        form.addRow("Pasta de saves no Windows", self.path)
        form.addRow("", browse)
        form.addRow("", find)
        self.candidates = QComboBox()
        self.candidates.activated.connect(lambda i: self.path.setText(self.candidates.itemData(i)))
        form.addRow("Candidatos (por confirmar)", self.candidates)

        self.include = QLineEdit(", ".join(profile["files"]["include"]))
        form.addRow("Ficheiros a incluir", self.include)
        self.android_version = QLineEdit(android["game_version"])
        self.windows_version = QLineEdit(profile["windows"]["game_version"])
        form.addRow("Versão do jogo Android", self.android_version)
        form.addRow("Versão do jogo PC", self.windows_version)
        self.mode = QComboBox()
        for mode, label in (("direct", "Cópia direta"), ("adapter", "Adaptador"), ("incompatible", "Incompatível")):
            self.mode.addItem(label, mode)
        self.mode.setCurrentIndex(self.mode.findData(profile["compatibility"]["mode"]))
        form.addRow("Compatibilidade", self.mode)
        self.adapter = QComboBox()
        for adapter in list_adapters():
            self.adapter.addItem(f"{adapter.id} {adapter.version}", adapter.id)
        self.adapter.setCurrentIndex(max(0, self.adapter.findData(profile["compatibility"]["adapter"] or "direct")))
        form.addRow("Adaptador", self.adapter)
        self.validated = QCheckBox("Testei nos dois jogos: o save copiado abre e o progresso está correto")
        self.validated.setChecked(profile["compatibility"]["validated"])
        form.addRow("Validação", self.validated)
        self.auto = QCheckBox("Sincronizar automaticamente quando não houver conflitos")
        self.auto.setChecked(profile["sync"]["auto"])
        form.addRow("", self.auto)

        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def suggest(self):
        package = self.folder.currentData()[2]
        if not package or not self.app.scan:
            return self.hint.setText("")
        label = self.folder.currentText().split(" — ")[0]
        found = matching.suggest(label, package, self.app.scan.games)
        text = "; ".join(f"{g.name} {int(s * 100)}%" for g, s in found) or "nenhuma"
        warning = " (ambíguo, confirme)" if matching.is_ambiguous(found) else " (confirme)"
        self.hint.setText(f"Sugestões: {text}{warning}")

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Pasta de saves", self.path.text())
        if folder:
            self.path.setText(folder)

    def find(self):
        game = self.game.currentData()
        if not game:
            return
        self.candidates.clear()
        self.candidates.addItem("A procurar…", self.path.text())
        accounts = steam_accounts(self.app.scan.roots)

        def done(found):
            self.candidates.clear()
            for item in found[game.appid]:
                self.candidates.addItem(f"[{item.confidence}] {item.folder} ({len(item.files)} fich.)", item.folder)
            if not found[game.appid]:
                self.candidates.addItem("Nada encontrado — escolha a pasta manualmente", self.path.text())

        background(lambda: discover([game], accounts), done,
                   lambda text: QMessageBox.warning(self, "SaveBridge", text))

    def save(self):
        game = self.game.currentData()
        if not game and self.profile["game"]["steam_app_id"] == "0":
            return QMessageBox.warning(self, "SaveBridge", "Escolha o jogo Steam.")
        device_id, folder_id, package = self.folder.currentData()
        mode = self.mode.currentData()
        adapter = self.adapter.currentData()
        if mode == "adapter" and adapter == "direct":
            return QMessageBox.warning(self, "SaveBridge", "Ainda não existe nenhum conversor para este jogo.")
        data = self.profile
        before = profiles.binding(data)
        if game:
            data["game"].update(title=game.name, steam_app_id=game.appid)
            data["windows"]["game_dir"] = game.game_dir
        data["game"]["android_packages"] = [package] if package else []
        data["android"].update(device_id=device_id, folder_id=folder_id,
                               save_paths=[folder_id] if folder_id else [],
                               game_version=self.android_version.text().strip())
        path = self.path.text().strip()
        data["windows"].update(save_paths=[path] if path else [], game_version=self.windows_version.text().strip())
        data["files"]["include"] = [p.strip() for p in self.include.text().split(",") if p.strip()] or ["*"]
        data["compatibility"].update(mode=mode, adapter=None if mode != "adapter" else adapter,
                                     validated=self.validated.isChecked())
        data["sync"]["auto"] = self.auto.isChecked()
        try:
            profiles.check_profile(data)
            profiles.windows_folder(data)
        except ValueError as exc:
            return QMessageBox.warning(self, "SaveBridge", str(exc))
        if data.get("id") and before != profiles.binding(data):
            # mudou o que é sincronizado: a validação anterior deixa de valer
            data["sync"]["auto"] = False
            if data["compatibility"]["validated"]:
                data["compatibility"]["validated"] = False
                QMessageBox.information(self, "SaveBridge", "O destino mudou. Valide o perfil novamente "
                                        "depois de testar o save nos jogos.")
        self.app.db.save_profile(data)
        self.accept()
