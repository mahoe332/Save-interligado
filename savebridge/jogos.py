"""Parte 1 — verificar os jogos no Android e no PC.

A pesquisa se baseia nas PASTAS de jogos dos dois lados:

- PC: subpastas de ``D:\\SteamLibrary\\steamapps\\common``,
  ``D:\\Games`` e ``C:\\Program Files (x86)\\Steam\\steamapps\\common``
  (mais as bibliotecas Steam conhecidas), somadas aos jogos dos
  ``appmanifest_*.acf`` locais (que trazem o AppID). Sem login.
- Android: pastas em ``/sdcard``, ``Download``, ``Documents`` e
  ``Games``, mais os pacotes de jogo/recompilado (categoria do
  Android, ``com.shadow.*``, ``*nativo``, ``*.port``). App comum
  (banco, manga, rede social) não entra na lista nem no log.

Jogo presente nos dois lados casa pelo nome de pasta limpo/sigla,
sem enfeite, e segue para localizar o save e sincronizar. Jogo só
num lado aparece como só-PC ou só-Android e é pulado.
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .adb import ClienteADB, ErroADB

_APPIDS_IGNORADOS = {228980, 431960, 993090}
_ENFEITES = {
    "android",
    "mobile",
    "nativo",
    "native",
    "pc",
    "port",
    "remastered",
    "remaster",
}
_PALAVRAS_EDICAO = {
    "complete",
    "definitive",
    "deluxe",
    "edition",
    "enhanced",
    "game",
    "goty",
    "of",
    "the",
    "year",
}


# Pastas onde o usuário guarda os jogos no PC (pedido dele). A
# pesquisa lista as subpastas daqui, além das bibliotecas Steam.
PASTAS_JOGOS_PC = (
    Path(r"D:\SteamLibrary\steamapps\common"),
    Path(r"D:\Games"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common"),
)
# Subpastas dessas raízes que não são jogo.
_PASTAS_PC_NAO_JOGO = {
    "steamworks shared",
    "steamworks common redistributables",
    "common",
    "steamapps",
    "downloading",
    "temp",
    "shadercache",
    "workshop",
}


@dataclass(frozen=True)
class JogoPC:
    appid: int | None
    nome: str
    biblioteca: Path
    pasta_instalacao: Path | None = None


@dataclass(frozen=True)
class JogoAndroid:
    pacote: str
    nome: str
    # Por que isto conta como jogo (categoria, recompilado, pasta).
    motivo: str = ""
    # Pasta do jogo no Android, quando achada na varredura. Jogo que
    # só existe como pasta (sem pacote) tem pacote vazio.
    pasta_base: str = ""


@dataclass(frozen=True)
class ResultadoAppsAndroid:
    apps: tuple[JogoAndroid, ...]
    motivo: str


@dataclass(frozen=True)
class ResultadoJogosAndroid:
    jogos: tuple[JogoAndroid, ...]
    total_apps: int
    motivo: str
    # Apps que não pareceram jogo. Não vão para a lista nem para o
    # log; ficam só para o casamento com a Steam poder promover um
    # jogo que a varredura não reconheceu (ex.: port Ren'Py sem
    # categoria de jogo).
    restantes: tuple[JogoAndroid, ...] = ()


@dataclass(frozen=True)
class ParJogos:
    pc: JogoPC
    android: JogoAndroid
    confianca: float
    motivo: str


def normalizar(texto: str) -> str:
    """Minúsculas, sem acento e só com letras/números/espaço."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = texto.lower().replace("™", " ").replace("®", " ")
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def limpar_nome(nome: str) -> str:
    """Tira enfeite de port: 'Hades (PC nativo)' vira 'hades'."""
    sem_parenteses = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", nome or "")
    tokens = [
        token
        for token in normalizar(sem_parenteses).split()
        if token not in _ENFEITES
    ]
    return " ".join(tokens)


def _tokens(texto: str) -> tuple[str, ...]:
    return tuple(limpar_nome(texto).split())


def _compacto(texto: str) -> str:
    return limpar_nome(texto).replace(" ", "")


