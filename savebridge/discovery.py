"""Procura só de leitura de possíveis saves no Windows. Nunca confirma nem altera nada."""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .paths import MAX_FILE_BYTES, is_link
from .steam import vdf
from .steam.library import SteamGame

SKIP_DIRS = {"cache", "caches", "shadercache", "shaders", "logs", "log", "crashdumps", "temp", "tmp",
             "node_modules", "__pycache__", "redist", "redistributables", "movies", "video", "videos",
             "localization", "localisation", "microsoft", "packages"}
SAVE_EXTENSIONS = {".sav", ".save", ".slot", ".profile", ".progress", ".userdata"}
DATA_EXTENSIONS = {".dat", ".bin", ".data", ".db", ".sqlite", ".sqlite3", ".json", ".xml", ".ini", ".cfg", ".txt"}
SAVE_NAME_RE = re.compile(r"(save|profile|progress|slot|checkpoint|userdata|user_data)", re.I)
MAX_DEPTH = 4
MAX_FILES_PER_FOLDER = 500


def norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold().replace("™", "").replace("®", ""))


@dataclass
class Candidate:
    appid: str
    folder: str
    source: str
    confidence: str  # alta | média | baixa
    files: list[dict]


def user_roots(home: Path | None = None) -> list[tuple[str, Path]]:
    home = home or Path(os.environ.get("USERPROFILE") or Path.home())
    appdata = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    roots = [("Documentos/My Games", home / "Documents" / "My Games"), ("Saved Games", home / "Saved Games"),
             ("Documentos", home / "Documents"), ("AppData/Roaming", appdata), ("AppData/Local", local),
             ("AppData/LocalLow", local.parent / "LocalLow")]
    return [(label, path) for label, path in roots if path.is_dir()]


def _subdirs(path: Path) -> list[Path]:
    try:
        return [p for p in path.iterdir() if p.is_dir() and not is_link(p)]
    except OSError:
        return []


def _name_match(folder: str, game: str) -> str | None:
    """Só igualdade dá confiança média; prefixo longo dá baixa. 'Portal' nunca casa com 'Portal 2' como média."""
    a, b = norm(folder), norm(game)
    if not a or not b:
        return None
    if a == b:
        return "média"
    if min(len(a), len(b)) >= 8 and (a.startswith(b) or b.startswith(a)):
        return "baixa"
    return None


def describe_files(folder: Path, everything: bool = False, hashes: bool = True) -> list[dict]:
    found: list[dict] = []
    stack = [(folder, 0)]
    while stack and len(found) < MAX_FILES_PER_FOLDER:
        current, depth = stack.pop()
        try:
            items = sorted(current.iterdir())
        except OSError:
            continue
        for item in items:
            if is_link(item):
                continue
            try:
                if item.is_dir():
                    if depth < 3 and item.name.casefold() not in SKIP_DIRS:
                        stack.append((item, depth + 1))
                    continue
                info = item.stat()
                suffix = item.suffix.casefold()
                likely = (suffix in SAVE_EXTENSIONS or suffix in DATA_EXTENSIONS
                          or SAVE_NAME_RE.search(item.name))
                if not 0 < info.st_size <= MAX_FILE_BYTES or not (everything or likely):
                    continue
                record = {"path": str(item), "relpath": item.relative_to(folder).as_posix(),
                          "size": info.st_size,
                          "modified_utc": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat()}
                if hashes:
                    with item.open("rb") as stream:
                        record["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
                found.append(record)
            except OSError:
                continue
            if len(found) >= MAX_FILES_PER_FOLDER:
                break
    return found


def _cloud_listed(app_dir: Path, appid: str) -> int:
    try:
        data = vdf.loads((app_dir / "remotecache.vdf").read_text("utf-8", "replace"))
        entries = vdf.get(data, appid, {})
        return sum(isinstance(v, dict) for v in entries.values())
    except (OSError, ValueError, AttributeError):
        return 0


def discover(games: list[SteamGame], accounts: list[Path], home: Path | None = None) -> dict[str, list[Candidate]]:
    """Devolve candidatos por App ID, ordenados por confiança."""
    results: dict[str, list[Candidate]] = {g.appid: [] for g in games}

    def add(appid: str, folder: Path, source: str, confidence: str, everything: bool = False):
        if any(c.folder == str(folder) for c in results[appid]):
            return
        files = describe_files(folder, everything)
        if files:
            results[appid].append(Candidate(appid, str(folder), source, confidence, files))

    # Steam Cloud: ligação exata por App ID.
    for account in accounts:
        for game in games:
            remote = account / game.appid / "remote"
            if remote.is_dir():
                listed = _cloud_listed(account / game.appid, game.appid)
                add(game.appid, remote, f"Steam userdata (conta {account.name}, {listed} no remotecache)",
                    "alta", everything=True)

    # Pastas de utilizador: percorridas uma única vez para todos os jogos.
    seen: set[str] = set()
    stack = [(path, label, 0) for label, path in reversed(user_roots(home))]
    while stack:
        current, label, depth = stack.pop()
        for child in _subdirs(current):
            key = os.path.normcase(child)
            if key in seen or child.name.casefold() in SKIP_DIRS:
                continue
            seen.add(key)
            for game in games:
                confidence = _name_match(child.name, game.name)
                if confidence:
                    add(game.appid, child, label, confidence)
            if depth + 1 < MAX_DEPTH:
                stack.append((child, label, depth + 1))

    order = {"alta": 0, "média": 1, "baixa": 2}
    for items in results.values():
        items.sort(key=lambda c: (order[c.confidence], c.folder.casefold()))
    return results
