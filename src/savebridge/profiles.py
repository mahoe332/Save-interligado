"""Perfis de jogo (JSON versionado) e correspondência Android ↔ Steam.

Um perfil só é considerado validado quando alguém testou de verdade.
Nada aqui inventa caminho ou compatibilidade: desconhecido fica vazio.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

PROFILE_SCHEMA = 1
COMPAT_MODES = ("direct", "adapter", "unknown")
STATUSES = (
    "compatible_direct",      # cópia direta validada
    "conversion_available",   # adaptador validado
    "conversion_experimental",
    "path_unconfigured",
    "save_inaccessible",
    "incompatible",
    "conflict",
    "validation_error",
)


@dataclass
class GameProfile:
    title: str
    steam_app_id: str = ""
    android_packages: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    android_save_paths: list[str] = field(default_factory=list)
    windows_save_paths: list[str] = field(default_factory=list)
    android_format: str = ""
    windows_format: str = ""
    compat_mode: str = "unknown"        # direct | adapter | unknown
    adapter: str | None = None
    validated: bool = False
    android_version: str = ""
    windows_version: str = ""
    notes: str = ""
    profile_schema: int = PROFILE_SCHEMA

    def validate(self) -> list[str]:
        errors = []
        if not self.title.strip():
            errors.append("título vazio")
        if self.compat_mode not in COMPAT_MODES:
            errors.append(f"compat_mode inválido: {self.compat_mode!r}")
        if self.compat_mode == "adapter" and not self.adapter:
            errors.append("compat_mode=adapter exige o nome do adaptador")
        if self.validated and self.compat_mode == "unknown":
            errors.append("perfil validado não pode ter compatibilidade desconhecida")
        for pkg in self.android_packages:
            if not re.fullmatch(r"[A-Za-z][\w]*(\.[\w]+)+", pkg):
                errors.append(f"package Android suspeito: {pkg!r}")
        return errors

    @property
    def status(self) -> str:
        if not self.windows_save_paths or not self.android_save_paths:
            return "path_unconfigured"
        if self.compat_mode == "direct" and self.validated:
            return "compatible_direct"
        if self.compat_mode == "adapter" and self.validated:
            return "conversion_available"
        if self.compat_mode in ("direct", "adapter"):
            return "conversion_experimental"
        return "incompatible" if self.validated else "conversion_experimental"

    def to_json_dict(self) -> dict:
        return {
            "profile_schema": self.profile_schema,
            "game": {"title": self.title, "steam_app_id": self.steam_app_id,
                     "android_packages": self.android_packages,
                     "aliases": self.aliases},
            "android": {"save_paths": self.android_save_paths,
                        "format": self.android_format, "version": self.android_version},
            "windows": {"save_paths": self.windows_save_paths,
                        "format": self.windows_format, "version": self.windows_version},
            "compatibility": {"mode": self.compat_mode, "validated": self.validated,
                              "adapter": self.adapter},
            "notes": self.notes,
        }

    @classmethod
    def from_json_dict(cls, data: dict) -> "GameProfile":
        if int(data.get("profile_schema", 0)) != PROFILE_SCHEMA:
            raise ValueError(f"profile_schema não suportado: {data.get('profile_schema')!r}")
        game = data.get("game", {})
        android = data.get("android", {})
        windows = data.get("windows", {})
        compat = data.get("compatibility", {})
        return cls(
            title=str(game.get("title", "")),
            steam_app_id=str(game.get("steam_app_id", "")),
            android_packages=list(game.get("android_packages", [])),
            aliases=list(game.get("aliases", [])),
            android_save_paths=list(android.get("save_paths", [])),
            windows_save_paths=list(windows.get("save_paths", [])),
            android_format=str(android.get("format", "")),
            windows_format=str(windows.get("format", "")),
            compat_mode=str(compat.get("mode", "unknown")),
            adapter=compat.get("adapter"),
            validated=bool(compat.get("validated", False)),
            android_version=str(android.get("version", "")),
            windows_version=str(windows.get("version", "")),
            notes=str(data.get("notes", "")),
        )

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_json_dict(), ensure_ascii=False, indent=2),
                              encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "GameProfile":
        return cls.from_json_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def normalize_title(title: str) -> str:
    text = unicodedata.normalize("NFKD", title.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"\b(the pristine cut|pristine cut|remastered|remake|goty|"
                  r"complete edition|definitive edition|hd|edition|the game)\b",
                  " ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def match_confidence(android_title: str, steam_title: str,
                     aliases: list[str] | None = None) -> float:
    """0..1. Serve para sugerir; associação automática só com 1.0 e sem ambiguidade."""
    a = normalize_title(android_title)
    candidates = [normalize_title(steam_title)] + [normalize_title(x) for x in (aliases or [])]
    if a in candidates:
        return 1.0
    # "Naruto Storm 4 (PC nativo)" é o "NARUTO SHIPPUDEN: Ultimate
    # Ninja STORM 4": tirando o enfeite do port, todas as palavras do
    # app estão no título da Steam.
    generic = {"pc", "nativo", "port", "android", "mobile", "edition",
               "remastered", "the", "de", "do", "da"}
    a_tokens = {t for t in a.split() if t not in generic}
    # "Hades (PC nativo)" sem o enfeite é exatamente "Hades".
    if a_tokens and any(a_tokens == set(c.split()) for c in candidates):
        return 1.0
    if len(a_tokens) >= 2:
        for c in candidates:
            if a_tokens <= set(c.split()):
                return 0.92
    return max((SequenceMatcher(None, a, c).ratio() for c in candidates), default=0.0)


def suggest_matches(android_title: str, steam_games, profiles=None, limit: int = 5):
    """Retorna [(confiança, jogo)] ordenado. Quem decide é o usuário."""
    alias_by_app = {}
    for profile in profiles or []:
        if profile.steam_app_id:
            alias_by_app[profile.steam_app_id] = profile.aliases
    scored = [(match_confidence(android_title, g.name, alias_by_app.get(g.app_id)), g)
              for g in steam_games]
    scored = [(c, g) for c, g in scored if c >= 0.55]
    return sorted(scored, key=lambda item: -item[0])[:limit]


def load_v03_profiles(path: str | Path) -> list[dict]:
    """Lê o profiles/savebridge-profiles.json da v0.3 (confirmação manual).

    Devolve [{steam_app_id, title, android_package, windows_paths, notes}].
    A confirmação da v0.3 vale só para o caminho, não prova compatibilidade
    de formato — por isso o perfil importado continua não validado.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    out = []
    for profile in data.get("profiles", []):
        app_id = str(profile.get("steam_appid", "")).strip()
        if not app_id:
            continue
        folders = []
        for candidate in profile.get("candidate_files", []):
            raw = str(candidate.get("path", "")).strip()
            if raw:
                # Caminhos da v0.3 são do Windows, com barra invertida.
                folder = raw.replace("/", "\\").rsplit("\\", 1)[0]
                if folder not in folders:
                    folders.append(folder)
        out.append({
            "steam_app_id": app_id,
            "title": str(profile.get("game", "")),
            "android_package": str(
                profile.get("android_package_id", "")).strip(),
            "windows_paths": folders,
            "notes": str(profile.get("notes", "")),
        })
    return out
