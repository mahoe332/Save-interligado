"""Parte 6 — backup do save substituído.

O backup da sincronização fica DENTRO da pasta de save de destino,
em ``backup-AAAAMMDD-HHMMSS``: no máximo 3 ali dentro, o mais velho
sai, e pasta de backup nunca é tratada como save nem apagada na
limpeza. As funções antigas de backup na pasta do programa
(``backups/mobile/<jogo>`` e ``backups/pc/<jogo>``) continuam aqui.
"""

from __future__ import annotations

import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path

from .save_pc import listar_arquivos_save

MAXIMO_BACKUPS = 3
LADOS = ("mobile", "pc")

_PADRAO_PASTA_BACKUP = re.compile(r"^backup-\d{8}-\d{6}(-\d+)?$")


def nome_backup(agora: datetime | None = None) -> str:
    """Nome da pasta de backup dentro da pasta de save."""
    carimbo = (agora or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"backup-{carimbo}"


def eh_pasta_backup(nome: str) -> bool:
    """True para ``backup-AAAAMMDD-HHMMSS`` (nunca é save)."""
    return bool(_PADRAO_PASTA_BACKUP.match((nome or "").strip()))


def slug_jogo(nome: str) -> str:
    texto = unicodedata.normalize("NFKD", nome or "jogo")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^A-Za-z0-9]+", "-", texto).strip("-").lower()
    return texto or "jogo"


def pasta_backups(programa_dir: Path, jogo: str, lado: str) -> Path:
    if lado not in LADOS:
        raise ValueError(f"Lado inválido para backup: {lado!r}")
    return programa_dir / "backups" / lado / slug_jogo(jogo)


def podar_backups(pasta: Path, manter: int = MAXIMO_BACKUPS) -> None:
    """Mantém só os backups mais novos da pasta."""
    if not pasta.is_dir():
        return
    backups = sorted(
        (item for item in pasta.iterdir() if item.is_dir()),
        key=lambda item: (item.stat().st_mtime, item.name),
    )
    while len(backups) > manter:
        mais_velho = backups.pop(0)
        shutil.rmtree(mais_velho)


def criar_backup(
    origem: Path,
    programa_dir: Path,
    jogo: str,
    lado: str,
    *,
    agora: datetime | None = None,
    manter: int = MAXIMO_BACKUPS,
) -> Path | None:
    """Copia o conjunto de save de ``origem`` para o backup.

    Devolve a pasta criada, ou None se não havia save para guardar
    (lado vazio não gera backup e não empurra os antigos para fora).
    """
    arquivos = listar_arquivos_save(origem)
    if not arquivos:
        return None
    destino_base = pasta_backups(programa_dir, jogo, lado)
    destino_base.mkdir(parents=True, exist_ok=True)
    carimbo = (agora or datetime.now()).strftime("%Y%m%d-%H%M%S")
    destino = destino_base / f"save-{carimbo}"
    sufixo = 2
    while destino.exists():
        destino = destino_base / f"save-{carimbo}-{sufixo}"
        sufixo += 1
    for arquivo in arquivos:
        alvo = destino / arquivo.relative_to(origem)
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(arquivo, alvo)
    podar_backups(destino_base, manter=manter)
    return destino if destino.exists() else None


def listar_backups(
    programa_dir: Path, jogo: str, lado: str
) -> list[Path]:
    pasta = pasta_backups(programa_dir, jogo, lado)
    if not pasta.is_dir():
        return []
    return sorted(
        (item for item in pasta.iterdir() if item.is_dir()),
        key=lambda item: (item.stat().st_mtime, item.name),
        reverse=True,
    )