# Diminutivos/siglas conhecidos dos jogos dele: apelido -> título
# completo (compacto). Vale nos dois sentidos: pasta DBFZ no
# Android casa com DRAGON BALL FighterZ no PC e vice-versa.
APELIDOS = {
    "dbfz": "dragonballfighterz",
    "ssss": "saintseiyasoldierssoul",
    "saintseiyassss": "saintseiyasoldierssoul",
    "narutostorm4": "narutoshippudenultimateninjastorm4",
    "storm4": "narutoshippudenultimateninjastorm4",
    "hadespc": "hades",
    "slaytheprincess": "slaytheprincessthepristinecut",
}
# Palavras que não distinguem jogo: fora da aproximação por tokens.
_TOKENS_GENERICOS = _PALAVRAS_EDICAO | {
    "and", "de", "do", "da", "e", "em", "for", "in", "no", "na",
    "on", "to", "a", "an", "vs", "x",
}
# Numerais de sequência: título com número só casa com o mesmo.
_NUMERAIS = {"1","2","3","4","5","6","7","8","9","10",
             "i","ii","iii","iv","v","vi","vii","viii","ix","x"}


def _numeros(tokens) -> set[str]:
    return {t for t in tokens if t.isdigit() or t in _NUMERAIS}


def apelidos_de(nome: str) -> set[str]:
    """Formas compactas equivalentes: nome, sigla e diminutivo."""
    compacto = _compacto(nome)
    formas = {compacto} | siglas(nome)
    if compacto in APELIDOS:
        formas.add(APELIDOS[compacto])
    for apelido, completo in APELIDOS.items():
        if completo == compacto:
            formas.add(apelido)
    return {f for f in formas if f}


def siglas(titulo: str) -> set[str]:
    """Siglas prováveis: DBFZ para Dragon Ball FighterZ, SSSS etc."""
    tokens = [t for t in _tokens(titulo) if t not in _PALAVRAS_EDICAO]
    if len(tokens) < 2:
        return set()
    resultado = {"".join(t[0] for t in tokens)}
    ultimo = tokens[-1]
    if len(ultimo) >= 2:
        resultado.add("".join(t[0] for t in tokens[:-1]) + ultimo[0] + ultimo[-1])
    return resultado


def _desescapar_vdf(valor: str) -> str:
    return valor.replace("\\\\", "\\").replace('\\"', '"')


def _valores_vdf(texto: str, chave: str) -> list[str]:
    padrao = rf'"{re.escape(chave)}"\s+"([^"]*)"'
    return [_desescapar_vdf(v) for v in re.findall(padrao, texto, re.I)]


def encontrar_raizes_steam() -> list[Path]:
    """Procura a Steam no registro do Windows e nos caminhos comuns."""
    raizes: list[Path] = []

    def adicionar(caminho: str | Path | None) -> None:
        if not caminho:
            return
        path = Path(caminho)
        if path.is_dir() and path not in raizes:
            raizes.append(path)

    if os.name == "nt":
        try:
            import winreg

            for chave in (
                r"SOFTWARE\WOW6432Node\Valve\Steam",
                r"SOFTWARE\Valve\Steam",
            ):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, chave) as reg:
                        adicionar(winreg.QueryValueEx(reg, "InstallPath")[0])
                except OSError:
                    pass
        except ImportError:
            pass
        adicionar(r"C:\Program Files (x86)\Steam")
        adicionar(r"C:\Program Files\Steam")
    adicionar(Path.home() / ".steam" / "steam")
    adicionar(Path.home() / ".local" / "share" / "Steam")
    return raizes


def bibliotecas_steam(raiz: Path) -> list[Path]:
    """Bibliotecas declaradas em steamapps/libraryfolders.vdf."""
    bibliotecas: list[Path] = []

    def adicionar(caminho: Path) -> None:
        if caminho.is_dir() and caminho not in bibliotecas:
            bibliotecas.append(caminho)

    adicionar(raiz)
    arquivo = raiz / "steamapps" / "libraryfolders.vdf"
    if arquivo.is_file():
        texto = arquivo.read_text(encoding="utf-8", errors="replace")
        for caminho in _valores_vdf(texto, "path"):
            adicionar(Path(caminho))
    return bibliotecas


