"""Parte 4 — substituição do save, um passo de cada vez.

Fluxo exato pedido pelo usuário, sem fazer duas coisas ao mesmo tempo:

1. Perguntar qual save ele quer: do Android ou do PC (sempre
   pergunta, com recomendação de qual parece mais atualizado por
   peso/data; cancelar = nada acontece).
2. Criar uma pasta de backup DENTRO da pasta de save de destino
   (``backup-AAAAMMDD-HHMMSS``), com cópia do conteúdo atual dela;
   no máximo 3 backups ali dentro, o mais velho sai. Pasta de backup
   nunca é tratada como save nem apagada na limpeza.
3. Apagar completamente o conteúdo da pasta de save de destino
   (menos as pastas de backup).
4. Colar os arquivos de save da pasta escolhida dentro dela.

Nunca copia pasta dentro de pasta: só arquivos (e subpastas legítimas
do save, exceto aninhada com o mesmo nome, que é sujeira antiga).
Hash conferido no fim.
"""

from __future__ import annotations

import os
import shutil
import shlex
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable

from .atualizado import (
    carregar_manifesto,
    decidir,
    estado_local,
    hash_arquivo,
    recomendar,
    salvar_manifesto,
)
from .backup import MAXIMO_BACKUPS, eh_pasta_backup, nome_backup, slug_jogo
from .save_android import ADB, LIMITE_ARQUIVOS, listar_arquivos_remotos
from .save_pc import listar_arquivos_save


class TransferenciaIncompleta(RuntimeError):
    """Algo não chegou inteiro; nada deve ser sincronizado."""


@dataclass(frozen=True)
class ResultadoSincronizacao:
    sucesso: bool
    # "pc_para_android", "android_para_pc", "nada" ou "perguntar"
    direcao: str
    motivo: str
    # Pasta(s) de backup criada(s) dentro da pasta de destino.
    backups: tuple[Path, ...] = ()
    recomendacao: str | None = None
    # Log dos passos 1 a 4, um de cada vez.
    detalhe: tuple[str, ...] = ()


def _arquivos_save(pasta: Path) -> dict[str, Path]:
    """Arquivos de save da pasta: sem backup interno nem aninhada."""
    return {
        caminho.relative_to(pasta).as_posix(): caminho
        for caminho in listar_arquivos_save(pasta)
    }


def _conteudo_local(pasta: Path) -> dict[str, Path]:
    """Todo o conteúdo da pasta, menos as pastas de backup."""
    if not pasta.is_dir():
        return {}
    conteudo: dict[str, Path] = {}
    for caminho in sorted(pasta.rglob("*")):
        if not caminho.is_file():
            continue
        relativo = caminho.relative_to(pasta)
        if any(eh_pasta_backup(parte) for parte in relativo.parts[:-1]):
            continue
        if (
            len(relativo.parts) > 1
            and relativo.parts[0].lower() == pasta.name.lower()
        ):
            # Aninhada com o mesmo nome (Hades/hades): sujeira antiga,
            # não é conteúdo do save nem viaja para o backup.
            continue
        conteudo[relativo.as_posix()] = caminho
    return conteudo


def _hash_remoto(adb: ADB, caminho_remoto: str) -> str | None:
    saida = adb.shell(
        f"sha256sum {shlex.quote(caminho_remoto)} 2>/dev/null"
    ).strip()
    if not saida:
        return None
    return saida.split()[0].lower()


def _validar_pasta_remota(pasta_remota: str) -> str:
    """Só apaga pasta de save de verdade, nunca raiz rasa do celular."""
    limpa = "/" + pasta_remota.strip().strip("/")
    partes = PurePosixPath(limpa).parts  # ('/', 'sdcard', ...)
    if (
        len(partes) < 4  # /sdcard/<algo>/<pasta do save>
        or partes[1] != "sdcard"
        or ".." in partes
        or ".savebridge-" in limpa
        or eh_pasta_backup(partes[-1])
    ):
        raise TransferenciaIncompleta(
            f"Pasta do Android rasa demais para apagar: {pasta_remota!r}; "
            "nada foi sincronizado."
        )
    return limpa


def _validar_pasta_local(pasta: Path) -> Path:
    resolvida = pasta.resolve()
    if (
        not resolvida.name
        or resolvida.parent == resolvida
        or len(resolvida.parts) < 3
        or ".savebridge-" in resolvida.name
        or eh_pasta_backup(resolvida.name)
    ):
        raise TransferenciaIncompleta(
            f"Pasta do PC rasa demais para apagar: {pasta}; "
            "nada foi sincronizado."
        )
    return resolvida


