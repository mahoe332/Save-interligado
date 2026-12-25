"""Deteção da Steam, das bibliotecas e dos jogos instalados (só leitura)."""
from __future__ import annotations

import csv
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .. import __version__
from . import vdf

# Componentes da própria Steam que aparecem como manifestos mas não são jogos.
TOOL_APPIDS = {"228980", "1070560", "1391110", "1628350", "1493710", "2180100", "1887720"}


@dataclass
class SteamGame:
    appid: str
    name: str
    library: str
    game_dir: str
    installed: bool = True


@dataclass
class SteamScan:
    roots: list[str] = field(default_factory=list)
    libraries: list[str] = field(default_factory=list)
    games: list[SteamGame] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _registry_roots() -> list[Path]:
    if sys.platform != "win32":
        return []
    import winreg

    keys = [
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
    ]
    found = []
    for hive, key, value in keys:
        try:
            with winreg.OpenKey(hive, key) as handle:
                found.append(Path(winreg.QueryValueEx(handle, value)[0]))
        except OSError:
            continue
    return found


def find_steam_roots(extra: list[Path] | None = None) -> list[Path]:
    candidates = list(extra or []) + _registry_roots()
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]) / "Steam")
    roots, seen = [], set()
    for path in candidates:
        key = os.path.normcase(os.path.normpath(path))
        if key not in seen and (path / "steamapps").is_dir():
            seen.add(key)
            roots.append(path)
    return roots


def _read_vdf(path: Path) -> dict:
    return vdf.loads(path.read_text(encoding="utf-8", errors="replace"))


def _libraries(root: Path, errors: list[str]) -> list[Path]:
    libs = [root]
    for listing in (root / "steamapps" / "libraryfolders.vdf", root / "config" / "libraryfolders.vdf"):
        if not listing.is_file():
            continue
        try:
            node = vdf.get(_read_vdf(listing), "libraryfolders", {})
        except (OSError, vdf.VdfError) as exc:
            errors.append(f"{listing}: {exc}")
            continue
        for key, value in node.items():
            if not key.isdigit():
                continue
            # formato novo: bloco com "path"; formato antigo: valor direto
            path = vdf.get(value, "path") if isinstance(value, dict) else value
            if path:
                libs.append(Path(path))
    return libs


def scan_steam(extra_roots: list[Path] | None = None) -> SteamScan:
    result = SteamScan()
    seen_libs: set[str] = set()
    games: dict[str, SteamGame] = {}
    for root in find_steam_roots(extra_roots):
        result.roots.append(str(root))
        for lib in _libraries(root, result.errors):
            key = os.path.normcase(os.path.normpath(lib))
            if key in seen_libs:
                continue
            seen_libs.add(key)
            steamapps = lib / "steamapps"
            if not steamapps.is_dir():
                result.errors.append(f"biblioteca inacessível: {lib}")
                continue
            result.libraries.append(str(lib))
            for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
                try:
                    state = vdf.get(_read_vdf(manifest), "AppState", {})
                    appid = str(vdf.get(state, "appid", "")).strip()
                    name = str(vdf.get(state, "name", "")).strip()
                    installdir = str(vdf.get(state, "installdir", "")).strip()
                    flags = int(vdf.get(state, "StateFlags", "4") or 4)
                    if not appid.isdigit() or not name:
                        raise vdf.VdfError("manifesto sem appid ou nome")
                except (OSError, ValueError, AttributeError) as exc:
                    result.errors.append(f"{manifest.name}: {exc}")
                    continue
                if appid in TOOL_APPIDS:
                    continue
                game_dir = steamapps / "common" / installdir
                game = SteamGame(appid, name, str(lib), str(game_dir),
                                 installed=bool(flags & 4) and bool(installdir) and game_dir.is_dir())
                if appid not in games or (game.installed and not games[appid].installed):
                    games[appid] = game
    result.games = sorted(games.values(), key=lambda g: g.name.casefold())
    return result


def steam_accounts(roots: list[str]) -> list[Path]:
    accounts = []
    for root in roots:
        userdata = Path(root) / "userdata"
        if userdata.is_dir():
            accounts += sorted(p for p in userdata.iterdir() if p.is_dir() and p.name.isdigit() and p.name != "0")
    return accounts


def export_library(scan: SteamScan, out: Path) -> tuple[Path, Path]:
    """Escreve JSON (compatível com o scanner 0.2) e CSV."""
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "app": "SaveBridge",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "libraries": scan.libraries,
        "games": [asdict(g) for g in scan.games],
        "errors": scan.errors,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    csv_path = out.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=["appid", "name", "installed", "library", "game_dir"])
        writer.writeheader()
        for game in scan.games:
            row = asdict(game)
            # evita que o Excel interprete um nome como fórmula
            if row["name"].startswith(("=", "+", "-", "@")):
                row["name"] = "'" + row["name"]
            writer.writerow(row)
    return out, csv_path
