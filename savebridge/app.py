"""Fachada usada pela interface e pela linha de comandos."""
from __future__ import annotations

from pathlib import Path

from . import profiles
from .db import Database
from .net.hub import AndroidSide, Hub
from .paths import data_dir
from .steam.library import scan_steam
from .sync import auto, engine
from .sync.sides import LocalSide


class App:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or data_dir()
        self.db = Database(self.folder / "savebridge.db")
        self.hub = Hub(self.db)
        self.scan = None

    @property
    def backups(self) -> Path:
        return Path(self.db.get("backup_dir") or self.folder / "backups")

    def scan_steam(self):
        extra = self.db.get("steam_dir")
        self.scan = scan_steam([Path(extra)] if extra else None)
        return self.scan

    def sides(self, profile: dict):
        folder = profiles.windows_folder(profile)
        if not folder or not profile["android"]["folder_id"]:
            raise engine.SyncError("Caminho por configurar.")
        android = AndroidSide(self.hub, profile["android"]["device_id"], profile["android"]["folder_id"])
        return android, LocalSide(folder)

    def android_closed(self, profile: dict) -> bool:
        device_id = profile["android"]["device_id"]
        return self.hub.online(device_id) and self.hub.device(device_id).games_closed

    def plan(self, profile, direction=engine.BOTH, resolutions=None):
        return engine.make_plan(self.db, profile, *self.sides(profile), direction, resolutions)

    def execute(self, plan, **options):
        return engine.execute(self.db, plan, *self.sides(plan.profile), self.backups,
                              android_closed=self.android_closed(plan.profile), **options)

    def restore(self, profile, backup_dir: Path, side_name: str):
        android, windows = self.sides(profile)
        return engine.restore(self.db, profile, backup_dir, side_name,
                              android if side_name == "android" else windows, self.backups,
                              android_closed=self.android_closed(profile))

    def auto_sync_all(self) -> list[str]:
        messages = []
        for profile in self.db.profiles():
            device_id = profile["android"]["device_id"]
            if not profile["sync"]["auto"] or not self.hub.online(device_id):
                continue
            try:
                outcome = auto.auto_sync(self.db, profile, *self.sides(profile), self.backups,
                                         android_closed=self.android_closed(profile))
            except Exception as exc:  # um perfil com erro não impede os outros
                outcome = f"erro: {exc}"
            messages.append(f"{profile['game']['title']}: {outcome}")
        return messages
