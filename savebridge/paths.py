"""Diretórios da aplicação e validação de caminhos vindos de fontes não confiáveis."""
from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_FILES_PER_FOLDER = 2000
MAX_DEPTH = 16

_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}


def is_link(path: Path) -> bool:
    """Ligação simbólica ou junção NTFS (funciona também no Python 3.11)."""
    if path.is_symlink():
        return True
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == 0xA0000003
    except OSError:
        return False


def data_dir() -> Path:
    override = os.environ.get("SAVEBRIDGE_HOME")
    if override:
        base = Path(override)
    elif os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "SaveBridge"
    else:
        base = Path.home() / ".savebridge"
    base.mkdir(parents=True, exist_ok=True)
    return base


def check_relpath(value: str) -> str:
    """Valida um caminho relativo com separador '/'. Rejeita tudo o que possa sair da pasta."""
    if not isinstance(value, str) or not value or len(value) > 400:
        raise ValueError(f"caminho relativo inválido: {value!r}")
    if "\\" in value or value.startswith("/") or value.count("/") >= MAX_DEPTH:
        raise ValueError(f"caminho relativo inválido: {value!r}")
    for part in value.split("/"):
        if (part in ("", ".", "..") or part != part.rstrip(" .")
                or re.search(r'[<>:"|?*\x00-\x1f]', part)
                or part.split(".")[0].casefold() in _RESERVED):
            raise ValueError(f"caminho relativo inválido: {value!r}")
    return str(PurePosixPath(value))


def safe_join(root: Path, relpath: str) -> Path:
    target = root / check_relpath(relpath)
    resolved_root = root.resolve()
    if not target.resolve().is_relative_to(resolved_root):
        raise ValueError(f"caminho fora da pasta autorizada: {relpath!r}")
    return target


def expand_windows_path(value: str) -> Path:
    """Expande %VARIAVEL% também fora do Windows (útil em testes)."""
    def repl(match: re.Match) -> str:
        name = match.group(1)
        for key, val in os.environ.items():
            if key.casefold() == name.casefold():
                return val
        raise ValueError(f"variável de ambiente desconhecida: %{name}%")

    return Path(re.sub(r"%([^%]+)%", repl, value))


def portable_windows_path(path: Path) -> str:
    """Substitui prefixos pessoais por variáveis, para perfis partilháveis."""
    text = str(path)
    for var in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "PROGRAMFILES(X86)"):
        prefix = os.environ.get(var)
        if prefix and (text.casefold() == prefix.casefold()
                       or text.casefold().startswith(prefix.casefold() + os.sep)):
            return f"%{var}%" + text[len(prefix):]
    return text
