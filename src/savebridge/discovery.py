"""Descoberta de caminhos de save no Windows (candidatos, nunca certezas).

Hierarquia: perfil validado > Steam userdata > pastas comuns com o nome do
jogo > pasta do jogo. Cada candidato vem com o motivo, para o usuário
confirmar antes de qualquer sincronização.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .profiles import normalize_title

SAVE_HINTS = ("save", "saves", "savedata", "savegame", "profile", "userdata",
              "slot", "progress", "checkpoint")
# Pastas que nunca guardam save e só atrasam a busca (lista herdada da v0.3).
SKIP_DIRS = {
    "cache", "caches", "code_cache", "shadercache", "shaders", "logs",
    "log", "crashdumps", "temp", "tmp", "node_modules", "__pycache__",
    "redist", "redistributables", "engine", "content", "movies", "video",
    "videos", "localization", "localisation", "nvidia corporation",
    ".savebridge-lixeira",
}
MAX_DIRS_PER_BASE = 6000


@dataclass
class SaveCandidate:
    path: str
    reason: str
    confidence: float


def expand_windows_path(raw: str) -> Path:
    """Expande %VARIAVEIS% e ~ num caminho vindo de perfil."""
    expanded = os.path.expandvars(os.path.expanduser(raw.replace("/", os.sep)))
    return Path(expanded)


def _name_tokens(title: str) -> set[str]:
    return {t for t in normalize_title(title).split() if len(t) > 2}


def _looks_like_game_folder(folder: Path, tokens: set[str]) -> float:
    name = normalize_title(folder.name)
    if not name or not tokens:
        return 0.0
    hits = sum(1 for t in tokens if t in name.split())
    return hits / len(tokens)


def common_windows_bases() -> list[Path]:
    home = Path.home()
    bases = [
        home / "Documents" / "My Games", home / "Saved Games",
        Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "RenPy",
        home / "Documents",
        Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")),
        Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")),
        home / "AppData" / "LocalLow",
    ]
    seen, out = set(), []
    for b in bases:
        if str(b).lower() not in seen:
            seen.add(str(b).lower())
            out.append(b)
    return out


def discover_windows_saves(game, steam_root: str | None = None,
                           bases: list[Path] | None = None,
                           max_depth: int = 4) -> list[SaveCandidate]:
    candidates: dict[str, SaveCandidate] = {}

    def add(path: Path, reason: str, confidence: float):
        # Nunca a própria pasta do SaveBridge (espelhos/backups nossos
        # não são save do jogo) e pasta de demo/festival vale menos que
        # a do jogo completo (ex.: Absolum_SaveGame_Steam_Next_Fest).
        if any(part.casefold() == "savebridge" for part in path.parts):
            return
        lowered = path.name.casefold()
        if any(mark in lowered for mark in
               ("next_fest", "nextfest", "demo", "playtest", "beta")):
            confidence -= 0.35
            reason += " (parece demo/festival, vale menos)"
        key = str(path).lower()
        if path.exists() and (key not in candidates
                              or confidence > candidates[key].confidence):
            candidates[key] = SaveCandidate(str(path), reason, confidence)

    # 1) Steam Cloud / userdata: <Steam>/userdata/<conta>/<appid>/remote
    if steam_root:
        userdata = Path(steam_root) / "userdata"
        if userdata.is_dir():
            for account in userdata.iterdir():
                remote = account / str(game.app_id) / "remote"
                add(remote, "Steam userdata (Steam Cloud)", 0.95)
                add(account / str(game.app_id), "Steam userdata (sem pasta remote)", 0.55)

    tokens = _name_tokens(game.name)

    # 2) Pastas comuns com nome parecido com o do jogo. Desce também por
    # pastas da editora (AppData/Local/<Editora>/<Jogo>), reconhece o nome
    # colado (ExampleGame) e pasta com o AppID — ideias do scanner da v0.3,
    # com limites para não varrer o disco inteiro.
    title_key = normalize_title(game.name).replace(" ", "")
    for base in bases if bases is not None else common_windows_bases():
        if not base.is_dir():
            continue
        visited = 0
        stack = [(base, 0)]
        while stack and visited < MAX_DIRS_PER_BASE:
            folder, depth = stack.pop()
            visited += 1
            try:
                with os.scandir(folder) as entries:
                    children = [Path(e.path) for e in entries
                                if e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
            for child in children:
                if child.name.casefold() in SKIP_DIRS:
                    continue
                score = _looks_like_game_folder(child, tokens)
                child_key = normalize_title(child.name).replace(" ", "")
                exact = bool(title_key) and child_key == title_key
                contains = (len(title_key) >= 5 and title_key in child_key)
                # Ren'Py: pasta "<Jogo>-<numero>" dentro de AppData/RenPy.
                if base.name == "RenPy" and title_key and \
                        child_key.startswith(title_key):
                    exact = True
                if child.name == str(game.app_id):
                    add(child, f"pasta com o AppID em {base.name}", 0.85)
                elif exact or contains or score >= 0.6:
                    confidence = 0.9 if exact else 0.85 if contains \
                        else 0.5 + 0.4 * score
                    add(child, f"pasta com nome do jogo em {base.name}",
                        confidence)
                    try:
                        for sub in child.iterdir():
                            if sub.is_dir() and any(
                                    h in sub.name.lower()
                                    for h in SAVE_HINTS):
                                add(sub, "subpasta de save dentro da pasta "
                                         "do jogo", 0.92)
                    except OSError:
                        pass
                if depth < max_depth:
                    stack.append((child, depth + 1))

    # 3) Dentro da pasta de instalação
    install = Path(game.install_dir)
    if install.is_dir():
        for child in install.iterdir():
            if child.is_dir() and any(h in child.name.lower() for h in SAVE_HINTS):
                add(child, "pasta de save dentro da instalação do jogo", 0.7)

    return sorted(candidates.values(), key=lambda c: -c.confidence)


def android_save_templates(package: str) -> list[SaveCandidate]:
    """Caminhos Android prováveis. Acesso real depende de SAF/permissões."""
    return [
        SaveCandidate(f"Android/data/{package}/files",
                      "armazenamento externo do app (pode exigir SAF)", 0.7),
        SaveCandidate(f"Android/data/{package}/files/SaveGames",
                      "padrão comum de ports Unreal", 0.5),
        SaveCandidate(f"/data/data/{package}/files",
                      "armazenamento privado — inacessível sem root/exportação", 0.3),
    ]


def sanitize_relative_path(raw: str) -> str | None:
    """Normaliza caminho relativo e rejeita path traversal. None = inválido."""
    if not raw or "\x00" in raw:
        return None
    parts = []
    for part in re.split(r"[\\/]+", raw):
        if part in ("", "."):
            continue
        if part == ".." or ":" in part:
            return None
        parts.append(part)
    return "/".join(parts) if parts else None
