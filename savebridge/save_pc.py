"""Parte 2 — localização do save no PC.

Ordem: Steam userdata, Documents/Saved Games, Documents/My Games,
AppData Local/Roaming/LocalLow (pasta da editora, nome colado e
sigla/diminutivo, descendo até 4 níveis até a subpasta de save) e
subpasta de save dentro da pasta do jogo
(``D:\\Games\\<Jogo>\\savedata`` etc., para jogo que só existe como
pasta). Só conta pasta com arquivo de save de verdade. A raiz da
pasta do jogo nunca é o save (a troca apaga o conteúdo do destino).
Pasta repetida no fim (``Hades/Hades``) nunca é o save.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .jogos import (
    JogoPC,
    apelidos_de,
    encontrar_raizes_steam,
    limpar_nome,
    normalizar,
    siglas,
)

EXTENSOES_SAVE = {
    ".bin",
    ".dat",
    ".db",
    ".json",
    ".profile",
    ".save",
    ".sav",
    ".slot",
    ".sjson",
    ".srm",
    ".sqlite",
    ".state",
    ".sstate",
    ".xml",
}
EXTENSOES_BLOQUEADAS = {
    ".cache",
    ".cfg",
    ".dll",
    ".dxvk-cache",
    ".ini",
    ".log",
    ".so",
    ".tmp",
    ".vkpc",
}
NOMES_BLOQUEADOS = {"pipelines.bin", "shader_cache.bin", ".nomedia"}
PASTAS_SAVE = {"remote", "save", "saved games", "savedata", "savegames", "saves", "steamcloud"}
# Editoras que guardam o save em AppData/<Editora>/<Jogo>/...:
# BANDAI NAMCO Entertainment/DRAGON BALL FighterZ/...,
# BandaiNamco/Saint Seiya Soldiers' Soul/...,
# Arc System Works/DBFZ/...
EDITORAS_CONHECIDAS = {
    "arc system works",
    "arcsystemworks",
    "bandai namco",
    "bandai namco entertainment",
    "bandai namco entertainment inc",
    "bandainamco",
    "bandainamcoentertainment",
}
# Arquivo de save conhecido pelo nome, mesmo sem extensão comum.
ARQUIVOS_SAVE_CONHECIDOS = {"ssss-savedata0"}


@dataclass(frozen=True)
class SavePC:
    caminho: Path
    arquivos: tuple[str, ...]
    confianca: float
    motivo: str

    @property
    def nomes_arquivos(self) -> list[str]:
        """Nomes para procurar no Android, os mais típicos primeiro."""
        prioridade = {".sav": 0, ".save": 1, ".bin": 2, ".sjson": 3, ".dat": 4}
        nomes = {Path(arquivo).name for arquivo in self.arquivos}
        return sorted(
            nomes,
            key=lambda nome: (
                prioridade.get(Path(nome).suffix.lower(), 9),
                nome.lower(),
            ),
        )


@dataclass(frozen=True)
class ResultadoSavePC:
    save: SavePC | None
    # Onde procurou e o que achou, para o log quando não localizar.
    log: tuple[str, ...] = ()


def _nome_bloqueado(nome: str) -> bool:
    minusculo = nome.lower()
    return (
        minusculo in NOMES_BLOQUEADOS
        or minusculo.endswith("_cache.bin")
        or ".savebridge-" in minusculo
        or Path(minusculo).suffix in EXTENSOES_BLOQUEADAS
    )


def arquivo_de_save(caminho: str | Path) -> bool:
    """Diz se um nome/caminho relativo tem cara de arquivo de save."""
    path = Path(str(caminho).replace("\\", "/"))
    nome = path.name
    minusculo = nome.lower()
    if _nome_bloqueado(nome):
        return False
    if minusculo in ARQUIVOS_SAVE_CONHECIDOS:
        return True
    # Profile1.sav.bak continua sendo do conjunto do save.
    base = minusculo[:-4] if minusculo.endswith(".bak") else minusculo
    if Path(base).suffix in EXTENSOES_SAVE:
        return True
    if any(
        trecho in base
        for trecho in ("savedata", "savegame", "save_data", "save-game")
    ):
        return True
    if base.startswith(
        ("activeprofile", "persistent", "profile", "save", "slot")
    ):
        return True
    pastas = {normalizar(parte) for parte in path.parts[:-1]}
    if pastas & PASTAS_SAVE:
        return True
    return False


def listar_arquivos_save(
    raiz: Path, *, recursivo: bool = True
) -> list[Path]:
    """Arquivos de save da pasta, sem cache/config/log nem cópias nossas."""
    if not raiz.is_dir():
        return []
    raiz_eh_pasta_save = normalizar(raiz.name) in PASTAS_SAVE
    encontrados: list[Path] = []
    itens = raiz.rglob("*") if recursivo else raiz.iterdir()
    for item in itens:
        if not item.is_file():
            continue
        relativo = item.relative_to(raiz)
        if any(".savebridge-" in parte.lower() for parte in relativo.parts):
            continue
        # Backup dentro da pasta de save nunca é save.
        if any(
            re.fullmatch(r"backup-\d{8}-\d{6}(-\d+)?", parte)
            for parte in relativo.parts[:-1]
        ):
            continue
        # Não desce na pasta repetida: Hades/Hades é sujeira antiga.
        if (
            len(relativo.parts) > 1
            and relativo.parts[0].lower() == raiz.name.lower()
        ):
            continue
        if arquivo_de_save(relativo) or (
            raiz_eh_pasta_save and not _nome_bloqueado(item.name)
        ):
            encontrados.append(item)
    return sorted(encontrados)


def _variantes_nome(nome: str) -> list[str]:
    """Formas da pasta do jogo: nome, colado, sigla e diminutivo.

    DRAGON BALL FighterZ também aparece como DBFZ e Saint Seiya
    Soldiers' Soul como SSSS, no AppData e no Android.
    """
    limpo = limpar_nome(nome)
    variantes = {
        nome.strip(),
        limpo,
        limpo.title(),
        limpo.replace(" ", ""),
        limpo.replace(" ", "_"),
        limpo.replace(" ", "-"),
        re.sub(r"[^A-Za-z0-9]+", "", nome),
    }
    for forma in siglas(nome) | apelidos_de(nome):
        variantes.add(forma)
        variantes.add(forma.upper())
    return sorted((v for v in variantes if v), key=len, reverse=True)


def _nome_bate_jogo(nome_pasta: str, jogo: JogoPC) -> bool:
    """Pasta é do jogo: nome limpo, colado, sigla ou diminutivo."""
    compacto_pasta = limpar_nome(nome_pasta).replace(" ", "")
    if not compacto_pasta:
        return False
    if compacto_pasta in apelidos_de(jogo.nome):
        return True
    compacto_titulo = limpar_nome(jogo.nome).replace(" ", "")
    return compacto_pasta in {
        compacto_titulo,
        f"{compacto_titulo}savegamesteam",
    } or bool(
        re.fullmatch(rf"{re.escape(compacto_titulo)}-\d+", nome_pasta.lower())
    )


def _pasta_repetida(caminho: Path) -> bool:
    return caminho.name.lower() == caminho.parent.name.lower()


def localizar_save_pc(
    jogo: JogoPC,
    *,
    raizes_steam: list[Path] | None = None,
    documentos: Path | None = None,
    appdata_local: Path | None = None,
    appdata_roaming: Path | None = None,
    appdata_locallow: Path | None = None,
) -> SavePC | None:
    """Melhor pasta de save do jogo no PC, ou None se não houver certeza."""
    return localizar_save_pc_detalhado(
        jogo,
        raizes_steam=raizes_steam,
        documentos=documentos,
        appdata_local=appdata_local,
        appdata_roaming=appdata_roaming,
        appdata_locallow=appdata_locallow,
    ).save


def localizar_save_pc_detalhado(
    jogo: JogoPC,
    *,
    raizes_steam: list[Path] | None = None,
    documentos: Path | None = None,
    appdata_local: Path | None = None,
    appdata_roaming: Path | None = None,
    appdata_locallow: Path | None = None,
) -> ResultadoSavePC:
    """Como localizar_save_pc, com log de onde procurou/o que achou."""
    documentos = documentos or (Path.home() / "Documents")
    appdata_local = appdata_local or Path(
        os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
    )
    appdata_roaming = appdata_roaming or Path(
        os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")
    )
    # LocalLow fica ao lado do Local (C:\Users\<user>\AppData\LocalLow)
    # e não tem variável de ambiente própria.
    appdata_locallow = appdata_locallow or (
        appdata_local.parent / "LocalLow"
    )
    log: list[str] = []
    raizes = raizes_steam if raizes_steam is not None else encontrar_raizes_steam()

    candidatos: dict[Path, SavePC] = {}

    def adicionar(
        caminho: Path,
        confianca: float,
        motivo: str,
        *,
        recursivo: bool = True,
    ) -> None:
        if not caminho.is_dir() or _pasta_repetida(caminho):
            return
        arquivos = listar_arquivos_save(caminho, recursivo=recursivo)
        if not arquivos:
            return
        relativo = tuple(
            arquivo.relative_to(caminho).as_posix() for arquivo in arquivos
        )
        novo = SavePC(caminho, relativo, confianca, motivo)
        antigo = candidatos.get(caminho)
        if antigo is None or confianca > antigo.confianca:
            candidatos[caminho] = novo

    # 1) Steam userdata/<conta>/<appid>/remote
    if jogo.appid is not None:
        for raiz in raizes:
            userdata = raiz / "userdata"
            if not userdata.is_dir():
                continue
            for conta in userdata.iterdir():
                pasta_app = conta / str(jogo.appid)
                adicionar(
                    pasta_app / "remote",
                    0.98,
                    "Steam userdata/<conta>/<appid>/remote",
                )
                # Sem remote vale bem menos e só arquivos diretos.
                adicionar(
                    pasta_app,
                    0.55,
                    "Steam userdata sem pasta remote",
                    recursivo=False,
                )

    variantes = _variantes_nome(jogo.nome)
    nome_limpo = limpar_nome(jogo.nome)
    compacto = nome_limpo.replace(" ", "")

    def adicionar_pasta_jogo(
        pasta: Path, confianca: float, motivo: str
    ) -> None:
        """Pasta do jogo achada: estreita para a subpasta de save.

        Desce até 4 níveis procurando savedata/savegames/remote/
        saves/SteamCloud e a pasta do arquivo conhecido
        (SSSS-SAVEDATA0). A pasta do jogo inteira só entra como
        reserva, com confiança menor: sincronizar apaga o destino,
        então o destino tem que ser a pasta do save, não a do jogo.
        """
        visitadas = 0
        for raiz_atual, subpastas, arquivos in os.walk(pasta):
            atual = Path(raiz_atual)
            relativo = atual.relative_to(pasta)
            visitadas += 1
            if visitadas > 2000:
                subpastas[:] = []
                continue
            if len(relativo.parts) >= 4:
                subpastas[:] = []
            subpastas[:] = [
                nome_sub
                for nome_sub in subpastas
                if not nome_sub.lower().startswith("backup-")
                and ".savebridge-" not in nome_sub.lower()
                and normalizar(nome_sub) not in {"cache", "logs", "crash"}
            ]
            if atual != pasta and normalizar(atual.name) in PASTAS_SAVE:
                adicionar(
                    atual,
                    min(confianca + 0.03, 0.97),
                    f"{motivo} / subpasta {atual.name}",
                )
            if any(
                arquivo.lower() in ARQUIVOS_SAVE_CONHECIDOS
                for arquivo in arquivos
            ):
                adicionar(
                    atual,
                    min(confianca + 0.04, 0.97),
                    f"{motivo} / arquivo de save conhecido",
                )
        adicionar(pasta, confianca, motivo)

    def procurar_nas_bases(bases: list[tuple[Path, float, str]]) -> None:
        for base, confianca, motivo in bases:
            log.append(f"procurei em {base} ({motivo})")
            if not base.is_dir():
                log.append(f"  {base} não existe")
                continue
            for variante in variantes:
                if (base / variante).is_dir():
                    adicionar_pasta_jogo(
                        base / variante, confianca, motivo
                    )
            try:
                filhos = list(base.iterdir())
            except OSError:
                continue
            for filho in filhos:
                if not filho.is_dir():
                    continue
                nome_filho = limpar_nome(filho.name)
                compacto_filho = nome_filho.replace(" ", "")
                if _nome_bate_jogo(filho.name, jogo):
                    adicionar_pasta_jogo(
                        filho, confianca - 0.02, motivo
                    )
                elif compacto_filho == f"{compacto}savegamesteam":
                    adicionar(filho, 0.94, "padrão <Jogo>_SaveGame_Steam")
                elif re.fullmatch(
                    rf"{re.escape(compacto)}-\d+", filho.name.lower()
                ):
                    adicionar(filho, 0.96, "padrão Ren'Py <Jogo>-<número>")
                elif jogo.appid is not None and filho.name == str(jogo.appid):
                    adicionar_pasta_jogo(
                        filho, 0.85, "pasta com o AppID do jogo"
                    )
                elif (
                    nome_filho in EDITORAS_CONHECIDAS
                    or compacto_filho in EDITORAS_CONHECIDAS
                ):
                    # Editora/<Jogo>/...: desce até 4 níveis a partir
                    # da base procurando a pasta do jogo (nome,
                    # colado, sigla ou diminutivo).
                    log.append(
                        f"  pasta da editora {filho}: descendo "
                        "procurando o jogo"
                    )
                    for raiz_atual, subpastas, _arquivos in os.walk(filho):
                        atual = Path(raiz_atual)
                        relativo = atual.relative_to(base)
                        if len(relativo.parts) >= 4:
                            subpastas[:] = []
                        for nome_sub in list(subpastas):
                            caminho = atual / nome_sub
                            if _nome_bate_jogo(nome_sub, jogo):
                                adicionar_pasta_jogo(
                                    caminho,
                                    confianca - 0.02,
                                    f"{motivo} (pasta da editora "
                                    f"{filho.name})",
                                )
                                subpastas.remove(nome_sub)
                else:
                    # Editora desconhecida/<Jogo>: um nível abaixo.
                    try:
                        netos = list(filho.iterdir())
                    except OSError:
                        continue
                    for neto in netos:
                        if neto.is_dir() and _nome_bate_jogo(
                            neto.name, jogo
                        ):
                            adicionar_pasta_jogo(
                                neto,
                                confianca - 0.04,
                                f"{motivo} (pasta da editora)",
                            )

    # 2) Documentos: onde o usuário vê os saves de fácil acesso.
    procurar_nas_bases(
        [
            (documentos / "Saved Games", 0.95, "Documents/Saved Games"),
            (documentos / "My Games", 0.93, "Documents/My Games"),
        ]
    )
    # 3) AppData Local/Roaming/LocalLow, com pasta da editora,
    # nome colado e sigla/diminutivo (DBFZ, SSSS).
    procurar_nas_bases(
        [
            (appdata_local, 0.90, "AppData/Local"),
            (appdata_roaming, 0.90, "AppData/Roaming"),
            (appdata_locallow, 0.90, "AppData/LocalLow"),
            (appdata_roaming / "RenPy", 0.96, "AppData/Roaming/RenPy"),
        ]
    )

    # 4) Dentro da pasta do jogo: subpasta com nome de save
    # (savedata, saves, SteamCloud, remote...), até 4 níveis. A
    # raiz do jogo nunca entra: sincronizar apaga o destino.
    if jogo.pasta_instalacao is not None and jogo.pasta_instalacao.is_dir():
        for raiz_atual, subpastas, _arquivos in os.walk(
            jogo.pasta_instalacao
        ):
            atual = Path(raiz_atual)
            relativo_atual = atual.relative_to(jogo.pasta_instalacao)
            if len(relativo_atual.parts) >= 4:
                subpastas[:] = []  # não desce além de 4 níveis
            for nome_sub in list(subpastas):
                caminho = atual / nome_sub
                relativo = caminho.relative_to(jogo.pasta_instalacao)
                if any(
                    parte.lower().startswith("backup-")
                    or ".savebridge-" in parte.lower()
                    for parte in relativo.parts
                ):
                    continue
                if normalizar(caminho.name) in PASTAS_SAVE:
                    adicionar(
                        caminho, 0.92,
                        "subpasta de save dentro da pasta do jogo",
                    )

    for candidato in sorted(
        candidatos.values(), key=lambda item: -item.confianca
    ):
        log.append(
            f"  achei candidato {candidato.caminho} "
            f"({candidato.motivo}, {len(candidato.arquivos)} "
            "arquivo(s) de save)"
        )
    if not candidatos:
        log.append(
            "  nenhum candidato com arquivo de save nessas pastas"
        )
        return ResultadoSavePC(None, tuple(log))
    ordenados = sorted(
        candidatos.values(),
        key=lambda item: (-item.confianca, str(item.caminho).lower()),
    )
    melhor = ordenados[0]
    # Empate de confiança entre pastas diferentes: não adivinha.
    if (
        len(ordenados) > 1
        and abs(ordenados[1].confianca - melhor.confianca) < 0.001
        and ordenados[1].caminho != melhor.caminho
    ):
        log.append(
            "  empate entre pastas igualmente prováveis; "
            "não vou adivinhar"
        )
        return ResultadoSavePC(None, tuple(log))
    log.append(f"  save do PC: {melhor.caminho} ({melhor.motivo})")
    return ResultadoSavePC(melhor, tuple(log))
