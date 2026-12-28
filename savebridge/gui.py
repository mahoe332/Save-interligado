"""Interface nova e simples.

Lista de jogos com estado, botão SINCRONIZAR, linha de estado e
log copiável. Varredura e sincronização rodam fora da thread da
janela; a pergunta de conflito volta para a tela principal.
"""

from __future__ import annotations

import io
import json
import secrets
import string
import sys
import time
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .adb import ClienteADB
from .jogos import (
    JogoAndroid,
    JogoPC,
    casar_jogos,
    jogos_android,
    jogos_pc,
    limpar_nome,
    pastas_android,
)
from .save_android import SaveAndroid, localizar_save_android
from .save_pc import SavePC, localizar_save_pc_detalhado
from .substituir import sincronizar_jogo

PROGRAMA_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1]
)
CONFIG_PATH = PROGRAMA_DIR / "savebridge.json"

_VENDOR = Path(__file__).resolve().parents[1] / "vendor"
if _VENDOR.is_dir() and str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))


@dataclass
class PlanoJogo:
    titulo: str
    pc: JogoPC | None
    android: JogoAndroid | None
    save_pc: SavePC | None = None
    save_android: SaveAndroid | None = None
    estado: str = "procurando…"

    @property
    def pronto(self) -> bool:
        return bool(self.pc and self.android and self.save_pc and self.save_android)


class Trabalhador(QObject):
    progresso = Signal(str)
    terminou = Signal(object)
    falhou = Signal(str)
    pergunta = Signal(str, str, object)

    def __init__(self, funcao) -> None:
        super().__init__()
        self.funcao = funcao
        self.resposta: str | None = None
        self._evento = threading.Event()

    def perguntar(self, motivo: str, recomendacao: str | None) -> str | None:
        self._evento.clear()
        self.resposta = None
        self.pergunta.emit(motivo, recomendacao or "", self._evento)
        self._evento.wait()
        return self.resposta

    def executar(self) -> None:
        try:
            resultado = self.funcao(self.progresso.emit, self.perguntar)
        except Exception as exc:  # a tela precisa saber, nunca silêncio
            self.falhou.emit(str(exc))
            return
        self.terminou.emit(resultado)


class TrabalhadorQR(QThread):
    """Espera o celular ler o QR, pareia e conecta sozinho (mDNS)."""

    estado = Signal(str)
    terminou = Signal(bool, str)

    def __init__(self, adb: ClienteADB, servico: str, senha: str) -> None:
        super().__init__()
        self.adb = adb
        self.servico = servico
        self.senha = senha
        self.parar = False

    def run(self) -> None:
        prazo = time.time() + 300
        pareado = False
        ultimo_erro = ""
        while time.time() < prazo and not self.parar:
            ok, motivo = self.adb.conectar_cabo()
            if ok:
                self.terminou.emit(True, motivo)
                return
            for svc in self.adb.servicos_mdns():
                if (svc["tipo"] == "_adb-tls-pairing._tcp"
                        and svc["nome"] == self.servico and not pareado):
                    self.estado.emit("Celular leu o QR. Pareando…")
                    ok, motivo = self.adb.parear(
                        svc["endereco"], self.senha, conectar_depois=False)
                    if ok:
                        pareado = True
                        self.estado.emit(
                            "Pareado. Procurando o celular para conectar… "
                            "mantenha a tela da Depuração sem fio aberta "
                            "no celular.")
                    elif motivo != ultimo_erro:
                        ultimo_erro = motivo
                        self.estado.emit(f"Pareamento falhou: {motivo}")
                if pareado and svc["tipo"] == "_adb-tls-connect._tcp":
                    ok, motivo = self.adb.conectar(svc["endereco"])
                    if ok:
                        self.terminou.emit(True, motivo)
                        return
                    if motivo != ultimo_erro:
                        ultimo_erro = motivo
                        self.estado.emit(
                            "Pareado, mas a conexão ainda não respondeu "
                            f"({motivo}). Mantenha a Depuração sem fio "
                            "ligada e a tela dela aberta; continuo "
                            "tentando.")
            if pareado:
                ok, motivo = self.adb.conectar_automatico()
                if ok:
                    self.terminou.emit(True, motivo)
                    return
            time.sleep(2)
        if not self.parar:
            self.terminou.emit(
                False,
                "Tempo esgotado esperando o celular ler o QR. Confira "
                "se a Depuração sem fio está ligada e tente de novo, "
                "ou use o cabo USB.")


