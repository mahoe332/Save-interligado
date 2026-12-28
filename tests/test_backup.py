import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from savebridge.backup import criar_backup, listar_backups


class TestBackup(unittest.TestCase):
    def test_maximo_tres_e_apaga_o_mais_velho(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            origem = raiz / "save"
            origem.mkdir()
            programa = raiz / "programa"
            inicio = datetime(2026, 12, 28, 0, 0, 0)
            criados = []
            for indice in range(4):
                (origem / "Profile1.sav").write_bytes(
                    f"versao {indice}".encode()
                )
                backup = criar_backup(
                    origem,
                    programa,
                    "Hades",
                    "pc",
                    agora=inicio + timedelta(minutes=indice),
                )
                self.assertIsNotNone(backup)
                criados.append(backup)
            restantes = listar_backups(programa, "Hades", "pc")
            self.assertEqual(len(restantes), 3)
            self.assertNotIn(criados[0], restantes)
            self.assertEqual(
                restantes[0].parent,
                programa / "backups" / "pc" / "hades",
            )
            conteudo = (restantes[0] / "Profile1.sav").read_bytes()
            self.assertEqual(conteudo, b"versao 3")

    def test_lado_vazio_nao_cria_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            origem = raiz / "vazio"
            origem.mkdir()
            backup = criar_backup(origem, raiz / "programa", "Hades", "mobile")
            self.assertIsNone(backup)
            self.assertEqual(
                listar_backups(raiz / "programa", "Hades", "mobile"), []
            )


if __name__ == "__main__":
    unittest.main()
