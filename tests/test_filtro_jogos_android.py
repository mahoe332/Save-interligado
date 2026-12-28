import shlex
import unittest
from pathlib import Path

from savebridge.jogos import (
    JogoPC,
    casar_jogos,
    eh_pacote_de_jogo,
    jogos_android,
)

PACOTES = [
    # Jogos / recompilados
    "com.shadow.hadesnativo",
    "com.shadow.dbfznativo",
    "com.shadow.ssss",
    "com.naruto.storm4nativo",
    "com.playdigious.absolum",
    "su.viende.slaytheprincess",  # port sem categoria: só casa na Steam
    # Não são jogos
    "com.shadow.hub",
    "com.whatsapp",
    "com.instagram.android",
    "eu.kanade.tachiyomi.extension.all.mangadex",
    "br.gov.meugovbr",
    "com.revolut.revolut",
    "com.google.android.apps.walletnfcrel",
]

DUMPSYS = """
Package [com.playdigious.absolum] (abc):
  applicationLabel=Absolum
  category=0
Package [com.whatsapp] (def):
  applicationLabel=WhatsApp
  category=4
Package [com.shadow.hadesnativo] (ghi):
  flags=[ HAS_CODE LARGE_HEAP ]
"""


class ADBSimulado:
    conectado = True

    def shell(self, comando: str, timeout=None) -> str:
        if comando == "pm list packages -3":
            return "\n".join(f"package:{p}" for p in PACOTES)
        if comando == "dumpsys package packages":
            return DUMPSYS
        partes = shlex.split(comando)
        if partes[:2] == ["ls", "-1"]:
            pastas = {
                "/sdcard": ["Android", "DCIM", "Download", "Documents",
                            "NARUTO STORM 4", "WhatsApp"],
                "/sdcard/Download": ["DBFZ", "Hades_PC", "fotos"],
                "/sdcard/Documents": ["Saved Games", "trabalho"],
                "/sdcard/Games": [],
            }
            return "\n".join(pastas.get(partes[2], []))
        if partes[:1] == ["find"]:
            raiz = partes[1]
            if "-type" in partes and partes[partes.index("-type") + 1] == "f":
                arquivos = {
                    "/sdcard/Download": ["/sdcard/Download/DBFZ/save.sav"],
                }
                return "\n".join(arquivos.get(raiz, []))
            marcadores = {
                "/sdcard": ["/sdcard/NARUTO STORM 4/savedata"],
                "/sdcard/Download": [
                    "/sdcard/Download/Hades_PC/user/Documents/Saved Games",
                ],
                "/sdcard/Documents": ["/sdcard/Documents/Saved Games"],
                "/sdcard/Games": [],
            }
            return "\n".join(marcadores.get(raiz, []))
        return ""


class TestFiltroJogosAndroid(unittest.TestCase):
    def test_so_jogos_entram_na_lista(self):
        resultado = jogos_android(ADBSimulado())
        nomes = {jogo.pacote or jogo.nome for jogo in resultado.jogos}
        self.assertEqual(
            nomes,
            {
                "com.shadow.hadesnativo",
                "com.shadow.dbfznativo",
                "com.shadow.ssss",
                "com.naruto.storm4nativo",
                "com.playdigious.absolum",
            },
        )
        # Pastas DBFZ e NARUTO STORM 4 grudam nos pacotes deles.
        por_pacote = {j.pacote: j for j in resultado.jogos}
        self.assertEqual(
            por_pacote["com.shadow.dbfznativo"].pasta_base,
            "/sdcard/Download/DBFZ",
        )
        self.assertEqual(
            por_pacote["com.naruto.storm4nativo"].pasta_base,
            "/sdcard/NARUTO STORM 4",
        )
        self.assertEqual(resultado.total_apps, len(PACOTES))
        self.assertIn("de 13 apps", resultado.motivo)
        # App comum não é jogo; fica só nos restantes internos.
        restantes = {jogo.pacote for jogo in resultado.restantes}
        self.assertIn("com.whatsapp", restantes)
        self.assertIn("com.shadow.hub", restantes)
        self.assertIn("su.viende.slaytheprincess", restantes)

    def test_pasta_gruda_no_jogo_do_pacote(self):
        resultado = jogos_android(ADBSimulado())
        hades = next(
            j for j in resultado.jogos
            if j.pacote == "com.shadow.hadesnativo"
        )
        self.assertEqual(hades.pasta_base, "/sdcard/Download/Hades_PC")

    def test_casamento_promove_jogo_nao_reconhecido(self):
        resultado = jogos_android(ADBSimulado())
        pc = [
            JogoPC(1904480, "Absolum", Path(".")),
            JogoPC(1989270, "Slay the Princess — The Pristine Cut",
                   Path(".")),
            JogoPC(1145360, "Hades", Path(".")),
            JogoPC(349040, "NARUTO SHIPPUDEN: Ultimate Ninja STORM 4",
                   Path(".")),
        ]
        pares = casar_jogos(
            pc, list(resultado.jogos) + list(resultado.restantes)
        )
        self.assertEqual(
            {par.pc.nome for par in pares},
            {"Absolum", "Slay the Princess — The Pristine Cut", "Hades",
             "NARUTO SHIPPUDEN: Ultimate Ninja STORM 4"},
        )

    def test_pacote_comum_nao_e_jogo(self):
        for pacote in (
            "com.whatsapp",
            "eu.kanade.tachiyomi.extension.all.mangadex",
            "br.gov.meugovbr",
            "com.shadow.hub",
            "com.epicgames.portal",
        ):
            self.assertIsNone(eh_pacote_de_jogo(pacote), pacote)
        self.assertIsNotNone(eh_pacote_de_jogo("com.shadow.ssss"))
        self.assertIsNotNone(eh_pacote_de_jogo("com.hades.port"))


if __name__ == "__main__":
    unittest.main()
