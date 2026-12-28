import os
import tempfile
import time
import unittest
from pathlib import Path

from savebridge.atualizado import decidir, estado_local


class TestAtualizado(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.pc = self.raiz / "pc"
        self.android = self.raiz / "android"
        self.pc.mkdir()
        self.android.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def escrever(self, pasta, nome, conteudo, quando=None):
        caminho = pasta / nome
        caminho.write_bytes(conteudo)
        if quando is not None:
            os.utime(caminho, (quando, quando))
        return caminho

    def test_so_pc_mudou_substitui_sozinho(self):
        self.escrever(self.pc, "Profile1.sav", b"novo")
        self.escrever(self.android, "Profile1.sav", b"velho")
        manifesto = estado_local(self.android).hashes
        decisao = decidir(self.pc, self.android, manifesto)
        self.assertEqual(decisao.acao, "pc")

    def test_os_dois_mudaram_pergunta_com_recomendacao(self):
        agora = time.time()
        self.escrever(self.pc, "Profile1.sav", b"x" * 5000, agora)
        self.escrever(self.pc, "Profile2.sav", b"y" * 5000, agora)
        self.escrever(self.android, "Profile1.sav", b"z" * 10, agora - 3600)
        decisao = decidir(self.pc, self.android, {"outro.sav": "abc"})
        self.assertEqual(decisao.acao, "perguntar")
        self.assertEqual(decisao.recomendacao, "pc")
        self.assertIn("bytes", decisao.motivo)

    def test_lado_vazio_nunca_apaga_o_outro(self):
        self.escrever(self.android, "Save.bin", b"save")
        decisao = decidir(self.pc, self.android, None)
        self.assertEqual(decisao.acao, "android")

    def test_iguais_nada_a_fazer(self):
        self.escrever(self.pc, "Save.bin", b"igual")
        self.escrever(self.android, "Save.bin", b"igual")
        decisao = decidir(self.pc, self.android, None)
        self.assertEqual(decisao.acao, "nada")


if __name__ == "__main__":
    unittest.main()
