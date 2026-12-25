"""Perfis de jogo (JSON versionado) e estados de compatibilidade."""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
from pathlib import Path

from .paths import expand_windows_path, portable_windows_path

SCHEMA = 1
MODES = ("direct", "adapter", "incompatible")


def new_profile(title: str, steam_app_id: str, package: str = "") -> dict:
    return {
        "profile_schema": SCHEMA,
        "game": {"title": title, "steam_app_id": str(steam_app_id),
                 "android_packages": [package] if package else [], "aliases": []},
        "android": {"save_paths": [], "folder_id": "", "device_id": "", "format": "", "game_version": ""},
        "windows": {"save_paths": [], "game_dir": "", "game_version": ""},
        "files": {"include": ["*"], "exclude": ["*.tmp", "*.sbtmp", "*.sbold", "remotecache.vdf"]},
        "compatibility": {"mode": "direct", "validated": False, "adapter": None},
        "sync": {"auto": False},
    }


def check_profile(data: dict) -> dict:
    if not isinstance(data, dict) or data.get("profile_schema") != SCHEMA:
        raise ValueError("versão de perfil não suportada")
    base = new_profile("", "0")
    for key, value in base.items():
        if isinstance(value, dict):
            section = data.get(key, {})
            if not isinstance(section, dict):
                raise ValueError(f"secção inválida: {key}")
            data[key] = {**value, **section}
    if not str(data["game"]["steam_app_id"]).isdigit() or not data["game"]["title"]:
        raise ValueError("perfil sem título ou Steam App ID numérico")
    if data["compatibility"]["mode"] not in MODES:
        raise ValueError("modo de compatibilidade desconhecido")
    return data


def export_profile(profile: dict, out: Path) -> None:
    """Exporta sem dados pessoais nem ligações a dispositivos; nunca exporta como validado."""
    data = copy.deepcopy(profile)
    data.pop("id", None)
    data["android"].update(folder_id="", device_id="", save_paths=[])
    data["windows"]["game_dir"] = ""
    data["windows"]["save_paths"] = [portable_windows_path(Path(p)) if "%" not in p else p
                                     for p in data["windows"]["save_paths"]]
    data["sync"]["auto"] = False
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def import_profile(path: Path) -> dict:
    """Um perfil importado é sempre não validado: o utilizador tem de o confirmar."""
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("perfil demasiado grande")
    data = check_profile(json.loads(path.read_text(encoding="utf-8-sig")))
    data.pop("id", None)
    data["compatibility"]["validated"] = False
    data["sync"]["auto"] = False
    data["android"].update(folder_id="", device_id="")
    return data


def windows_folder(profile: dict) -> Path | None:
    paths = profile["windows"]["save_paths"]
    return expand_windows_path(paths[0]) if paths and paths[0].strip() else None


def included(profile: dict, relpath: str) -> bool:
    name = relpath.casefold()
    rules = profile["files"]

    def hit(patterns):
        return any(fnmatch.fnmatchcase(name, p.casefold()) or
                   fnmatch.fnmatchcase(name.rsplit("/", 1)[-1], p.casefold()) for p in patterns)

    return hit(rules["include"]) and not hit(rules["exclude"])


def binding(profile: dict) -> str:
    """Muda quando muda o que está a ser sincronizado; invalida o manifesto anterior."""
    parts = [profile["android"]["device_id"], profile["android"]["folder_id"],
             *profile["windows"]["save_paths"][:1], profile["compatibility"]["mode"],
             str(profile["compatibility"]["adapter"])]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def state_label(profile: dict) -> str:
    compat = profile["compatibility"]
    if compat["mode"] == "incompatible":
        return "Incompatível"
    if not profile["windows"]["save_paths"] or not profile["android"]["folder_id"]:
        return "Caminho por configurar"
    if not compat["validated"]:
        return "Conversão experimental — requer confirmação explícita" if compat["mode"] == "adapter" \
            else "Cópia direta por validar — requer confirmação explícita"
    return "Conversão disponível — adaptador validado" if compat["mode"] == "adapter" \
        else "Compatível — cópia direta validada"
