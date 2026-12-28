"""Diminutivo/sigla casa nos dois sentidos, sem casar jogo errado."""

import unittest
from pathlib import Path

from savebridge.jogos import JogoAndroid, JogoPC, pontuar_par


def pc(nome):
    return JogoPC(appid=None, nome=nome, biblioteca=Path("."))


def android(nome, pacote=""):
    return JogoAndroid(pacote=pacote, nome=nome)


class TestDiminutivos(unittest.TestCase):
    def test_apelidos_conhecidos_dos_dois_lados(self):
        pares = [
            ("DRAGON BALL FighterZ", "DBFZ"),
            ("DBFZ", "DRAGON BALL FighterZ (PC nativo)"),
            ("Saint Seiya Soldiers' Soul", "SSSS"),
            ("SSSS", "Saint Seiya Soldiers Soul"),
            ("NARUTO SHIPPUDEN: Ultimate Ninja STORM 4", "narutostorm4"),
            ("Hades", "Hades_PC"),
            ("Hades", "hadespc"),
        ]
        for nome_pc, nome_android in pares:
            with self.subTest(pc=nome_pc, android=nome_android):
                confianca, _ = pontuar_par(pc(nome_pc), android(nome_android))
                self.assertGreaterEqual(confianca, 0.80)

    def test_sigla_no_pacote(self):
        confianca, _ = pontuar_par(
            pc("Saint Seiya Soldiers' Soul"),
            android("com.shadow.ssss", "com.shadow.ssss"),
        )
        self.assertGreaterEqual(confianca, 0.80)

    def test_sequencia_nao_pega_base(self):
        for nome_pc, nome_android in [
            ("Hades II", "Hades"),
            ("Hades", "Hades II"),
            ("NARUTO SHIPPUDEN: Ultimate Ninja STORM 4",
             "Naruto Storm 3"),
        ]:
            with self.subTest(pc=nome_pc, android=nome_android):
                confianca, _ = pontuar_par(pc(nome_pc), android(nome_android))
                self.assertEqual(confianca, 0.0)

    def test_palavra_solta_nao_casa_titulo_longo(self):
        confianca, _ = pontuar_par(
            pc("Shadow of the Tomb Raider"), android("Shadow")
        )
        self.assertEqual(confianca, 0.0)

    def test_tokens_principais_ignora_genericas(self):
        confianca, _ = pontuar_par(
            pc("Slay the Princess — The Pristine Cut"),
            android("Slay the Princess"),
        )
        self.assertGreaterEqual(confianca, 0.80)


if __name__ == "__main__":
    unittest.main()