# ------------------------------------------------------------------
# Leitura do Android (fresca, sem as pastas de backup)
# ------------------------------------------------------------------

def baixar_android(
    adb: ADB,
    pasta_remota: str,
    destino: Path,
    arquivos_esperados: tuple[str, ...] | None = None,
) -> list[str]:
    """Baixa o conteúdo da pasta do Android para o espelho local.

    A lista é sempre relida do Android na hora (nada de estado da
    varredura anterior), o espelho local é apagado antes e as pastas
    de backup de dentro do save não descem: backup não é save.
    ``arquivos_esperados`` fica só como compatibilidade e é ignorado.
    """
    pasta_remota = _validar_pasta_remota(pasta_remota)
    nome_pasta = PurePosixPath(pasta_remota).name.lower()
    remotos = [
        relativo
        for relativo in listar_arquivos_remotos(adb, pasta_remota)
        if not any(
            eh_pasta_backup(parte)
            for parte in PurePosixPath(relativo).parts[:-1]
        )
        and not (
            len(PurePosixPath(relativo).parts) > 1
            and PurePosixPath(relativo).parts[0].lower() == nome_pasta
        )
    ]
    if len(remotos) > LIMITE_ARQUIVOS:
        raise TransferenciaIncompleta(
            f"Pasta do Android com {len(remotos)} arquivos: "
            "isso não é pasta de save, sincronização cancelada."
        )
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)
    for relativo in remotos:
        local = destino / relativo
        local.parent.mkdir(parents=True, exist_ok=True)
        remoto = f"{pasta_remota}/{relativo}"
        if not adb.pull(remoto, local) or not local.is_file():
            raise TransferenciaIncompleta(
                f"Não consegui trazer {relativo} do Android; "
                "nada foi sincronizado."
            )
        # Data de modificação de verdade, para a recomendação do
        # passo 1 não usar a hora do download.
        saida = adb.shell(
            f"stat -c %Y {shlex.quote(remoto)} 2>/dev/null"
        ).strip()
        if saida.isdigit():
            os.utime(local, (int(saida), int(saida)))
    # Confere o hash dos arquivos de save baixados contra o Android.
    for relativo, caminho in sorted(_arquivos_save(destino).items()):
        hash_remoto = _hash_remoto(adb, f"{pasta_remota}/{relativo}")
        if hash_remoto is not None and hash_remoto != hash_arquivo(caminho):
            raise TransferenciaIncompleta(
                f"Hash de {relativo} baixado não bate com o Android; "
                "nada foi sincronizado."
            )
    return sorted(remotos)


# ------------------------------------------------------------------
# Passos 2 a 4 no Android (destino = celular)
# ------------------------------------------------------------------

def _backups_remotos(adb: ADB, pasta_remota: str) -> list[str]:
    """Pastas backup-* dentro da pasta de save, da mais velha à nova."""
    saida = adb.shell(f"ls -1 {shlex.quote(pasta_remota)} 2>/dev/null")
    nomes = [
        linha.strip()
        for linha in saida.splitlines()
        if eh_pasta_backup(linha.strip())
    ]
    return sorted(nomes)


def _podar_backups_remotos(
    adb: ADB, pasta_remota: str, manter: int = MAXIMO_BACKUPS
) -> None:
    backups = _backups_remotos(adb, pasta_remota)
    while len(backups) > manter:
        mais_velho = backups.pop(0)
        adb.shell(
            f"rm -rf {shlex.quote(pasta_remota + '/' + mais_velho)}"
        )


def _backup_dentro_do_android(
    adb: ADB, espelho: Path, pasta_remota: str
) -> str:
    """Passo 2 (Android): backup dentro da pasta de save de destino.

    Copia o conteúdo atual (o espelho acabado de baixar, sem as
    pastas de backup) para ``<pasta do save>/backup-AAAAMMDD-HHMMSS``
    e mantém no máximo 3 backups ali dentro.
    """
    existentes = set(_backups_remotos(adb, pasta_remota))
    nome = nome_backup()
    sufixo = 2
    while nome in existentes:
        nome = f"{nome_backup()}-{sufixo}"
        sufixo += 1
    pasta_backup = f"{pasta_remota}/{nome}"
    adb.shell(f"mkdir -p {shlex.quote(pasta_backup)}")
    for relativo, caminho in sorted(_conteudo_local(espelho).items()):
        remoto = f"{pasta_backup}/{relativo}"
        pai = str(PurePosixPath(remoto).parent)
        adb.shell(f"mkdir -p {shlex.quote(pai)}")
        if not adb.push(caminho, remoto):
            raise TransferenciaIncompleta(
                f"Não consegui guardar {relativo} no backup do Android; "
                "nada foi apagado."
            )
    adb.shell(f"chmod -R 777 {shlex.quote(pasta_backup)} 2>/dev/null")
    _podar_backups_remotos(adb, pasta_remota)
    return pasta_backup


