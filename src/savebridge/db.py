"""Estado local em SQLite: catálogo, associações, histórico, backups, pareamentos."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS steam_games (
    app_id TEXT PRIMARY KEY, name TEXT, install_dir TEXT, library_path TEXT,
    size_on_disk INTEGER, last_updated INTEGER, seen_at INTEGER);
CREATE TABLE IF NOT EXISTS associations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    steam_app_id TEXT NOT NULL, android_package TEXT NOT NULL,
    title TEXT, confidence REAL, confirmed INTEGER DEFAULT 0,
    profile_json TEXT, created_at INTEGER,
    UNIQUE(steam_app_id, android_package));
CREATE TABLE IF NOT EXISTS sync_manifests (
    association_id INTEGER PRIMARY KEY, manifest_json TEXT, updated_at INTEGER);
CREATE TABLE IF NOT EXISTS sync_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, association_id INTEGER,
    direction TEXT, result TEXT, detail TEXT, created_at INTEGER);
CREATE TABLE IF NOT EXISTS backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT, association_id INTEGER,
    side TEXT, path TEXT, created_at INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS pairings (
    device_id TEXT PRIMARY KEY, name TEXT, token_hash TEXT, created_at INTEGER);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""


def default_data_dir() -> Path:
    import os
    import sys

    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    path = base / "SaveBridge"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backup_base_dir() -> Path:
    """Pasta de backups DENTRO da pasta do programa, como pedido:
    <pasta do SaveBridge>/backups/{mobile,pc}/<jogo>/<data>.

    No pacote pronto o interpretador roda de runtime/pythonw.exe e o
    código fica em app/src, então a pasta do programa é a que contém
    runtime/ e app/. Fora do pacote (desenvolvimento), usa a raiz do
    repositório. Se essa pasta não for gravável (ex.: Program Files),
    cai para a pasta de dados do usuário em vez de falhar a sincronização.
    """
    import sys

    exe_dir = Path(sys.executable).resolve().parent
    if exe_dir.name == "runtime":
        program_dir = exe_dir.parent
    else:
        # src/savebridge/db.py -> raiz do projeto/pacote (app/)
        program_dir = Path(__file__).resolve().parents[2]
        if program_dir.name == "app":
            program_dir = program_dir.parent
    candidate = program_dir / "backups"
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / ".savebridge-gravavel"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return candidate
    except OSError:
        fallback = default_data_dir() / "backups"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


class Database:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else default_data_dir() / "savebridge.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # O servidor LAN atende em outra thread; o SQLite serializa o acesso.
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # -- catálogo ---------------------------------------------------------
    def upsert_games(self, games) -> None:
        now = int(time.time())
        self.conn.executemany(
            "INSERT INTO steam_games VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(app_id) DO UPDATE SET name=excluded.name,"
            " install_dir=excluded.install_dir, library_path=excluded.library_path,"
            " size_on_disk=excluded.size_on_disk, last_updated=excluded.last_updated,"
            " seen_at=excluded.seen_at",
            [(g.app_id, g.name, g.install_dir, g.library_path,
              g.size_on_disk, g.last_updated, now) for g in games])
        self.conn.commit()

    def list_games(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM steam_games ORDER BY name COLLATE NOCASE")]

    # -- associações ------------------------------------------------------
    def save_association(self, steam_app_id, android_package, title="",
                         confidence=0.0, confirmed=False, profile=None) -> int:
        cur = self.conn.execute(
            "INSERT INTO associations (steam_app_id, android_package, title,"
            " confidence, confirmed, profile_json, created_at) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(steam_app_id, android_package) DO UPDATE SET"
            " title=excluded.title, confidence=excluded.confidence,"
            " confirmed=excluded.confirmed, profile_json=excluded.profile_json",
            (steam_app_id, android_package, title, confidence, int(confirmed),
             json.dumps(profile.to_json_dict(), ensure_ascii=False) if profile else None,
             int(time.time())))
        self.conn.commit()
        row = self.conn.execute(
            "SELECT id FROM associations WHERE steam_app_id=? AND android_package=?",
            (steam_app_id, android_package)).fetchone()
        return int(row["id"])

    def list_associations(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM associations ORDER BY title COLLATE NOCASE")]

    # -- manifesto / histórico / backups ---------------------------------
    def get_manifest(self, association_id: int) -> dict:
        row = self.conn.execute(
            "SELECT manifest_json FROM sync_manifests WHERE association_id=?",
            (association_id,)).fetchone()
        return json.loads(row["manifest_json"]) if row else {}

    def set_manifest(self, association_id: int, manifest: dict) -> None:
        self.conn.execute(
            "INSERT INTO sync_manifests VALUES (?,?,?)"
            " ON CONFLICT(association_id) DO UPDATE SET manifest_json=excluded.manifest_json,"
            " updated_at=excluded.updated_at",
            (association_id, json.dumps(manifest), int(time.time())))
        self.conn.commit()

    def log_sync(self, association_id, direction, result, detail="") -> None:
        self.conn.execute(
            "INSERT INTO sync_history (association_id, direction, result, detail, created_at)"
            " VALUES (?,?,?,?,?)",
            (association_id, direction, result, detail, int(time.time())))
        self.conn.commit()

    def sync_history(self, limit: int = 50) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM sync_history ORDER BY id DESC LIMIT ?", (limit,))]

    def add_backup(self, association_id, side, path, note="") -> int:
        cur = self.conn.execute(
            "INSERT INTO backups (association_id, side, path, created_at, note)"
            " VALUES (?,?,?,?,?)",
            (association_id, side, str(path), int(time.time()), note))
        self.conn.commit()
        return int(cur.lastrowid)

    def list_backups(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM backups ORDER BY id DESC")]

    # -- pareamentos / configurações --------------------------------------
    def save_pairing(self, device_id, name, token_hash) -> None:
        self.conn.execute(
            "INSERT INTO pairings VALUES (?,?,?,?)"
            " ON CONFLICT(device_id) DO UPDATE SET name=excluded.name,"
            " token_hash=excluded.token_hash",
            (device_id, name, token_hash, int(time.time())))
        self.conn.commit()

    def pairing_token_hash(self, device_id) -> str | None:
        row = self.conn.execute("SELECT token_hash FROM pairings WHERE device_id=?",
                                (device_id,)).fetchone()
        return row["token_hash"] if row else None

    def list_pairings(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT device_id, name, created_at FROM pairings")]

    def delete_pairing(self, device_id) -> None:
        self.conn.execute("DELETE FROM pairings WHERE device_id=?", (device_id,))
        self.conn.commit()

    def get_setting(self, key, default=None):
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key, value) -> None:
        self.conn.execute(
            "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)))
        self.conn.commit()
