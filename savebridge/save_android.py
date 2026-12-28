"""Parte 3 — localização do save no Android.

Primeiro a pasta base com nome, sigla ou diminutivo do jogo
(DBFZ, SSSS; varredura superficial). Depois, dentro dela e em
``Android/data/<pacote>/files``, o arquivo com o mesmo nome do
save do PC ou conhecido (SSSS-SAVEDATA0) e as subpastas
SteamCloud/steam/remote/saves: a pasta desse arquivo é o destino.
Pasta com mais de 60 arquivos nunca é pasta de save.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Protocol

from .jogos import (
    JogoAndroid,
    apelidos_de,
    limpar_nome,
    normalizar,
    siglas,
)
from .save_pc import arquivo_de_save

RAIZES_SUPERFICIAIS = (
    "/sdcard",
    "/sdcard/Download",
    "/sdcard/Documents",
    "/sdcard/Games",
    "/sdcard/Android/data",
    "/sdcard/Android/obb",
)
LIMITE_ARQUIVOS = 60


class ADB(Protocol):
    conectado: bool

    def shell(self, comando: str, timeout: int | None = None) -> str: ...

    def pull(self, remoto: str, local) -> bool: ...

    def push(self, local, remoto: str) -> bool: ...


@dataclass(frozen=True)
class SaveAndroid:
    caminho_remoto: str
    arquivos: tuple[str, ...]
    pasta_base: str
    motivo: str


@dataclass(frozen=True)
class ResultadoSaveAndroid:
    save: SaveAndroid | None
    motivo: str
    # Onde procurou e o que achou, para o log quando não localizar.
    log: tuple[str, ...] = ()


# Subpastas onde o save costuma ficar dentro da pasta base e de
# Android/data/<pacote>/files (Saint Seiya: files/SteamCloud e
# files/steam/remote; recompilado: savedata/remote, saves).
SUBPASTAS_SAVE_ANDROID = (
    "files/SteamCloud",
    "files/steam/remote",
    "files/saves",
    "files/savedata",
    "files/savegames",
    "files/remote",
    "files/Saved Games",
    "SteamCloud",
    "steam/remote",
    "saves",
    "savedata",
    "savedata/remote",
    "savegames",
    "remote",
    "Saved Games",
    "user/Documents/Saved Games",
)
# Arquivo de save conhecido pelo diminutivo do jogo, procurado
# mesmo quando o save do PC não foi localizado (sem nome do PC).
ARQUIVOS_CONHECIDOS_POR_APELIDO = {
    "ssss": ("SSSS-SAVEDATA0",),
}


def _eh_copia_nossa(caminho: str) -> bool:
    if ".savebridge-" in caminho.lower():
        return True
    # Backup dentro da pasta de save nunca é save.
    return any(
        re.fullmatch(r"backup-\d{8}-\d{6}(-\d+)?", parte)
        for parte in caminho.replace("\\", "/").split("/")[:-1]
    )


def _listar_nomes(adb: ADB, pasta: str) -> list[str]:
    saida = adb.shell(f"ls -1 {shlex.quote(pasta)} 2>/dev/null")
    return [linha.strip() for linha in saida.splitlines() if linha.strip()]


def _existe_pasta(adb: ADB, pasta: str) -> bool:
    saida = adb.shell(
        f"test -d {shlex.quote(pasta)} && echo sim 2>/dev/null"
    )
    return saida.strip() == "sim"


def listar_arquivos_remotos(
    adb: ADB, pasta: str, limite: int = LIMITE_ARQUIVOS + 1
) -> list[str]:
    """Caminhos relativos dos arquivos da pasta (até o limite)."""
    saida = adb.shell(
        f"find {shlex.quote(pasta)} -maxdepth 4 -type f 2>/dev/null "
        f"| head -n {limite}"
    )
    relativos: list[str] = []
    prefixo = pasta.rstrip("/") + "/"
    for linha in saida.splitlines():
        caminho = linha.strip()
        if not caminho or _eh_copia_nossa(caminho):
            continue
        relativos.append(
            caminho[len(prefixo) :] if caminho.startswith(prefixo) else caminho
        )
    return sorted(relativos)


def _pasta_base_bate(nome_pasta: str, titulo_pc: str, pacote: str) -> bool:
    tokens_pasta = {
        token
        for token in limpar_nome(nome_pasta).split()
        if token not in {"pc", "nativo", "port", "mobile", "android"}
    }
    tokens_titulo = set(limpar_nome(titulo_pc).split())
    compacto_pasta = limpar_nome(nome_pasta).replace(" ", "")
    compacto_titulo = limpar_nome(titulo_pc).replace(" ", "")
    if nome_pasta == pacote:
        return True
    # Pasta do pacote em Android/data (com.shadow.ssss) conta como
    # base do jogo mesmo quando quem casou foi a pasta solta:
    # a sigla do título está no nome do pacote.
    segmentos = set(re.split(r"[^a-z0-9]+", nome_pasta.lower()))
    if siglas(titulo_pc) & segmentos:
        return True
    if compacto_titulo and compacto_titulo in compacto_pasta:
        return True
    if compacto_pasta in {compacto_titulo, *siglas(titulo_pc)}:
        return True
    # Diminutivo conhecido: pasta DBFZ/SSSS é base do título longo.
    if apelidos_de(nome_pasta) & apelidos_de(titulo_pc):
        return True
    if tokens_titulo and tokens_titulo.issubset(tokens_pasta):
        return True
    if tokens_pasta and tokens_pasta.issubset(tokens_titulo):
        return True
    return False


def pastas_base(
    adb: ADB, jogo_android: JogoAndroid, titulo_pc: str
) -> list[str]:
    """Pastas candidatas a conter o jogo, sem aprofundar ainda."""
    bases: list[str] = []

    def adicionar(caminho: str) -> None:
        if caminho not in bases and not _eh_copia_nossa(caminho):
            bases.append(caminho)

    # Pasta achada na varredura de jogos entra primeiro.
    if jogo_android.pasta_base:
        adicionar(jogo_android.pasta_base)
    # Pasta padrão do pacote sempre entra.
    if jogo_android.pacote:
        for raiz in ("/sdcard/Android/data", "/sdcard/Android/obb"):
            candidato = f"{raiz}/{jogo_android.pacote}"
            if _existe_pasta(adb, candidato):
                adicionar(candidato)

    for raiz in RAIZES_SUPERFICIAIS:
        for nome in _listar_nomes(adb, raiz):
            if _pasta_base_bate(nome, titulo_pc, jogo_android.pacote):
                adicionar(f"{raiz}/{nome}")
    return bases


def _candidato_valido(
    adb: ADB, pasta: str, nomes_pc: list[str]
) -> SaveAndroid | None:
    arquivos = listar_arquivos_remotos(adb, pasta)
    if len(arquivos) > LIMITE_ARQUIVOS:
        return None
    pasta_eh_save = normalizar(PurePosixPath(pasta).name) in {
        "remote",
        "save",
        "saved games",
        "savedata",
        "savegames",
        "saves",
        "steamcloud",
    }
    de_save = tuple(
        arquivo
        for arquivo in arquivos
        if arquivo_de_save(arquivo)
        or (
            pasta_eh_save
            and not arquivo.lower().endswith(
                (".dll", ".so", ".log", ".ini", ".cache")
            )
        )
    )
    if not de_save:
        return None
    return SaveAndroid(
        caminho_remoto=pasta,
        arquivos=de_save,
        pasta_base=pasta,
        motivo="",
    )


def _pontos(candidato: SaveAndroid, nomes_pc: list[str]) -> tuple:
    nomes_presentes = {
        PurePosixPath(arquivo).name.lower() for arquivo in candidato.arquivos
    }
    iguais = sum(1 for nome in nomes_pc if nome.lower() in nomes_presentes)
    caminho = candidato.caminho_remoto.lower()
    preferencia = 0
    if "/steamcloud" in caminho:
        preferencia = 3
    elif "/saves" in caminho or "saved games" in caminho:
        preferencia = 2
    elif "/remote" in caminho:
        preferencia = 1
    profundidade = candidato.caminho_remoto.count("/")
    return (iguais, preferencia, profundidade, -len(candidato.arquivos))


def localizar_save_android(
    adb: ADB | None,
    jogo_android: JogoAndroid,
    titulo_pc: str,
    nomes_save_pc: list[str],
) -> ResultadoSaveAndroid:
    """Acha a pasta do save no Android pelo arquivo igual ao do PC."""
    if adb is None or not adb.conectado:
        return ResultadoSaveAndroid(
            None,
            "Android não conectado pelo ADB (cabo ou Wi-Fi).",
            ("Android não conectado; nada procurado.",),
        )
    log: list[str] = []
    bases = pastas_base(adb, jogo_android, titulo_pc)
    if bases:
        log.append(
            "pastas base procuradas: " + ", ".join(bases)
        )
    else:
        log.append(
            "nenhuma pasta base com nome/sigla/diminutivo do jogo "
            f"({titulo_pc}) em /sdcard, Download, Documents, Games, "
            "Android/data e Android/obb"
            + (
                f", nem Android/data/{jogo_android.pacote}"
                if jogo_android.pacote
                else ""
            )
        )
        return ResultadoSaveAndroid(
            None,
            "Nenhuma pasta com nome ou sigla do jogo no Android.",
            tuple(log),
        )
    # Nome conhecido do jogo (SSSS-SAVEDATA0) entra mesmo sem o
    # nome do save do PC.
    nomes_procurados = list(nomes_save_pc)
    for apelido in apelidos_de(titulo_pc):
        for conhecido in ARQUIVOS_CONHECIDOS_POR_APELIDO.get(
            apelido, ()
        ):
            if conhecido not in nomes_procurados:
                nomes_procurados.insert(0, conhecido)
    if nomes_procurados:
        log.append(
            "arquivos procurados dentro das pastas base: "
            + ", ".join(nomes_procurados[:8])
        )

    candidatos: dict[str, SaveAndroid] = {}

    def considerar(pasta: str, base: str, motivo: str) -> None:
        if pasta in candidatos or _eh_copia_nossa(pasta):
            return
        candidato = _candidato_valido(adb, pasta, nomes_save_pc)
        if candidato is not None:
            candidatos[pasta] = SaveAndroid(
                caminho_remoto=candidato.caminho_remoto,
                arquivos=candidato.arquivos,
                pasta_base=base,
                motivo=motivo,
            )

    # Filtro principal: arquivo com o mesmo nome do save do PC,
    # procurado dentro das pastas brutas do jogo.
    for base in bases:
        for nome in nomes_procurados[:8]:
            saida = adb.shell(
                f"find {shlex.quote(base)} -maxdepth 8 -type f "
                f"-iname {shlex.quote(nome)} 2>/dev/null | head -n 10"
            )
            for linha in saida.splitlines():
                caminho = linha.strip()
                if "/" in caminho and not _eh_copia_nossa(caminho):
                    considerar(
                        caminho.rsplit("/", 1)[0],
                        base,
                        f"arquivo {nome} igual ao save do PC",
                    )

    # Subpastas conhecidas dentro da pasta base e de
    # Android/data/<pacote>/files, mesmo sem nome do PC:
    # files/SteamCloud, files/steam/remote, files/saves...
    for base in bases:
        for sub in SUBPASTAS_SAVE_ANDROID:
            caminho = f"{base}/{sub}"
            if _existe_pasta(adb, caminho):
                considerar(
                    caminho, base, f"subpasta {sub} da pasta do jogo"
                )
                # Saved Games/<Jogo> dentro da subpasta.
                for nome in _listar_nomes(adb, caminho):
                    if _existe_pasta(
                        adb, f"{caminho}/{nome}"
                    ) and _pasta_base_bate(
                        nome, titulo_pc, jogo_android.pacote
                    ):
                        considerar(
                            f"{caminho}/{nome}",
                            base,
                            f"subpasta {sub}/{nome} da pasta do jogo",
                        )

    # Arquivo com cara de savedata, mesmo com nome desconhecido.
    if not candidatos:
        for base in bases:
            saida = adb.shell(
                f"find {shlex.quote(base)} -maxdepth 8 -type f "
                "-iname '*savedata*' 2>/dev/null | head -n 10"
            )
            for linha in saida.splitlines():
                caminho = linha.strip()
                if "/" in caminho and not _eh_copia_nossa(caminho):
                    considerar(
                        caminho.rsplit("/", 1)[0],
                        base,
                        "arquivo *savedata* na pasta do jogo",
                    )

    # Reserva: subpasta com nome de save dentro da pasta base.
    if not candidatos:
        for base in bases:
            saida = adb.shell(
                f"find {shlex.quote(base)} -maxdepth 5 -type d "
                "\\( -iname '*save*' -o -iname '*saved*' "
                "-o -iname 'steamcloud' -o -iname 'remote' \\) "
                "2>/dev/null | head -n 30"
            )
            for linha in saida.splitlines():
                pasta = linha.strip()
                if pasta:
                    considerar(
                        pasta, base, "subpasta com nome de save no Android"
                    )

    for candidato in candidatos.values():
        log.append(
            f"  achei candidato {candidato.caminho_remoto} "
            f"({candidato.motivo}, {len(candidato.arquivos)} "
            "arquivo(s) de save)"
        )
    if not candidatos:
        log.append(
            "  nenhum arquivo de save acessível nas pastas base "
            "(pode estar fechado dentro do app)"
        )
        return ResultadoSaveAndroid(
            None,
            "Pasta do jogo encontrada, mas nenhum arquivo de save "
            "acessível nela (pode estar fechado dentro do app).",
            tuple(log),
        )

    ordenados = sorted(
        candidatos.values(),
        key=lambda candidato: _pontos(candidato, nomes_save_pc),
        reverse=True,
    )
    melhor = ordenados[0]
    if len(ordenados) > 1 and _pontos(
        ordenados[1], nomes_save_pc
    ) == _pontos(melhor, nomes_save_pc):
        log.append(
            "  empate entre pastas igualmente prováveis; "
            "não vou adivinhar"
        )
        return ResultadoSaveAndroid(
            None,
            "Duas pastas de save igualmente prováveis no Android; "
            "não vou adivinhar.",
            tuple(log),
        )
    log.append(f"  save no Android: {melhor.caminho_remoto}")
    return ResultadoSaveAndroid(
        melhor,
        f"Save no Android: {melhor.caminho_remoto} "
        f"({len(melhor.arquivos)} arquivo(s), {melhor.motivo}).",
        tuple(log),
    )
