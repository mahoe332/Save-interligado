"""Parte 5 — qual save é mais atualizado.

Sinais: peso/tamanho dos arquivos de save, quantidade de arquivos e
última data de modificação. A data sozinha nunca decide: só um lado
mudou desde o manifesto substitui sozinho; os dois mudaram, pergunta
com recomendação.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .save_pc import listar_arquivos_save


@dataclass(frozen=True)
class ArquivoEstado:
    tamanho: int
    modificado: float
    hash: str


@dataclass(frozen=True)
class EstadoSave:
    arquivos: dict[str, ArquivoEstado]

    @property
    def vazio(self) -> bool:
        return not self.arquivos

    @property
    def total_bytes(self) -> int:
        return sum(arquivo.tamanho for arquivo in self.arquivos.values())

    @property
    def quantidade(self) -> int:
        return len(self.arquivos)

    @property
    def ultima_modificacao(self) -> float:
        return max(
            (arquivo.modificado for arquivo in self.arquivos.values()),
            default=0.0,
        )

    @property
    def hashes(self) -> dict[str, str]:
        return {
            caminho: arquivo.hash
            for caminho, arquivo in sorted(self.arquivos.items())
        }


@dataclass(frozen=True)
class Decisao:
    # "pc", "android", "perguntar" ou "nada"
    acao: str
    recomendacao: str | None
    motivo: str
    estado_pc: EstadoSave
    estado_android: EstadoSave


def hash_arquivo(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def estado_local(pasta: Path) -> EstadoSave:
    arquivos: dict[str, ArquivoEstado] = {}
    for caminho in listar_arquivos_save(pasta):
        relativo = caminho.relative_to(pasta).as_posix()
        stat = caminho.stat()
        arquivos[relativo] = ArquivoEstado(
            tamanho=stat.st_size,
            modificado=stat.st_mtime,
            hash=hash_arquivo(caminho),
        )
    return EstadoSave(arquivos)


def carregar_manifesto(caminho: Path) -> dict[str, str] | None:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict):
        return None
    return {str(k): str(v) for k, v in dados.items()}


def salvar_manifesto(caminho: Path, estado: EstadoSave) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(
        json.dumps(estado.hashes, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    temporario.replace(caminho)


def _formatar_estado(estado: EstadoSave) -> str:
    if estado.vazio:
        return "vazio"
    data = datetime.fromtimestamp(estado.ultima_modificacao).strftime(
        "%d/%m/%Y %H:%M"
    )
    return (
        f"{estado.quantidade} arquivo(s), {estado.total_bytes} bytes, "
        f"última mudança {data}"
    )


def recomendar(
    estado_pc: EstadoSave, estado_android: EstadoSave
) -> tuple[str | None, str]:
    """Recomendação por peso + quantidade + data, nunca só pela data."""
    pontos = {"pc": 0, "android": 0}
    if estado_pc.total_bytes > estado_android.total_bytes * 1.05:
        pontos["pc"] += 2
    elif estado_android.total_bytes > estado_pc.total_bytes * 1.05:
        pontos["android"] += 2
    if estado_pc.quantidade > estado_android.quantidade:
        pontos["pc"] += 1
    elif estado_android.quantidade > estado_pc.quantidade:
        pontos["android"] += 1
    diferenca_data = (
        estado_pc.ultima_modificacao - estado_android.ultima_modificacao
    )
    if diferenca_data > 60:
        pontos["pc"] += 1
    elif diferenca_data < -60:
        pontos["android"] += 1

    detalhe = (
        f"PC: {_formatar_estado(estado_pc)}; "
        f"Android: {_formatar_estado(estado_android)}."
    )
    if pontos["pc"] == pontos["android"]:
        return None, f"Sinais empatados. {detalhe}"
    vencedor = "pc" if pontos["pc"] > pontos["android"] else "android"
    nome = "PC" if vencedor == "pc" else "Android"
    return vencedor, f"O save do {nome} parece mais avançado. {detalhe}"


def decidir(
    pasta_pc: Path,
    pasta_android: Path,
    manifesto: dict[str, str] | None,
) -> Decisao:
    """Decide a direção sem tocar em nenhum arquivo.

    ``pasta_android`` é o espelho local já baixado do celular.
    """
    estado_pc = estado_local(pasta_pc)
    estado_android = estado_local(pasta_android)

    if estado_pc.hashes == estado_android.hashes:
        return Decisao(
            "nada", None, "Os dois saves já estão iguais.",
            estado_pc, estado_android,
        )
    # Lado vazio nunca apaga o outro: ele recebe a cópia.
    if estado_pc.vazio and not estado_android.vazio:
        return Decisao(
            "android", "android",
            "O PC está sem save; o do Android substitui.",
            estado_pc, estado_android,
        )
    if estado_android.vazio and not estado_pc.vazio:
        return Decisao(
            "pc", "pc",
            "O Android está sem save; o do PC substitui.",
            estado_pc, estado_android,
        )

    if manifesto is not None:
        pc_mudou = estado_pc.hashes != manifesto
        android_mudou = estado_android.hashes != manifesto
        if pc_mudou and not android_mudou:
            return Decisao(
                "pc", "pc",
                "Só o save do PC mudou desde a última sincronização.",
                estado_pc, estado_android,
            )
        if android_mudou and not pc_mudou:
            return Decisao(
                "android", "android",
                "Só o save do Android mudou desde a última sincronização.",
                estado_pc, estado_android,
            )
        if pc_mudou and android_mudou:
            recomendacao, motivo = recomendar(estado_pc, estado_android)
            return Decisao(
                "perguntar", recomendacao,
                "Os dois saves mudaram desde a última sincronização. "
                + motivo,
                estado_pc, estado_android,
            )
        return Decisao(
            "nada", None, "Nenhum lado mudou desde a última sincronização.",
            estado_pc, estado_android,
        )

    recomendacao, motivo = recomendar(estado_pc, estado_android)
    return Decisao(
        "perguntar", recomendacao,
        "Primeira sincronização deste jogo, com save dos dois lados. "
        + motivo,
        estado_pc, estado_android,
    )