class JanelaPrincipal(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SaveBridge")
        self.resize(820, 680)
        self.adb = ClienteADB()
        self.planos: list[PlanoJogo] = []
        self.thread: QThread | None = None
        self.trabalhador: Trabalhador | None = None
        self.config = self._carregar_config()

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setSpacing(12)

        titulo = QLabel("Continue seu jogo no PC ou no Android")
        titulo.setObjectName("titulo")
        layout.addWidget(titulo)

        cartoes = QHBoxLayout()
        self.cartao_pc = QLabel("Jogos no PC: procurando…")
        self.cartao_android = QLabel("Android: procurando…")
        self.cartao_prontos = QLabel("Prontos: 0")
        for cartao in (
            self.cartao_pc,
            self.cartao_android,
            self.cartao_prontos,
        ):
            cartao.setObjectName("cartao")
            cartoes.addWidget(cartao)
        layout.addLayout(cartoes)

        conexao = QHBoxLayout()
        self.campo_endereco = QLineEdit(self.config.get("endereco", ""))
        self.campo_endereco.setPlaceholderText("IP:porta do Android (Wi-Fi)")
        self.campo_codigo = QLineEdit()
        self.campo_codigo.setPlaceholderText(
            "Código de pareamento (só na primeira vez)"
        )
        self.botao_conectar = QPushButton("Conectar Android")
        self.botao_conectar.clicked.connect(self.conectar)
        self.botao_qr = QPushButton("Ligar celular por QR code")
        self.botao_qr.clicked.connect(self.ligar_por_qr)
        conexao.addWidget(self.campo_endereco)
        conexao.addWidget(self.campo_codigo)
        conexao.addWidget(self.botao_conectar)
        conexao.addWidget(self.botao_qr)
        layout.addLayout(conexao)

        self.lista = QListWidget()
        layout.addWidget(self.lista, stretch=3)

        self.botao_sincronizar = QPushButton("SINCRONIZAR")
        self.botao_sincronizar.setObjectName("sincronizar")
        self.botao_sincronizar.clicked.connect(self.sincronizar)
        layout.addWidget(self.botao_sincronizar)

        self.estado = QLabel("Parado. Aperte SINCRONIZAR.")
        self.estado.setObjectName("estado")
        self.estado.setWordWrap(True)
        layout.addWidget(self.estado)

        botoes = QHBoxLayout()
        self.botao_procurar = QPushButton("Procurar jogos de novo")
        self.botao_procurar.clicked.connect(self.procurar)
        self.botao_log = QPushButton("Copiar log")
        self.botao_log.clicked.connect(self.copiar_log)
        botoes.addWidget(self.botao_procurar)
        botoes.addWidget(self.botao_log)
        layout.addLayout(botoes)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Registro do que aconteceu")
        layout.addWidget(self.log, stretch=2)

        self.setCentralWidget(central)
        self.setStyleSheet(
            """
            QMainWindow, QWidget { background: #0f172a; color: #e8eefc;
                font-size: 15px; }
            QLabel#titulo { font-size: 24px; font-weight: bold; }
            QLabel#cartao { background: #1b2a4a; border: 1px solid #35507f;
                border-radius: 10px; padding: 12px; }
            QLabel#estado { font-size: 18px; font-weight: bold;
                background: #16213c; border-radius: 10px; padding: 12px; }
            QPushButton { background: #24365e; color: #e8eefc;
                border: 1px solid #46639c; border-radius: 9px;
                padding: 10px 14px; }
            QPushButton#sincronizar { background: #16a34a; color: white;
                font-size: 22px; font-weight: bold; padding: 16px; }
            QPushButton:disabled { background: #334155; color: #94a3b8; }
            QLineEdit, QListWidget, QTextEdit { background: #111c33;
                color: #e8eefc; border: 1px solid #35507f;
                border-radius: 8px; padding: 8px; }
            """
        )
        QTimer.singleShot(300, self.procurar)

    # ---------- configuração e log ----------
    def _carregar_config(self) -> dict:
        try:
            dados = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return dados if isinstance(dados, dict) else {}
        except (OSError, ValueError):
            return {}

    def _salvar_config(self) -> None:
        try:
            CONFIG_PATH.write_text(
                json.dumps(self.config, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def registrar(self, texto: str) -> None:
        hora = datetime.now().strftime("%H:%M:%S")
        self.log.append(f"[{hora}] {texto}")

    def copiar_log(self) -> None:
        QApplication.clipboard().setText(self.log.toPlainText())
        self.estado.setText("✓ Log copiado.")

    # ---------- trabalho fora da thread da janela ----------
    def _rodar(self, funcao, ao_terminar) -> None:
        if self.thread is not None and self.thread.isRunning():
            self.estado.setText("⏳ Já estou trabalhando; aguarde terminar.")
            return
        self._ocupado(True)
        self.thread = QThread(self)
        self.trabalhador = Trabalhador(funcao)
        self.trabalhador.moveToThread(self.thread)
        self.thread.started.connect(self.trabalhador.executar)
        self.trabalhador.progresso.connect(self._progresso)
        self.trabalhador.pergunta.connect(self._perguntar_conflito)
        self.trabalhador.terminou.connect(ao_terminar)
        self.trabalhador.terminou.connect(self.thread.quit)
        self.trabalhador.falhou.connect(self._falhou)
        self.trabalhador.falhou.connect(self.thread.quit)
        self.thread.finished.connect(lambda: self._ocupado(False))
        self.thread.start()

    def _ocupado(self, ocupado: bool) -> None:
        for botao in (
            self.botao_sincronizar,
            self.botao_procurar,
            self.botao_conectar,
            self.botao_qr,
        ):
            botao.setEnabled(not ocupado)

    def _progresso(self, texto: str) -> None:
        self.estado.setText(f"⏳ {texto}")
        self.registrar(texto)

    def _falhou(self, texto: str) -> None:
        self.estado.setText(f"✗ Não deu certo: {texto}")
        self.registrar(f"ERRO: {texto}")

    def _perguntar_conflito(self, motivo: str, recomendacao: str, evento) -> None:
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Qual save você quer?")
        caixa.setText(motivo)
        botao_pc = caixa.addButton(
            "PC substitui o Android", QMessageBox.AcceptRole
        )
        botao_android = caixa.addButton(
            "Android substitui o PC", QMessageBox.AcceptRole
        )
        botao_nada = caixa.addButton(
            "Não fazer nada", QMessageBox.RejectRole
        )
        if recomendacao == "pc":
            caixa.setDefaultButton(botao_pc)
        elif recomendacao == "android":
            caixa.setDefaultButton(botao_android)
        else:
            # Sem recomendação (ex.: saves iguais): Enter não força
            # substituição nenhuma. Com recomendação, ela é o padrão,
            # mas quem decide é sempre o usuário (passo 1).
            caixa.setDefaultButton(botao_nada)
        caixa.exec()
        clicado = caixa.clickedButton()
        if self.trabalhador is not None:
            self.trabalhador.resposta = (
                "pc"
                if clicado is botao_pc
                else "android"
                if clicado is botao_android
                else None
            )
        evento.set()

    # ---------- conexão ----------
    def _tentar_reconectar(self) -> str:
        if self.adb.conectado:
            return "Android já conectado."
        ok, motivo = self.adb.conectar_cabo()
        if ok:
            return motivo
        endereco = self.config.get("endereco", "")
        if endereco:
            ok, motivo = self.adb.conectar(endereco)
            if ok:
                return motivo
        return motivo

    def conectar(self) -> None:
        endereco = self.campo_endereco.text().strip()
        codigo = self.campo_codigo.text().strip()

        def trabalho(progresso, _perguntar):
            if codigo:
                progresso("Pareando com o Android…")
                ok, motivo = self.adb.parear(endereco, codigo)
                if not ok:
                    return motivo
                return motivo
            progresso("Conectando ao Android…")
            if endereco:
                ok, motivo = self.adb.conectar(endereco)
            else:
                ok, motivo = self.adb.conectar_cabo()
            if ok and endereco:
                self.config["endereco"] = endereco
                self._salvar_config()
            return motivo

        self._rodar(trabalho, self._conexao_terminou)


    def ligar_por_qr(self) -> None:
        """Janela com QR: o celular lê, pareia e conecta sozinho."""
        if self.adb.conectado:
            self.estado.setText("✓ Android já conectado.")
            self.registrar("Android já conectado; QR não é preciso.")
            return
        alfabeto = string.ascii_letters + string.digits
        servico = "savebridge-" + "".join(
            secrets.choice(alfabeto) for _ in range(10))
        senha = "".join(secrets.choice(alfabeto) for _ in range(12))
        janela = QDialog(self)
        janela.setWindowTitle("Ligar celular por QR code")
        layout = QVBoxLayout(janela)
        instrucoes = QLabel(
            "<b>O QR é uma vez só:</b> depois de parear, o programa "
            "reconecta sozinho sempre que a Depuração sem fio estiver "
            "ligada.<br>"
            "1) No celular, abra Configurações → Opções do "
            "desenvolvedor → <b>Depuração sem fio</b> e ligue a chave.<br>"
            "2) Toque em <b>Parear dispositivo com QR code</b> e aponte "
            "a câmera para este código.<br>"
            "3) Pronto: eu pareio e conecto sozinho.")
        instrucoes.setWordWrap(True)
        layout.addWidget(instrucoes)
        try:
            import segno
            buffer = io.BytesIO()
            segno.make(f"WIFI:T:ADB;S:{servico};P:{senha};;").save(
                buffer, kind="png", scale=7, border=2)
            pixmap = QPixmap()
            pixmap.loadFromData(buffer.getvalue())
            rotulo_qr = QLabel()
            rotulo_qr.setPixmap(pixmap)
            rotulo_qr.setAlignment(Qt.AlignCenter)
            layout.addWidget(rotulo_qr)
        except Exception as exc:  # erro nomeado, nunca silêncio
            layout.addWidget(QLabel(f"Não consegui gerar o QR: {exc}"))
        estado = QLabel("Esperando o celular ler o código…")
        estado.setWordWrap(True)
        layout.addWidget(estado)
        botao_cancelar = QPushButton("Cancelar")
        botao_cancelar.clicked.connect(janela.reject)
        layout.addWidget(botao_cancelar)

        trabalhador = TrabalhadorQR(self.adb, servico, senha)
        trabalhador.estado.connect(estado.setText)

        def terminou(ok: bool, motivo: str) -> None:
            if ok:
                estado.setText("✓ Celular ligado!")
                self.estado.setText(f"✓ {motivo}")
                self.registrar(motivo)
                QTimer.singleShot(900, janela.accept)
                QTimer.singleShot(1000, self.procurar)
            else:
                estado.setText(f"✗ {motivo}")
                self.estado.setText(f"✗ {motivo}")
                self.registrar(f"ERRO no QR: {motivo}")

        trabalhador.terminou.connect(terminou)
        janela.finished.connect(
            lambda: setattr(trabalhador, "parar", True))
        trabalhador.start()
        janela.exec()
        trabalhador.parar = True
        trabalhador.wait(3000)

    def _conexao_terminou(self, motivo: str) -> None:
        self.estado.setText(motivo)
        self.registrar(motivo)
        self.campo_codigo.clear()
        if self.adb.conectado:
            self.procurar()

    # ---------- parte 1, 2 e 3: procurar ----------
    def procurar(self) -> None:
        def trabalho(progresso, _perguntar):
            # Primeira coisa: varrer o Android pelos jogos. App comum
            # não entra na lista nem no log, só na linha de contagem.
            progresso("Varrendo o Android pelos jogos…")
            motivo_conexao = self._tentar_reconectar()
            progresso(motivo_conexao)
            nomes_companion = self._nomes_companion()
            resultado_android = jogos_android(self.adb, nomes_companion)
            progresso(resultado_android.motivo)
            # Depois: pastas de jogos do PC (Steam common, D:\\Games)
            # e pastas do Android. Jogo nos dois lados casa pelo nome
            # de pasta limpo/sigla e segue para o save; só num lado
            # aparece como só-PC/só-Android e é pulado.
            do_pc = jogos_pc()
            progresso(
                f"{len(do_pc)} jogo(s) nas pastas do PC "
                "(Steam common e D:\\Games)."
            )
            # Pasta que já grudou num jogo reconhecido (Hades_PC +
            # com.shadow.hadesnativo) não entra de novo como
            # candidato separado, senão o jogo duplica na lista.
            pastas_ja_vistas = {
                jogo.pasta_base
                for jogo in resultado_android.jogos if jogo.pasta_base
            }
            nomes_ja_vistos = {
                limpar_nome(jogo.nome)
                for jogo in resultado_android.jogos
            }
            candidatos_android = (
                list(resultado_android.jogos)
                + list(resultado_android.restantes)
                + [
                    pasta for pasta in pastas_android(self.adb)
                    if pasta.pasta_base not in pastas_ja_vistas
                    and limpar_nome(pasta.nome) not in nomes_ja_vistos
                ]
            )
            pares = casar_jogos(do_pc, candidatos_android)
            planos: list[PlanoJogo] = []
            android_casados = set()
            pc_casados = set()
            for par in pares:
                android_casados.add(
                    (par.android.pacote, par.android.nome,
                     par.android.pasta_base)
                )
                pc_casados.add(
                    (par.pc.appid, par.pc.nome,
                     str(par.pc.pasta_instalacao or ""))
                )
                plano = PlanoJogo(par.pc.nome, par.pc, par.android)
                resultado_pc = localizar_save_pc_detalhado(par.pc)
                plano.save_pc = resultado_pc.save
                if plano.save_pc is None:
                    # Log nomeia onde procurou e o que achou.
                    for linha in resultado_pc.log:
                        progresso(f"{par.pc.nome} | PC: {linha}")
                    plano.estado = (
                        "nos dois lados — "
                        "save não encontrado no PC; pula"
                    )
                else:
                    resultado = localizar_save_android(
                        self.adb,
                        par.android,
                        par.pc.nome,
                        plano.save_pc.nomes_arquivos,
                    )
                    plano.save_android = resultado.save
                    if resultado.save is None:
                        for linha in resultado.log:
                            progresso(
                                f"{par.pc.nome} | Android: {linha}"
                            )
                    plano.estado = (
                        "nos dois lados — pronto para sincronizar"
                        if resultado.save
                        else f"nos dois lados — {resultado.motivo} Pula."
                    )
                planos.append(plano)
            # Só no Android (jogo reconhecido, sem par no PC): pula.
            for jogo in resultado_android.jogos:
                identidade = (jogo.pacote, jogo.nome, jogo.pasta_base)
                if identidade not in android_casados:
                    planos.append(
                        PlanoJogo(
                            jogo.nome, None, jogo,
                            estado=(
                                "só no Android — sem o jogo nas pastas "
                                "do PC; pula"
                            ),
                        )
                    )
            # Só no PC (pasta de jogo sem par no Android): pula.
            for jogo in do_pc:
                identidade = (
                    jogo.appid, jogo.nome,
                    str(jogo.pasta_instalacao or ""),
                )
                if identidade not in pc_casados:
                    planos.append(
                        PlanoJogo(
                            jogo.nome, jogo, None,
                            estado=(
                                "só no PC — sem o jogo no Android; pula"
                            ),
                        )
                    )
            return {
                "planos": planos,
                "total_pc": len(do_pc),
                "total_android": len(resultado_android.jogos),
            }

        self._rodar(trabalho, self._procura_terminou)

    def _nomes_companion(self) -> dict[str, str]:
        arquivo = PROGRAMA_DIR / "android_apps.json"
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if isinstance(dados, dict):
            return {str(k): str(v) for k, v in dados.items()}
        if isinstance(dados, list):
            return {
                str(item["pacote"]): str(item["nome"])
                for item in dados
                if isinstance(item, dict) and "pacote" in item and "nome" in item
            }
        return {}

    def _procura_terminou(self, resultado: dict) -> None:
        self.planos = resultado["planos"]
        prontos = sum(1 for plano in self.planos if plano.pronto)
        self.cartao_pc.setText(f"Jogos no PC: {resultado['total_pc']}")
        self.cartao_android.setText(
            f"Jogos no Android: {resultado['total_android']}"
        )
        self.cartao_prontos.setText(f"Prontos: {prontos}")
        self.lista.clear()
        for plano in self.planos:
            marca = "✓" if plano.pronto else "•"
            self.lista.addItem(f"{marca} {plano.titulo} — {plano.estado}")
            detalhe = plano.estado
            if plano.save_pc:
                detalhe += f" | PC: {plano.save_pc.caminho}"
            if plano.save_android:
                detalhe += f" | Android: {plano.save_android.caminho_remoto}"
            # Log curto: uma linha por jogo.
            self.registrar(f"{plano.titulo}: {detalhe}")
        self.estado.setText(
            f"Parado. {prontos} jogo(s) pronto(s) para sincronizar."
        )

    # ---------- partes 4, 5 e 6: sincronizar ----------
    def sincronizar(self) -> None:
        prontos = [plano for plano in self.planos if plano.pronto]
        if not prontos:
            self.estado.setText(
                "Nenhum jogo pronto. Aperte Procurar jogos de novo."
            )
            return

        def trabalho(progresso, perguntar):
            progresso(self._tentar_reconectar())
            linhas: list[str] = []
            sucessos = 0
            for plano in prontos:
                assert plano.save_pc and plano.save_android
                progresso(f"Sincronizando {plano.titulo}…")
                resultado = sincronizar_jogo(
                    jogo=plano.titulo,
                    pasta_pc=plano.save_pc.caminho,
                    pasta_remota_android=plano.save_android.caminho_remoto,
                    adb=self.adb,
                    programa_dir=PROGRAMA_DIR,
                    confirmar_conflito=lambda motivo, recomendacao, titulo=plano.titulo: perguntar(
                        f"{titulo}: {motivo}", recomendacao
                    ),
                    # Sem lista da varredura: o save do Android é
                    # relido e baixado fresco a cada sincronização.
                )
                for linha_detalhe in resultado.detalhe:
                    progresso(linha_detalhe)
                marca = "✓" if resultado.sucesso else "✗"
                linhas.append(f"{marca} {plano.titulo}: {resultado.motivo}")
                sucessos += int(resultado.sucesso)
            return {"linhas": linhas, "sucessos": sucessos, "total": len(prontos)}

        self._rodar(trabalho, self._sincronizacao_terminou)

    def _sincronizacao_terminou(self, resultado: dict) -> None:
        for linha in resultado["linhas"]:
            self.registrar(linha)
        if resultado["sucessos"] == resultado["total"]:
            self.estado.setText(
                f"✓ Sincronização deu certo: {resultado['sucessos']} jogo(s)."
            )
        else:
            self.estado.setText(
                f"✗ {resultado['sucessos']} de {resultado['total']} "
                "jogo(s) sincronizaram. Veja o registro."
            )


def main() -> int:
    app = QApplication(sys.argv)
    janela = JanelaPrincipal()
    janela.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