def _limpar_android(adb: ADB, pasta_remota: str) -> None:
    """Passo 3 (Android): apaga o conteúdo, menos os backups."""
    adb.shell(f"mkdir -p {shlex.quote(pasta_remota)}")
    adb.shell(f"chmod -R 777 {shlex.quote(pasta_remota)} 2>/dev/null")
    saida = adb.shell(f"ls -1a {shlex.quote(pasta_remota)} 2>/dev/null")
    for linha in saida.splitlines():
        nome = linha.strip()
        if not nome or nome in (".", "..") or eh_pasta_backup(nome):
            continue
        adb.shell(f"rm -rf {shlex.quote(pasta_remota + '/' + nome)}")


def _colar_no_android(
    adb: ADB, origem: Path, pasta_remota: str
) -> list[str]:
    """Passo 4 (Android): cola os arquivos de save na pasta vazia."""
    saves = _arquivos_save(origem)
    for relativo, caminho in sorted(saves.items()):
        remoto = f"{pasta_remota}/{relativo}"
        pai = str(PurePosixPath(remoto).parent)
        adb.shell(f"mkdir -p {shlex.quote(pai)}")
        if not adb.push(caminho, remoto):
            raise TransferenciaIncompleta(
                f"Não consegui colar {relativo} no Android. "
                "O save anterior está na pasta de backup dentro da "
                "pasta de save."
            )
    # Arquivo enviado pelo ADB nasce com dono "shell"; abrir a
    # permissão para o jogo, que roda como outro usuário, enxergar.
    adb.shell(f"chmod -R 777 {shlex.quote(pasta_remota)} 2>/dev/null")
    for relativo, caminho in sorted(saves.items()):
        if _hash_remoto(adb, f"{pasta_remota}/{relativo}") != hash_arquivo(
            caminho
        ):
            raise TransferenciaIncompleta(
                f"Hash de {relativo} não bateu no Android depois de "
                "colar. O save anterior está na pasta de backup."
            )
    return sorted(saves)


def enviar_android(
    adb: ADB,
    origem: Path,
    pasta_remota: str,
    espelho_destino: Path | None = None,
) -> list[str]:
    """Passos 2 a 4 com destino no Android, um de cada vez.

    Backup dentro da pasta de save, limpeza completa (menos os
    backups) e colagem dos arquivos de save do PC. Quem chama já
    perguntou qual save vale (passo 1) e baixou o espelho do destino
    para o backup; sem espelho, baixa aqui.
    """
    origem = _validar_pasta_local(origem)
    pasta_remota = _validar_pasta_remota(pasta_remota)
    if not _arquivos_save(origem):
        raise TransferenciaIncompleta(
            "Lado de origem vazio nunca apaga o save do Android."
        )
    if espelho_destino is None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            espelho = Path(tmp) / "espelho"
            baixar_android(adb, pasta_remota, espelho)
            return enviar_android(adb, origem, pasta_remota, espelho)
    _backup_dentro_do_android(adb, espelho_destino, pasta_remota)
    _limpar_android(adb, pasta_remota)
    return _colar_no_android(adb, origem, pasta_remota)


# ------------------------------------------------------------------
# Passos 2 a 4 no PC (destino = computador)
# ------------------------------------------------------------------

def _backups_locais(pasta: Path) -> list[Path]:
    if not pasta.is_dir():
        return []
    return sorted(
        (
            item
            for item in pasta.iterdir()
            if item.is_dir() and eh_pasta_backup(item.name)
        ),
        key=lambda item: item.name,
    )


def _backup_dentro_do_pc(pasta_pc: Path) -> Path:
    """Passo 2 (PC): backup dentro da pasta de save de destino."""
    pasta_pc.mkdir(parents=True, exist_ok=True)
    nome = nome_backup()
    destino = pasta_pc / nome
    sufixo = 2
    while destino.exists():
        destino = pasta_pc / f"{nome}-{sufixo}"
        sufixo += 1
    destino.mkdir()
    for relativo, caminho in sorted(_conteudo_local(pasta_pc).items()):
        alvo = destino / relativo
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(caminho, alvo)
    backups = _backups_locais(pasta_pc)
    while len(backups) > MAXIMO_BACKUPS:
        shutil.rmtree(backups.pop(0))
    return destino