def _jogos_dos_manifestos(raizes: list[Path]) -> list[JogoPC]:
    """Jogos instalados segundo os appmanifest_*.acf locais."""
    encontrados: dict[int, JogoPC] = {}
    for raiz in raizes:
        for biblioteca in bibliotecas_steam(raiz):
            steamapps = biblioteca / "steamapps"
            if not steamapps.is_dir():
                continue
            for manifesto in sorted(steamapps.glob("appmanifest_*.acf")):
                texto = manifesto.read_text(
                    encoding="utf-8", errors="replace"
                )
                appids = _valores_vdf(texto, "appid")
                nomes = _valores_vdf(texto, "name")
                pastas = _valores_vdf(texto, "installdir")
                if not appids or not nomes:
                    continue
                try:
                    appid = int(appids[0])
                except ValueError:
                    continue
                if appid in _APPIDS_IGNORADOS or appid in encontrados:
                    continue
                instalacao = None
                if pastas:
                    candidato = steamapps / "common" / pastas[0]
                    instalacao = candidato if candidato.is_dir() else None
                encontrados[appid] = JogoPC(
                    appid=appid,
                    nome=nomes[0].strip(),
                    biblioteca=biblioteca,
                    pasta_instalacao=instalacao,
                )
    return list(encontrados.values())


