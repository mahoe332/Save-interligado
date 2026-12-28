"""Transporte ADB mínimo.

Este arquivo não é uma sétima parte do programa: é só o canal usado
pelas partes 1, 3 e 4 para falar com o Android. Sem root, sem
Shizuku e sem tentar ler pasta privada de outro app.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


class ErroADB(RuntimeError):
    """Falha de comunicação com o aparelho Android."""


@dataclass(frozen=True)
class ResultadoComando:
    codigo: int
    saida: str
    erro: str


class ClienteADB:
    """Cliente pequeno em volta do executável oficial do ADB."""

    def __init__(
        self,
        executavel: str | Path | None = None,
        serial: str | None = None,
        timeout: int = 30,
    ) -> None:
        self.executavel = str(executavel) if executavel else self._localizar()
        self.serial = serial
        self.timeout = timeout
        self._conectado = bool(serial)

    @staticmethod
    def _localizar() -> str | None:
        pasta_programa = Path(__file__).resolve().parents[1]
        for nome in ("adb.exe", "adb"):
            candidato = pasta_programa / "tools" / nome
            if candidato.is_file():
                return str(candidato)
        return shutil.which("adb")

    @property
    def disponivel(self) -> bool:
        return bool(self.executavel)

    @property
    def conectado(self) -> bool:
        return bool(self.executavel and self.serial and self._conectado)

    def executar(
        self, *argumentos: str, timeout: int | None = None
    ) -> ResultadoComando:
        if not self.executavel:
            raise ErroADB("ADB não encontrado na pasta tools do programa.")
        comando = [self.executavel]
        if self.serial and argumentos[:1] not in (
            ("connect",),
            ("pair",),
            ("devices",),
            ("mdns",),
        ):
            comando += ["-s", self.serial]
        comando += list(argumentos)
        try:
            processo = subprocess.run(
                comando,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout or self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ErroADB(f"ADB não respondeu: {exc}") from exc
        return ResultadoComando(
            codigo=processo.returncode,
            saida=(processo.stdout or b"").decode("utf-8", "replace"),
            erro=(processo.stderr or b"").decode("utf-8", "replace"),
        )

    def dispositivos(self) -> list[str]:
        if not self.executavel:
            return []
        resultado = self.executar("devices")
        aparelhos: list[str] = []
        for linha in resultado.saida.splitlines()[1:]:
            partes = linha.split()
            if len(partes) >= 2 and partes[1] == "device":
                aparelhos.append(partes[0])
        return aparelhos

    def conectar_cabo(self) -> tuple[bool, str]:
        """Usa o primeiro aparelho já autorizado por USB ou Wi-Fi."""
        try:
            aparelhos = self.dispositivos()
        except ErroADB as exc:
            return False, str(exc)
        if not aparelhos:
            self._conectado = False
            return False, "Nenhum Android conectado por cabo ou Wi-Fi."
        self.serial = aparelhos[0]
        self._conectado = True
        return True, f"Android conectado: {self.serial}"

    def conectar(self, endereco: str) -> tuple[bool, str]:
        endereco = endereco.strip()
        if not endereco:
            return self.conectar_cabo()
        try:
            resultado = self.executar("connect", endereco)
        except ErroADB as exc:
            return False, str(exc)
        texto = (resultado.saida + resultado.erro).strip()
        if "connected" not in texto.lower() and "already" not in texto.lower():
            self._conectado = False
            return False, texto or "Não foi possível conectar ao Android."
        self.serial = endereco
        self._conectado = True
        return True, f"Android conectado: {endereco}"

    def servicos_mdns(self) -> list[dict]:
        """Anúncios mDNS do celular: pareamento e conexão sem fio."""
        import re
        try:
            r = self.executar("mdns", "services")
        except ErroADB:
            return []
        servicos = []
        for linha in (r.saida + r.erro).splitlines():
            m = re.search(r"(\d+\.\d+\.\d+\.\d+:\d+)", linha)
            if not m:
                continue
            tipo = ("_adb-tls-pairing._tcp" if "_adb-tls-pairing" in linha
                    else "_adb-tls-connect._tcp"
                    if "_adb-tls-connect" in linha else "")
            if not tipo:
                continue
            nome = linha.split()[0] if linha.split() else ""
            servicos.append({"nome": nome, "tipo": tipo,
                             "endereco": m.group(1)})
        return servicos

    def parear(self, endereco: str, codigo: str,
               conectar_depois: bool = True) -> tuple[bool, str]:
        """Pareia uma vez com endereço e código da Depuração sem fio."""
        endereco = endereco.strip()
        codigo = codigo.strip()
        if not endereco or not codigo:
            return False, "Informe o endereço de pareamento e o código."
        try:
            resultado = self.executar("pair", endereco, codigo)
        except ErroADB as exc:
            return False, str(exc)
        texto = (resultado.saida + resultado.erro).strip()
        if resultado.codigo != 0 or "success" not in texto.lower():
            return False, texto or "Pareamento recusado pelo Android."
        if not conectar_depois:
            return True, "Pareamento feito."
        # Pareado: o celular anuncia a porta de conexão por mDNS.
        # Conectar sozinho, sem pedir outro endereço.
        ok, msg = self.conectar_automatico()
        if ok:
            return True, "Pareado e conectado: " + msg
        return True, ("Pareamento feito. Mantenha a tela da Depuração "
                      "sem fio aberta e aperte Conectar Android.")

    def conectar_automatico(self) -> tuple[bool, str]:
        """Acha o celular pelo anúncio mDNS e conecta sozinho."""
        import re, time
        for _ in range(20):
            ok, msg = self.conectar_cabo()
            if ok:
                return ok, msg
            try:
                r = self.executar("mdns", "services")
            except ErroADB:
                r = None
            if r:
                for linha in (r.saida + r.erro).splitlines():
                    if "_adb-tls-connect" in linha:
                        m = re.search(r"(\d+\.\d+\.\d+\.\d+:\d+)", linha)
                        if m:
                            return self.conectar(m.group(1))
            time.sleep(1)
        return False, "Celular não anunciou a conexão (mDNS)."

    def shell(self, comando: str, timeout: int | None = None) -> str:
        if not self.conectado:
            raise ErroADB("Android não conectado pelo ADB.")
        resultado = self.executar("shell", comando, timeout=timeout)
        # ls/find em pasta inexistente devolvem código != 0; para a
        # varredura isso significa apenas "nada aqui".
        return resultado.saida

    def pull(self, remoto: str, local: str | Path) -> bool:
        if not self.conectado:
            return False
        try:
            resultado = self.executar(
                "pull", remoto, str(local), timeout=120
            )
        except ErroADB:
            return False
        return resultado.codigo == 0 and Path(local).exists()

    def push(self, local: str | Path, remoto: str) -> bool:
        if not self.conectado:
            return False
        try:
            resultado = self.executar(
                "push", str(local), remoto, timeout=120
            )
        except ErroADB:
            return False
        return resultado.codigo == 0
