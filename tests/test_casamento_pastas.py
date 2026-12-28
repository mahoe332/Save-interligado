"""Casamento por pasta: PC (Steam common/D:\\Games) x Android.

Jogo presente nos dois lados casa e segue para o save; só num lado
não casa (a GUI mostra só-PC/só-Android e pula).
"""

import shlex
import tempfile
import unittest
from pathlib import Path

from savebridge.jogos import (
    casar_jogos,
    jogos_pc,
    pastas_android,
    pastas_jogos_pc,
)
from savebridge.save_pc import localizar_save_pc


class ADBPastas:
    conectado = True

    def shell(self, comando: str, timeout=None) -> str:
        partes = shlex.split(comando)
        if partes[:2] == ["ls", "-1"]:
            pastas = {
                "/sdcard": ["Android", "DCIM", "Download", "Documents",
                            "NARUTO STORM 4", "WhatsApp"],
                "/sdcard/Download": [
                    "DBFZ", "Hades_PC", "JCCH18",
                    "Saint Seiya Soldiers Soul", "fotos da familia",
                ],
                "/sdcard/Documents": ["Saved Games", "trabalho"],
                "/sdcard/Games": ["Absolum"],
            }
            return "\n".join(pastas.get(partes[2], []))
        return ""


def _criar_pastas_pc(raiz: Path) -> tuple[Path, Path, Path]:
    steam_common = raiz / "SteamLibrary" / "steamapps" / "common"
    games = raiz / "Games"
    c_common = raiz / "Steam" / "steamapps" / "common"
    for pasta in (
        steam_common / "Hades",
        steam_common / "Steamworks Shared",
        games / "DRAGON BALL FighterZ",
        games / "Saint Seiya Soldiers' Soul",
        games / "Jogo So No PC",
        c_common / "Absolum",
        c_common / "Hades",  # duplicado: não entra duas vezes
    ):
        pasta.mkdir(parents=True)
    # Save dentro da pasta do jogo fora da Steam.
    savedata = games / "DRAGON BALL FighterZ" / "savedata"
    savedata.mkdir()
    (savedata / "save.bin").write_bytes(b"save")
    return steam_common, games, c_common


class TestCasamentoPorPasta(unittest.TestCase):
    def test_pastas_pc_listam_jogos_sem_duplicar(self):
        with tempfile.TemporaryDirectory() as tmp:
            raizes = _criar_pastas_pc(Path(tmp))
            jogos = pastas_jogos_pc(list(raizes), raizes_steam=[])
            nomes = {jogo.nome for jogo in jogos}
            self.assertEqual(
                nomes,
                {"Hades", "DRAGON BALL FighterZ",
                 "Saint Seiya Soldiers' Soul", "Jogo So No PC",
                 "Absolum"},
            )
            # Sem manifesto: sem AppID, mas com a pasta de instalação.
            self.assertTrue(all(jogo.appid is None for jogo in jogos))
            self.assertTrue(
                all(jogo.pasta_instalacao for jogo in jogos)
            )

    def test_casa_pasta_pc_com_pasta_android(self):
        with tempfile.TemporaryDirectory() as tmp:
            raizes = _criar_pastas_pc(Path(tmp))
            do_pc = jogos_pc(raizes=[], raizes_pastas=list(raizes))
            do_android = pastas_android(ADBPastas())
            pares = casar_jogos(do_pc, do_android)
            casados = {
                (par.pc.nome, par.android.nome) for par in pares
            }
            self.assertEqual(
                casados,
                {
                    # Hades_PC (enfeite) casa com a pasta Hades.
                    ("Hades", "Hades_PC"),
                    # Sigla DBFZ casa com DRAGON BALL FighterZ.
                    ("DRAGON BALL FighterZ", "DBFZ"),
                    ("Saint Seiya Soldiers' Soul",
                     "Saint Seiya Soldiers Soul"),
                    ("Absolum", "Absolum"),
                },
            )
            # Só num lado não casa: a GUI mostra e pula.
            nomes_pc = {par.pc.nome for par in pares}
            self.assertNotIn("Jogo So No PC", nomes_pc)
            nomes_android = {par.android.nome for par in pares}
            self.assertNotIn("JCCH18", nomes_android)
            self.assertNotIn("fotos da familia", nomes_android)
            # Pasta comum do aparelho nem candidata é.
            candidatos = {jogo.nome for jogo in do_android}
            self.assertNotIn("WhatsApp", candidatos)
            self.assertNotIn("DCIM", candidatos)
            self.assertNotIn("Saved Games", candidatos)

    def test_dois_jogos_so_pasta_nao_se_bloqueiam(self):
        # AppID None dos dois: identidade é nome+pasta, não None.
        with tempfile.TemporaryDirectory() as tmp:
            raizes = _criar_pastas_pc(Path(tmp))
            do_pc = jogos_pc(raizes=[], raizes_pastas=list(raizes))
            pares = casar_jogos(do_pc, pastas_android(ADBPastas()))
            self.assertEqual(len(pares), 4)

    def test_save_dentro_da_pasta_do_jogo_no_pc(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            raizes = _criar_pastas_pc(raiz)
            do_pc = jogos_pc(raizes=[], raizes_pastas=list(raizes))
            fighterz = next(
                jogo for jogo in do_pc
                if jogo.nome == "DRAGON BALL FighterZ"
            )
            save = localizar_save_pc(
                fighterz,
                raizes_steam=[],
                documentos=raiz / "Documents",
                appdata_local=raiz / "Local",
                appdata_roaming=raiz / "Roaming",
            )
            self.assertIsNotNone(save)
            self.assertEqual(save.caminho.name, "savedata")
            self.assertEqual(save.arquivos, ("save.bin",))


if __name__ == "__main__":
    unittest.main()