def pastas_jogos_pc(
    raizes_pastas: list[Path] | tuple[Path, ...] | None = None,
    raizes_steam: list[Path] | None = None,
) -> list[JogoPC]:
    """Um jogo por subpasta das pastas de jogos do PC.

    Varre ``D:\\SteamLibrary\\steamapps\\common``, ``D:\\Games`` e
    ``C:\\Program Files (x86)\\Steam\\steamapps\\common`` (mais o
    ``steamapps/common`` das bibliotecas Steam conhecidas). É assim
    que jogo fora da Steam ou sem manifesto também é reconhecido:
    se a pasta está lá, o jogo existe no PC.
    """
    raizes: list[Path] = list(
        PASTAS_JOGOS_PC if raizes_pastas is None else raizes_pastas
    )
    for raiz in (
        encontrar_raizes_steam() if raizes_steam is None else raizes_steam
    ):
        for biblioteca in bibliotecas_steam(raiz):
            comum = biblioteca / "steamapps" / "common"
            if comum not in raizes:
                raizes.append(comum)

    encontrados: dict[str, JogoPC] = {}
    for raiz in raizes:
        if not raiz.is_dir():
            continue
        try:
            filhos = sorted(raiz.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for filho in filhos:
            if not filho.is_dir() or filho.name.startswith("."):
                continue
            limpo = limpar_nome(filho.name)
            if not limpo or limpo in _PASTAS_PC_NAO_JOGO:
                continue
            # Mesmo jogo em duas raízes: fica a primeira (ordem das
            # pastas do usuário), sem duplicar na lista.
            encontrados.setdefault(
                limpo,
                JogoPC(
                    appid=None,
                    nome=filho.name,
                    biblioteca=raiz,
                    pasta_instalacao=filho,
                ),
            )
    return list(encontrados.values())


def jogos_pc(
    raizes: list[Path] | None = None,
    raizes_pastas: list[Path] | tuple[Path, ...] | None = None,
) -> list[JogoPC]:
    """Jogos do PC: manifestos da Steam + pastas de jogos.

    O manifesto vence quando é o mesmo jogo (traz o AppID, que
    localiza o save em ``userdata``); a pasta entra para o jogo que
    só existe como pasta (``D:\\Games``, recompilado, sem manifesto).
    """
    raizes_steam = encontrar_raizes_steam() if raizes is None else raizes
    por_nome: dict[str, JogoPC] = {}
    for jogo in _jogos_dos_manifestos(raizes_steam):
        por_nome[limpar_nome(jogo.nome)] = jogo
        if jogo.pasta_instalacao is not None:
            # installdir pode diferir do título (ex.: pasta "Hades"
            # para o título "Hades"): a pasta dele não duplica.
            por_nome.setdefault(
                limpar_nome(jogo.pasta_instalacao.name), jogo
            )
    for jogo in pastas_jogos_pc(raizes_pastas, raizes_steam):
        por_nome.setdefault(limpar_nome(jogo.nome), jogo)
    # Um manifesto pode estar registrado por título e por pasta:
    # devolve cada jogo uma vez só.
    unicos: dict[tuple, JogoPC] = {}
    for jogo in por_nome.values():
        unicos[(jogo.appid, limpar_nome(jogo.nome))] = jogo
    return sorted(unicos.values(), key=lambda jogo: jogo.nome.lower())


def _info_via_dumpsys(adb: ClienteADB) -> dict[str, dict]:
    """Nome e categoria de jogo de um dumpsys único, quando houver.

    A categoria nem sempre aparece (varia com a versão do Android):
    aceita ``category=0``/``category=game`` (CATEGORY_GAME) e a flag
    ``IS_GAME`` do manifesto. Sem isso, o filtro usa o pacote/pasta.
    """
    try:
        texto = adb.shell("dumpsys package packages", timeout=60)
    except ErroADB:
        return {}
    info: dict[str, dict] = {}
    pacote_atual: str | None = None
    for linha in texto.splitlines():
        pacote = re.search(r"Package \[([^\]]+)\]", linha)
        if pacote:
            pacote_atual = pacote.group(1)
            info.setdefault(pacote_atual, {})
            continue
        if not pacote_atual:
            continue
        rotulo = re.search(r"applicationLabel=(.+)$", linha.strip())
        if rotulo:
            nome = rotulo.group(1).strip().strip("'\"")
            if nome and not nome.startswith("@"):
                info[pacote_atual]["nome"] = nome
        categoria = re.search(
            r"\b(?:app)?[Cc]ategory\s*=\s*(\S+)", linha
        )
        if categoria and categoria.group(1).strip(",]").lower() in {
            "0",
            "game",
            "category_game",
        }:
            info[pacote_atual]["jogo"] = True
        if re.search(r"\bIS_GAME\b", linha):
            info[pacote_atual]["jogo"] = True
    return info


def _nomes_via_dumpsys(adb: ClienteADB) -> dict[str, str]:
    return {
        pacote: dados["nome"]
        for pacote, dados in _info_via_dumpsys(adb).items()
        if dados.get("nome")
    }


def _listar_pacotes(adb: ClienteADB) -> list[str]:
    texto = adb.shell("pm list packages -3")
    pacotes = []
    for linha in texto.splitlines():
        linha = linha.strip()
        if linha.startswith("package:"):
            pacotes.append(linha.removeprefix("package:").strip())
    return sorted(set(pacotes))


def apps_android(
    adb: ClienteADB | None,
    nomes_companion: Mapping[str, str] | None = None,
) -> ResultadoAppsAndroid:
    """Apps de terceiros do Android; lista vazia com motivo sem ADB."""
    if adb is None or not adb.conectado:
        return ResultadoAppsAndroid(
            apps=(),
            motivo="Android não conectado pelo ADB (cabo ou Wi-Fi).",
        )
    try:
        pacotes = _listar_pacotes(adb)
    except ErroADB as exc:
        return ResultadoAppsAndroid(apps=(), motivo=str(exc))
    nomes = dict(nomes_companion or {})
    if not nomes:
        nomes = _nomes_via_dumpsys(adb)
    apps = tuple(
        JogoAndroid(pacote=pacote, nome=nomes.get(pacote, pacote))
        for pacote in pacotes
    )
    return ResultadoAppsAndroid(
        apps=apps,
        motivo=f"{len(apps)} app(s) de terceiros no Android.",
    )


# Lançadores/lojas de recompilados não são o jogo.
_SEGMENTOS_NAO_JOGO = {"hub", "launcher", "portal", "store", "loja"}
# Editoras de jogo conhecidas, para nativo sem categoria legível.
_EDITORAS_JOGO = {"playdigious", "supercell", "niantic", "hoyoverse"}


def eh_pacote_de_jogo(pacote: str, nome: str = "") -> str | None:
    """Motivo se o pacote tem cara de jogo/recompilado, senão None."""
    pacote = (pacote or "").lower()
    segmentos = [s for s in pacote.split(".") if s]
    if not segmentos or segmentos[-1] in _SEGMENTOS_NAO_JOGO:
        return None
    if pacote.startswith("com.shadow."):
        return "recompilado (com.shadow.*)"
    if any(
        (s.endswith(("nativo", "native")) and len(s) > 6) or s == "port"
        for s in segmentos
    ):
        return "recompilado/port pelo nome do pacote"
    if "pc nativo" in normalizar(nome) or "(pc" in (nome or "").lower():
        return "recompilado pelo nome do app"
    if _EDITORAS_JOGO & set(segmentos):
        return "editora de jogos"
    if any(s in {"game", "games", "gaming"} for s in segmentos):
        return "pacote de jogo"
    return None


_RAIZES_PASTAS_JOGO = ("/sdcard", "/sdcard/Download", "/sdcard/Documents",
                       "/sdcard/Games")
_PASTAS_COMUNS = {
    "alarms", "android", "audiobooks", "backup", "backups", "bluetooth",
    "cache", "dcim", "documents", "download", "downloads", "lost dir",
    "media", "movies", "music", "notifications", "obb", "pictures",
    "podcasts", "recordings", "ringtones", "saved games", "screenshots",
    "system volume information", "telegram", "whatsapp",
}
_MARCADORES_SAVE = ("saved games", "steamcloud", "savedata", "savegames")


def _pastas_de_jogo(adb: ClienteADB) -> list[JogoAndroid]:
    """Pastas com cara de jogo recompilado nas raízes superficiais.

    Conta como pasta de jogo: nome de recompilado (``Hades_PC``) ou
    pasta que contém estrutura de save de PC (``Saved Games``,
    ``SteamCloud``, ``savedata``) logo abaixo dela. Pasta comum do
    aparelho (DCIM, WhatsApp, manga) não entra.
    """
    import shlex

    encontradas: dict[str, JogoAndroid] = {}

    def adicionar(caminho: str, nome: str) -> None:
        limpo = limpar_nome(nome)
        if not limpo or limpo in _PASTAS_COMUNS or nome.startswith("."):
            return
        if ".savebridge-" in caminho.lower():
            return
        encontradas.setdefault(
            caminho,
            JogoAndroid(
                pacote="",
                nome=nome,
                motivo="pasta de jogo no Android",
                pasta_base=caminho,
            ),
        )

    for raiz in _RAIZES_PASTAS_JOGO:
        try:
            saida = adb.shell(f"ls -1 {shlex.quote(raiz)} 2>/dev/null")
        except ErroADB:
            continue
        for nome in (linha.strip() for linha in saida.splitlines()):
            if nome and re.search(r"(_pc|pc nativo|nativo)$",
                                  normalizar(nome).replace(" ", "_")):
                adicionar(f"{raiz}/{nome}", nome)
        # Estrutura de save de PC dentro da pasta do jogo:
        # Download/Hades_PC/user/Documents/Saved Games,
        # /sdcard/NARUTO STORM 4/savedata, .../files/SteamCloud.
        condicoes = " -o ".join(
            f"-iname {shlex.quote(marcador)}"
            for marcador in _MARCADORES_SAVE
        )
        try:
            saida = adb.shell(
                f"find {shlex.quote(raiz)} -maxdepth 4 -type d "
                f"\\( {condicoes} \\) 2>/dev/null | head -n 100"
            )
        except ErroADB:
            continue
        prefixo = raiz.rstrip("/") + "/"
        for linha in saida.splitlines():
            caminho = linha.strip()
            if not caminho.startswith(prefixo):
                continue
            resto = caminho[len(prefixo):]
            partes = resto.split("/")
            # Marcador direto na raiz (Documents/Saved Games) é a
            # pasta de saves do PC, não um jogo.
            if len(partes) < 2:
                continue
            adicionar(f"{raiz}/{partes[0]}", partes[0])
        # Arquivo de save dentro da pasta bruta também denuncia o
        # jogo (Download/DBFZ/.../*.sav), sem enumerar o jogo todo.
        try:
            saida = adb.shell(
                f"find {shlex.quote(raiz)} -maxdepth 4 -type f "
                "\\( -iname '*.sav' -o -iname '*.save' "
                "-o -iname '*savedata*' \\) "
                "2>/dev/null | head -n 100"
            )
        except ErroADB:
            continue
        for linha in saida.splitlines():
            caminho = linha.strip()
            if not caminho.startswith(prefixo):
                continue
            partes = caminho[len(prefixo):].split("/")
            if len(partes) < 2:
                continue
            adicionar(f"{raiz}/{partes[0]}", partes[0])
    return list(encontradas.values())


def _mesmo_jogo(pasta: JogoAndroid, jogo: JogoAndroid) -> bool:
    nome_pasta = limpar_nome(pasta.nome)
    if nome_pasta and nome_pasta == limpar_nome(jogo.nome):
        return True
    compacto_pasta = nome_pasta.replace(" ", "")
    dicas = _dicas_pacote(jogo.pacote)
    if compacto_pasta in dicas:
        return True
    # NARUTO STORM 4 (pasta) + com.naruto.storm4nativo (pacote).
    if dicas & set(nome_pasta.split()):
        return True
    return bool(compacto_pasta) and compacto_pasta == _compacto(jogo.nome)


def pastas_android(adb: ClienteADB | None) -> list[JogoAndroid]:
    """Pastas candidatas a jogo nas raízes do Android.

    Lista as subpastas de ``/sdcard``, ``Download``, ``Documents`` e
    ``Games`` (menos as pastas comuns do aparelho). Nem toda pasta
    aqui é jogo — quem decide é o casamento com as pastas do PC:
    casou, é jogo presente nos dois lados; não casou e não foi
    reconhecida como jogo, não entra na lista (não polui com manga,
    foto e documento).
    """
    if adb is None or not adb.conectado:
        return []
    import shlex

    encontradas: dict[str, JogoAndroid] = {}
    for raiz in _RAIZES_PASTAS_JOGO:
        try:
            saida = adb.shell(f"ls -1 {shlex.quote(raiz)} 2>/dev/null")
        except ErroADB:
            continue
        for nome in (linha.strip() for linha in saida.splitlines()):
            limpo = limpar_nome(nome)
            if (
                not nome
                or nome.startswith(".")
                or not limpo
                or limpo in _PASTAS_COMUNS
                or ".savebridge-" in nome.lower()
            ):
                continue
            encontradas.setdefault(
                limpo,
                JogoAndroid(
                    pacote="",
                    nome=nome,
                    motivo="pasta no Android",
                    pasta_base=f"{raiz}/{nome}",
                ),
            )
    return list(encontradas.values())


def jogos_android(
    adb: ClienteADB | None,
    nomes_companion: Mapping[str, str] | None = None,
) -> ResultadoJogosAndroid:
    """Primeira varredura: só os jogos do Android.

    App comum não entra na lista; fica em ``restantes`` apenas para
    o casamento com a Steam poder promover um jogo não reconhecido.
    """
    if adb is None or not adb.conectado:
        return ResultadoJogosAndroid(
            jogos=(),
            total_apps=0,
            motivo="Android não conectado pelo ADB (cabo ou Wi-Fi).",
        )
    try:
        pacotes = _listar_pacotes(adb)
    except ErroADB as exc:
        return ResultadoJogosAndroid(jogos=(), total_apps=0, motivo=str(exc))
    info = _info_via_dumpsys(adb)
    nomes = dict(nomes_companion or {})

    jogos: list[JogoAndroid] = []
    restantes: list[JogoAndroid] = []
    for pacote in pacotes:
        dados = info.get(pacote, {})
        nome = nomes.get(pacote) or dados.get("nome") or pacote
        motivo = (
            "categoria de jogo do Android"
            if dados.get("jogo")
            else eh_pacote_de_jogo(pacote, nome)
        )
        entrada = JogoAndroid(pacote=pacote, nome=nome, motivo=motivo or "")
        (jogos if motivo else restantes).append(entrada)

    # Pastas de jogo: grudam no jogo do pacote quando é o mesmo
    # (Hades_PC + com.shadow.hadesnativo); senão entram sozinhas
    # (DBFZ, NARUTO STORM 4 sem pacote reconhecido).
    for pasta in _pastas_de_jogo(adb):
        for indice, jogo in enumerate(jogos):
            if _mesmo_jogo(pasta, jogo):
                if not jogo.pasta_base:
                    jogos[indice] = JogoAndroid(
                        pacote=jogo.pacote,
                        nome=jogo.nome,
                        motivo=jogo.motivo,
                        pasta_base=pasta.pasta_base,
                    )
                break
        else:
            jogos.append(pasta)

    jogos.sort(key=lambda jogo: limpar_nome(jogo.nome) or jogo.pacote)
    return ResultadoJogosAndroid(
        jogos=tuple(jogos),
        total_apps=len(pacotes),
        motivo=(
            f"{len(jogos)} jogo(s) no Android, de {len(pacotes)} "
            "apps; os demais não são jogos."
        ),
        restantes=tuple(restantes),
    )


def _dicas_pacote(pacote: str) -> set[str]:
    dicas: set[str] = set()
    for parte in pacote.lower().split("."):
        if parte in {"com", "org", "net", "br", "io", "app"}:
            continue
        limpa = parte
        for sufixo in ("nativo", "native", "mobile", "android", "port"):
            if limpa.endswith(sufixo) and len(limpa) > len(sufixo):
                limpa = limpa[: -len(sufixo)]
        if limpa:
            dicas.add(limpa)
    return dicas


def pontuar_par(pc: JogoPC, android: JogoAndroid) -> tuple[float, str]:
    nome_pc = limpar_nome(pc.nome)
    nome_android = limpar_nome(android.nome)
    tokens_pc = set(_tokens(pc.nome))
    tokens_android = set(_tokens(android.nome))

    # Sequência não pega a base: número diferente (ou só num lado
    # com título curto) não casa. Hades != Hades II, Storm 4 != 3.
    num_pc, num_android = _numeros(tokens_pc), _numeros(tokens_android)
    if num_pc != num_android and (num_pc or num_android):
        # Apelido conhecido já traz o número certo (narutostorm4);
        # sem apelido que explique, não casa.
        dicas_num = _dicas_pacote(android.pacote)
        explicado = bool(
            apelidos_de(pc.nome) & apelidos_de(android.nome)
            or dicas_num & apelidos_de(pc.nome)
            or any(
                re.findall(r"\d+", dica)
                and set(re.findall(r"\d+", dica)) == num_pc
                for dica in dicas_num
            )
        )
        if not explicado:
            return 0.0, "número de sequência diferente"

    if nome_pc and nome_pc == nome_android:
        return 1.0, "nome igual depois de tirar o enfeite de port"
    if _compacto(pc.nome) and _compacto(pc.nome) == _compacto(android.nome):
        return 0.98, "nome igual sem espaços/pontuação"
    # Diminutivo/sigla conhecido, nos dois sentidos (DBFZ, SSSS,
    # narutostorm4, hadespc) e sigla gerada do título completo.
    if apelidos_de(pc.nome) & apelidos_de(android.nome):
        return 0.94, "diminutivo/sigla do jogo bate"
    dicas = _dicas_pacote(android.pacote)
    if dicas & apelidos_de(pc.nome):
        return 0.94, "diminutivo/sigla bate com o pacote do Android"

    # Tokens principais (sem palavra genérica): contido só casa
    # com pelo menos dois tokens ou cobrindo a maior parte do
    # título — uma palavra solta não casa título longo.
    principais_pc = tokens_pc - _TOKENS_GENERICOS
    principais_android = tokens_android - _TOKENS_GENERICOS
    for menor, maior in ((principais_android, principais_pc),
                         (principais_pc, principais_android)):
        if menor and menor.issubset(maior) and (
            len(menor) >= 2 or len(menor) / max(len(maior), 1) >= 0.5
        ):
            return 0.90, "tokens principais contidos no outro título"
    compacto_pc = _compacto(pc.nome)
    # Título compacto contido no nome/pacote do outro lado.
    compacto_android = _compacto(android.nome)
    if compacto_pc and compacto_android and (
        compacto_pc in compacto_android
        or compacto_android in compacto_pc
    ) and min(len(compacto_pc), len(compacto_android)) >= 5 and (
        min(len(compacto_pc), len(compacto_android))
        / max(len(compacto_pc), len(compacto_android)) >= 0.6
    ):
        return 0.90, "título compacto contido no outro nome"
    for dica in dicas:
        if len(dica) >= 5 and dica in compacto_pc:
            return 0.90, "pacote do Android aponta para este jogo"
    for dica in dicas:
        partes = re.findall(r"[a-z]+|\d+", dica)
        if len(partes) >= 2 and all(parte in tokens_pc for parte in partes):
            return 0.88, "pacote do Android aponta para este jogo"

    if principais_pc and principais_android:
        comuns = principais_pc & principais_android
        proporcao = len(comuns) / min(
            len(principais_pc), len(principais_android))
        if len(comuns) >= 2 and proporcao >= 0.75:
            return 0.80, "nomes muito parecidos"
    return 0.0, "sem correspondência segura"


def casar_jogos(
    jogos_do_pc: list[JogoPC], jogos_do_android: list[JogoAndroid]
) -> list[ParJogos]:
    """Casa um-para-um; empate não vira chute."""
    candidatos: list[ParJogos] = []
    for pc in jogos_do_pc:
        for android in jogos_do_android:
            confianca, motivo = pontuar_par(pc, android)
            if confianca >= 0.80:
                candidatos.append(ParJogos(pc, android, confianca, motivo))

    candidatos.sort(key=lambda item: -item.confianca)
    # Empate no topo para o mesmo app ou para o mesmo jogo do PC:
    # nenhum dos empatados entra.
    empatados: set[int] = set()
    for indice, par in enumerate(candidatos):
        for outro_indice, outro in enumerate(candidatos):
            if indice >= outro_indice:
                continue
            mesmo_lado = (
                _identidade_android(par.android)
                == _identidade_android(outro.android)
                or _identidade_pc(par.pc) == _identidade_pc(outro.pc)
            )
            if mesmo_lado and abs(par.confianca - outro.confianca) < 0.001:
                empatados.update({indice, outro_indice})

    pares: list[ParJogos] = []
    pcs_usados: set[tuple] = set()
    android_usados: set[tuple[str, str, str]] = set()
    for indice, par in enumerate(candidatos):
        if indice in empatados:
            continue
        identidade = _identidade_android(par.android)
        if _identidade_pc(par.pc) in pcs_usados or identidade in android_usados:
            continue
        pares.append(par)
        pcs_usados.add(_identidade_pc(par.pc))
        android_usados.add(identidade)
    return sorted(pares, key=lambda par: par.pc.nome.lower())


def _identidade_pc(jogo: JogoPC) -> tuple:
    # Jogo só como pasta não tem AppID: nome+pasta identificam, para
    # dois jogos de pasta não se bloquearem como se fossem o mesmo.
    if jogo.appid is not None:
        return ("appid", jogo.appid)
    return ("pasta", limpar_nome(jogo.nome),
            str(jogo.pasta_instalacao or ""))


def _identidade_android(jogo: JogoAndroid) -> tuple[str, str, str]:
    # Jogo só como pasta não tem pacote: nome+pasta identificam.
    return (jogo.pacote, jogo.nome, jogo.pasta_base)
