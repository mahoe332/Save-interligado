"""Detecção local da Steam e enumeração dos jogos instalados (somente leitura)."""
from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .vdf import get_ci, parse_vdf


@dataclass
class SteamGame:
    app_id: str
    name: str
    install_dir: str          # pasta completa do jogo
    library_path: str         # raiz da biblioteca Steam
    manifest_path: str
    size_on_disk: int = 0
    last_updated: int = 0
    state_flags: int = 0

    @property
    def fully_installed(self) -> bool:
        # StateFlags bit 4 (valor 4) = totalmente instalado.
        return bool(self.state_flags & 4)


@dataclass
class SteamInstall:
    root: str
    libraries: list[str] = field(default_factory=list)
    games: list[SteamGame] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _registry_steam_path() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        for hive, sub in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam"),
        ):
            try:
                with winreg.OpenKey(hive, sub) as key:
                    for value in ("SteamPath", "InstallPath"):
                        try:
                            path, _ = winreg.QueryValueEx(key, value)
                            if path and Path(path).is_dir():
                                return str(path)
                        except OSError:
                            continue
            except OSError:
                continue
    except ImportError:
        return None
    return None


def candidate_steam_roots() -> list[Path]:
    roots: list[Path] = []
    env = os.environ.get("SAVEBRIDGE_STEAM_PATH")
    if env:
        roots.append(Path(env))
    reg = _registry_steam_path()
    if reg:
        roots.append(Path(reg))
    if sys.platform == "win32":
        for var in ("ProgramFiles(x86)", "ProgramFiles"):
            base = os.environ.get(var)
            if base:
                roots.append(Path(base) / "Steam")
        roots += [Path(r"C:\Steam"), Path(r"D:\Steam"), Path(r"E:\Steam")]
    else:  # útil para testes/desenvolvimento fora do Windows
        home = Path.home()
        roots += [home / ".steam" / "steam", home / ".local" / "share" / "Steam"]
    seen, unique = set(), []
    for r in roots:
        key = str(r).lower()
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def find_steam_root(explicit: str | None = None) -> Path | None:
    candidates = [Path(explicit)] if explicit else candidate_steam_roots()
    for cand in candidates:
        if (cand / "steamapps").is_dir():
            return cand
    return None


def read_libraries(steam_root: Path) -> list[Path]:
    """Raiz + bibliotecas de steamapps/libraryfolders.vdf (formatos novo e antigo)."""
    libraries = [steam_root]
    vdf_path = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf_path.is_file():
        try:
            data = parse_vdf(vdf_path.read_text(encoding="utf-8", errors="replace"))
            folders = get_ci(data, "libraryfolders", {}) or {}
            for key, value in folders.items():
                path = None
                if isinstance(value, dict):
                    path = get_ci(value, "path")
                elif isinstance(value, str) and key.isdigit():
                    path = value  # formato antigo: "1" "D:\\SteamLibrary"
                if path:
                    libraries.append(Path(path.replace("\\\\", "\\")))
        except Exception:
            pass  # biblioteca extra ilegível não pode derrubar o scanner
    seen, unique = set(), []
    for lib in libraries:
        key = str(lib).lower().rstrip("\\/")
        if key not in seen and (lib / "steamapps").is_dir():
            seen.add(key)
            unique.append(lib)
    return unique


def _parse_manifest(path: Path, library: Path) -> SteamGame | None:
    try:
        data = parse_vdf(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    state = get_ci(data, "AppState", {}) or {}
    app_id = str(get_ci(state, "appid", "") or "").strip()
    name = str(get_ci(state, "name", "") or "").strip()
    installdir = str(get_ci(state, "installdir", "") or "").strip()
    if not app_id:
        # appmanifest_<appid>.acf — o nome do arquivo também carrega o id.
        app_id = path.stem.removeprefix("appmanifest_")
    if not name:
        name = installdir or f"App {app_id}"

    def _int(key: str) -> int:
        try:
            return int(get_ci(state, key, 0) or 0)
        except (TypeError, ValueError):
            return 0

    install_path = library / "steamapps" / "common" / installdir if installdir else library
    return SteamGame(
        app_id=app_id,
        name=name,
        install_dir=str(install_path),
        library_path=str(library),
        manifest_path=str(path),
        size_on_disk=_int("SizeOnDisk"),
        last_updated=_int("LastUpdated"),
        state_flags=_int("StateFlags"),
    )


def scan_steam(explicit_root: str | None = None) -> SteamInstall:
    root = find_steam_root(explicit_root)
    if root is None:
        return SteamInstall(root="", errors=[
            "Steam não encontrada. Informe a pasta manualmente ou defina "
            "SAVEBRIDGE_STEAM_PATH."])
    install = SteamInstall(root=str(root))
    libraries = read_libraries(root)
    install.libraries = [str(p) for p in libraries]
    by_id: dict[str, SteamGame] = {}
    for library in libraries:
        steamapps = library / "steamapps"
        for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
            game = _parse_manifest(manifest, library)
            if game is None:
                install.errors.append(f"manifest ilegível: {manifest}")
                continue
            by_id.setdefault(game.app_id, game)
    install.games = sorted(by_id.values(), key=lambda g: g.name.lower())
    return install


def games_to_json(games: list[SteamGame]) -> str:
    return json.dumps([asdict(g) for g in games], ensure_ascii=False, indent=2)


def games_to_csv(games: list[SteamGame]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["app_id", "name", "install_dir", "library_path",
                     "size_on_disk", "last_updated", "fully_installed"])
    for g in games:
        writer.writerow([g.app_id, g.name, g.install_dir, g.library_path,
                         g.size_on_disk, g.last_updated, g.fully_installed])
    return buf.getvalue()


def is_game_running(game: SteamGame) -> bool:
    """True se algum .exe da pasta do jogo estiver em execução.

    Heurística conservadora: só bloqueia a sincronização, nunca libera à força.
    """
    install = Path(game.install_dir)
    if not install.is_dir():
        return False
    exe_names = {p.name.lower() for p in install.rglob("*.exe")
                 if "redist" not in str(p).lower() and "uninstall" not in p.name.lower()}
    if not exe_names:
        return False
    try:
        if sys.platform == "win32":
            out = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                                 capture_output=True, text=True, timeout=15).stdout
            running = {line.split('","')[0].strip('"').lower()
                       for line in out.splitlines() if line.strip()}
        else:
            out = subprocess.run(["ps", "-eo", "comm="],
                                 capture_output=True, text=True, timeout=15).stdout
            running = {line.strip().lower() for line in out.splitlines()}
    except Exception:
        return False
    return bool(exe_names & running)
