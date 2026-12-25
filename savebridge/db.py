"""Estado local em SQLite: perfis, manifestos, histórico, dispositivos e definições."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles(id INTEGER PRIMARY KEY AUTOINCREMENT, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS manifest(profile_id INTEGER, binding TEXT, relpath TEXT,
    android_sha TEXT, windows_sha TEXT, PRIMARY KEY(profile_id, relpath));
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, profile_id INTEGER, at TEXT,
    direction TEXT, ok INTEGER, summary TEXT, backup_dir TEXT);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, name TEXT, token_hash TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        self._lock = threading.RLock()
        self._con = sqlite3.connect(path, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        with self._lock, self._con:
            self._con.executescript(_SCHEMA)

    def close(self):
        self._con.close()

    def _run(self, sql, args=()):
        with self._lock, self._con:
            cur = self._con.execute(sql, args)
            return cur.fetchall(), cur.lastrowid

    # perfis
    def save_profile(self, profile: dict) -> int:
        data = {k: v for k, v in profile.items() if k != "id"}
        text = json.dumps(data, ensure_ascii=False)
        if profile.get("id"):
            self._run("UPDATE profiles SET json=? WHERE id=?", (text, profile["id"]))
        else:
            profile["id"] = self._run("INSERT INTO profiles(json) VALUES(?)", (text,))[1]
        return profile["id"]

    def profiles(self) -> list[dict]:
        rows, _ = self._run("SELECT id, json FROM profiles ORDER BY id")
        return [{**json.loads(r["json"]), "id": r["id"]} for r in rows]

    def profile(self, profile_id: int) -> dict:
        for item in self.profiles():
            if item["id"] == profile_id:
                return item
        raise KeyError(profile_id)

    def delete_profile(self, profile_id: int):
        self._run("DELETE FROM profiles WHERE id=?", (profile_id,))
        self._run("DELETE FROM manifest WHERE profile_id=?", (profile_id,))

    # manifesto
    def manifest(self, profile_id: int, binding: str) -> dict[str, tuple[str, str]]:
        rows, _ = self._run("SELECT * FROM manifest WHERE profile_id=? AND binding=?", (profile_id, binding))
        return {r["relpath"]: (r["android_sha"], r["windows_sha"]) for r in rows}

    def update_manifest(self, profile_id: int, binding: str, entries: dict[str, tuple[str, str]]):
        with self._lock, self._con:
            self._con.execute("DELETE FROM manifest WHERE profile_id=? AND binding<>?", (profile_id, binding))
            self._con.executemany("INSERT OR REPLACE INTO manifest VALUES(?,?,?,?,?)",
                                  [(profile_id, binding, rel, a, w) for rel, (a, w) in entries.items()])

    # histórico
    def add_history(self, profile_id, direction, ok, summary, backup_dir=""):
        self._run("INSERT INTO history(profile_id,at,direction,ok,summary,backup_dir) VALUES(?,?,?,?,?,?)",
                  (profile_id, now(), direction, int(ok), summary, str(backup_dir)))

    def history(self, limit=200) -> list[dict]:
        rows, _ = self._run("SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    # dispositivos (guarda-se apenas o hash do token)
    def add_device(self, name: str) -> tuple[str, str]:
        device_id, token = secrets.token_hex(8), secrets.token_urlsafe(32)
        self._run("INSERT INTO devices VALUES(?,?,?,?)",
                  (device_id, name[:80], hashlib.sha256(token.encode()).hexdigest(), now()))
        return device_id, token

    def authenticate(self, token: str) -> str | None:
        digest = hashlib.sha256(token.encode()).hexdigest()
        rows, _ = self._run("SELECT id, token_hash FROM devices")
        return next((r["id"] for r in rows if hmac.compare_digest(r["token_hash"], digest)), None)

    def devices(self) -> list[dict]:
        rows, _ = self._run("SELECT id, name, created FROM devices ORDER BY created")
        return [dict(r) for r in rows]

    def revoke_device(self, device_id: str):
        self._run("DELETE FROM devices WHERE id=?", (device_id,))

    # definições
    def get(self, key: str, default=None):
        rows, _ = self._run("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def set(self, key: str, value):
        self._run("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))