def _limpar_pc(pasta_pc: Path) -> None:
    """Passo 3 (PC): apaga o conteúdo, menos os backups."""
    pasta_pc.mkdir(parents=True, exist_ok=True)
    for item in list(pasta_pc.iterdir()):
        if item.is_dir() and eh_pasta_backup(item.name):
            continue
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink()


def _colar_no_pc(origem: Path, pasta_pc: Path) -> list[str]:
    """Passo 4 (PC): cola os arquivos de save na pasta vazia."""
    saves = _arquivos_save(origem)
    for relativo, caminho in sorted(saves.items()):
        alvo = pasta_pc / relativo
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(caminho, alvo)
    for relativo, caminho in sorted(saves.items()):
        if hash_arquivo(pasta_pc / relativo) != hash_arquivo(caminho):
            raise TransferenciaIncompleta(
                f"Hash de {relativo} não bateu no PC depois de colar. "
                "O save anterior está na pasta de backup dentro da "
                "pasta de save."
            )
    return sorted(saves)


def substituir_local(origem: Path, destino: Path) -> list[str]:
    """Passos 2 a 4 com destino no PC, um de cada vez.

    Backup dentro da pasta de save, limpeza completa (menos os
    backups) e colagem dos arquivos de save da origem. Quem chama já
    perguntou qual save vale (passo 1).
    """
    origem = _validar_pasta_local(origem)
    destino = _validar_pasta_local(destino)
    if not _arquivos_save(origem):
        raise TransferenciaIncompleta(
            "Lado de origem vazio nunca apaga o save do PC."
        )
    _backup_dentro_do_pc(destino)
    _limpar_pc(destino)
    return _colar_no_pc(origem, destino)


# ------------------------------------------------------------------
# Fluxo completo: passos 1 a 4, um de cada vez
# ------------------------------------------------------------------

def sincronizar_jogo(
    *,
    jogo: str,
    pasta_pc: Path,
    pasta_remota_android: str,
    adb: ADB,
    programa_dir: Path,
    confirmar_conflito: Callable[[str, str | None], str | None] | None = None,
    arquivos_android: tuple[str, ...] | None = None,
) -> ResultadoSincronizacao:
    """Sincroniza um jogo já localizado dos dois lados.

    Uma coisa de cada vez: 1) pergunta qual save vale; 2) backup
    dentro da pasta de destino; 3) apaga o conteúdo do destino
    (menos os backups); 4) cola os arquivos do save escolhido.
    """
    if not adb.conectado:
        return ResultadoSincronizacao(
            False, "nada", "Android não conectado pelo ADB."
        )
    pasta_remota_android = _validar_pasta_remota(pasta_remota_android)
    pasta_pc.mkdir(parents=True, exist_ok=True)

    # Leitura fresca dos dois lados, só para recomendar no passo 1.
    espelho = programa_dir / ".espelho" / slug_jogo(jogo) / "saves"
    try:
        baixar_android(
            adb, pasta_remota_android, espelho,
            arquivos_esperados=arquivos_android,
        )
    except TransferenciaIncompleta as exc:
        return ResultadoSincronizacao(False, "nada", str(exc))

    manifesto_path = (
        programa_dir / "manifestos" / f"{slug_jogo(jogo)}.json"
    )
    manifesto = carregar_manifesto(manifesto_path)
    decisao = decidir(pasta_pc, espelho, manifesto)
    recomendacao, motivo_recomendacao = recomendar(
        decisao.estado_pc, decisao.estado_android
    )
    if decisao.estado_pc.hashes == decisao.estado_android.hashes:
        recomendacao = None
        situacao = "Os dois saves estão iguais (mesmos arquivos)."
    elif decisao.estado_pc.vazio:
        recomendacao = "android"
        situacao = "O PC está sem save."
    elif decisao.estado_android.vazio:
        recomendacao = "pc"
        situacao = "O Android está sem save."
    else:
        situacao = decisao.motivo
    detalhe: list[str] = [
        f"{jogo} | PC: {pasta_pc} | arquivos: "
        + (", ".join(sorted(decisao.estado_pc.arquivos)) or "vazio"),
        f"{jogo} | Android (baixado agora): "
        + (", ".join(sorted(decisao.estado_android.arquivos)) or "vazio")
        + f" | pasta: {pasta_remota_android}",
    ]

    # Passo 1 — perguntar qual save ele quer. Sempre pergunta.
    pergunta = (
        f"Qual save você quer? {situacao} {motivo_recomendacao} "
        "O save escolhido substitui o da outra plataforma."
    )
    detalhe.append(
        f"{jogo} | Passo 1 de 4 — perguntar qual save vale: "
        f"{situacao} {motivo_recomendacao}"
    )
    if confirmar_conflito is None:
        return ResultadoSincronizacao(
            False, "perguntar", pergunta,
            recomendacao=recomendacao, detalhe=tuple(detalhe),
        )
    resposta = confirmar_conflito(pergunta, recomendacao)
    if resposta not in ("pc", "android"):
        detalhe.append(
            f"{jogo} | Passo 1 de 4 — escolha: não fazer nada. "
            "Nada foi apagado nem copiado."
        )
        return ResultadoSincronizacao(
            True, "nada",
            "Você escolheu não fazer nada; nenhum save foi alterado.",
            recomendacao=recomendacao, detalhe=tuple(detalhe),
        )
    lado = resposta
    nome_escolha = (
        "save do PC (PC substitui o Android)"
        if lado == "pc"
        else "save do Android (Android substitui o PC)"
    )
    detalhe.append(f"{jogo} | Passo 1 de 4 — escolha: {nome_escolha}.")

    # Lado escolhido vazio nunca apaga o outro.
    estado_origem = (
        decisao.estado_pc if lado == "pc" else decisao.estado_android
    )
    if estado_origem.vazio:
        detalhe.append(
            f"{jogo} | O save escolhido está vazio: nada foi apagado."
        )
        return ResultadoSincronizacao(
            False, "nada",
            "O save escolhido está vazio e nunca apaga o outro lado.",
            recomendacao=recomendacao, detalhe=tuple(detalhe),
        )

    backups: list[Path] = []
    try:
        if lado == "pc":
            # Passo 2 — backup dentro da pasta de save do Android.
            pasta_backup = _backup_dentro_do_android(
                adb, espelho, pasta_remota_android
            )
            backups.append(Path(pasta_backup))
            detalhe.append(
                f"{jogo} | Passo 2 de 4 — backup criado dentro da "
                f"pasta de save do Android: {pasta_backup} "
                f"(no máximo {MAXIMO_BACKUPS} backups ali dentro)."
            )
            # Passo 3 — apagar o conteúdo do Android, menos backups.
            _limpar_android(adb, pasta_remota_android)
            detalhe.append(
                f"{jogo} | Passo 3 de 4 — conteúdo apagado de "
                f"{pasta_remota_android} (pastas de backup mantidas)."
            )
            # Passo 4 — colar os arquivos de save do PC.
            arquivos = _colar_no_android(adb, pasta_pc, pasta_remota_android)
            detalhe.append(
                f"{jogo} | Passo 4 de 4 — arquivos de save do PC "
                f"colados em {pasta_remota_android}: "
                f"{', '.join(arquivos)} | hash conferido."
            )
            direcao = "pc_para_android"
        else:
            # Passo 2 — backup dentro da pasta de save do PC.
            pasta_backup_local = _backup_dentro_do_pc(pasta_pc)
            backups.append(pasta_backup_local)
            detalhe.append(
                f"{jogo} | Passo 2 de 4 — backup criado dentro da "
                f"pasta de save do PC: {pasta_backup_local} "
                f"(no máximo {MAXIMO_BACKUPS} backups ali dentro)."
            )
            # Passo 3 — apagar o conteúdo do PC, menos backups.
            _limpar_pc(pasta_pc)
            detalhe.append(
                f"{jogo} | Passo 3 de 4 — conteúdo apagado de "
                f"{pasta_pc} (pastas de backup mantidas)."
            )
            # Passo 4 — colar os arquivos de save do Android.
            arquivos = _colar_no_pc(espelho, pasta_pc)
            detalhe.append(
                f"{jogo} | Passo 4 de 4 — arquivos de save do Android "
                f"colados em {pasta_pc}: {', '.join(arquivos)} "
                "| hash conferido."
            )
            direcao = "android_para_pc"
    except TransferenciaIncompleta as exc:
        return ResultadoSincronizacao(
            False, "nada", str(exc), backups=tuple(backups),
            recomendacao=recomendacao, detalhe=tuple(detalhe),
        )

    salvar_manifesto(manifesto_path, estado_local(pasta_pc))
    nome_lado = "PC" if lado == "pc" else "Android"
    detalhe.append(f"Direção: {direcao} (save do {nome_lado} venceu).")
    return ResultadoSincronizacao(
        True,
        direcao,
        f"Save do {nome_lado} substituiu o da outra plataforma "
        "(backup dentro da pasta de save e hash conferido).",
        backups=tuple(backups),
        recomendacao=recomendacao,
        detalhe=tuple(detalhe),
    )
