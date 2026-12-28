import tempfile
import unittest
from pathlib import Path

from savebridge.jogos import JogoPC
from savebridge.save_pc import localizar_save_pc


class TestSavePC(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.documentos = self.raiz / "Documents"
        self.local = self.raiz / "Local"
        self.roaming = self.raiz / "Roaming"
        for pasta in (self.documentos, self.local, self.roaming):
            pasta.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def localizar(self, jogo, raizes_steam=None):
        return localizar_save_pc(
            jogo,
            raizes_steam=raizes_steam or [],
            documentos=self.documentos,
            appdata_local=self.local,
            appdata_roaming=self.roaming,
        )

    def test_steam_userdata_remote(self):
        steam = self.raiz / "Steam"
        remote = steam / "userdata" / "123" / "1145360" / "remote"
        remote.mkdir(parents=True)
        (remote / "Profile1.sav").write_bytes(b"save")
        jogo = JogoPC(1145360, "Hades", steam)
        resultado = self.localizar(jogo, [steam])
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado.caminho, remote)
        self.assertEqual(resultado.nomes_arquivos, ["Profile1.sav"])

    def test_saved_games_e_pasta_repetida_nunca_eh_save(self):
        hades = self.documentos / "Saved Games" / "Hades"
        repetida = hades / "Hades"
        repetida.mkdir(parents=True)
        (hades / "Profile1.sav").write_bytes(b"certo")
        (repetida / "Profile1.sav").write_bytes(b"errado")
        jogo = JogoPC(1145360, "Hades", self.raiz)
        resultado = self.localizar(jogo)
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado.caminho, hades)
        self.assertEqual(resultado.arquivos, ("Profile1.sav",))

    def test_sem_arquivo_de_save_nao_conta(self):
        pasta = self.documentos / "Saved Games" / "Hades"
        pasta.mkdir(parents=True)
        (pasta / "config.ini").write_text("x")
        (pasta / "pipelines.bin").write_bytes(b"cache")
        jogo = JogoPC(1145360, "Hades", self.raiz)
        self.assertIsNone(self.localizar(jogo))

    def test_appdata_padrao_absolum_e_renpy(self):
        absolum = self.local / "Absolum_SaveGame_Steam"
        absolum.mkdir()
        (absolum / "Save.bin").write_bytes(b"save")
        resultado = self.localizar(JogoPC(1904480, "Absolum", self.raiz))
        self.assertEqual(resultado.caminho, absolum)

        renpy = self.roaming / "RenPy" / "SlaythePrincess-1651597024"
        renpy.mkdir(parents=True)
        (renpy / "persistent").write_bytes(b"save")
        resultado = self.localizar(
            JogoPC(1989270, "Slay the Princess", self.raiz)
        )
        self.assertEqual(resultado.caminho, renpy)


if __name__ == "__main__":
    unittest.main()


class TestSavePCAppDataEditoraSigla(unittest.TestCase):
    def setUp(self):
        TestSavePC.setUp(self)

    def tearDown(self):
        TestSavePC.tearDown(self)

    def localizar(self, jogo, raizes_steam=None):
        return TestSavePC.localizar(self, jogo, raizes_steam)

    def test_fighterz_editora_bandai_saved_savegames(self):
        save = (
            self.local / "BANDAI NAMCO Entertainment"
            / "DRAGON BALL FighterZ" / "Saved" / "SaveGames"
        )
        save.mkdir(parents=True)
        (save / "DBFZ.sav").write_bytes(b"save")
        (save.parent.parent / "config.ini").write_text("x")
        resultado = self.localizar(
            JogoPC(None, "DRAGON BALL FighterZ", self.raiz)
        )
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado.caminho, save)

    def test_fighterz_sigla_dbfz_arc_system_works(self):
        save = self.roaming / "Arc System Works" / "DBFZ" / "savedata"
        save.mkdir(parents=True)
        (save / "Save.dat").write_bytes(b"save")
        resultado = self.localizar(
            JogoPC(None, "DRAGON BALL FighterZ", self.raiz)
        )
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado.caminho, save)

    def test_saint_seiya_locallow_bandainamco_ssss(self):
        locallow = self.raiz / "LocalLow"
        save = (
            locallow / "BandaiNamco" / "Saint Seiya Soldiers' Soul"
            / "SteamCloud"
        )
        save.mkdir(parents=True)
        (save / "SSSS-SAVEDATA0").write_bytes(b"save")
        resultado = self.localizar(
            JogoPC(None, "Saint Seiya Soldiers' Soul", self.raiz)
        )
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado.caminho, save)
        self.assertIn("SSSS-SAVEDATA0", resultado.nomes_arquivos)

    def test_saint_seiya_pasta_sigla_ssss_no_appdata(self):
        save = self.local / "SSSS" / "remote"
        save.mkdir(parents=True)
        (save / "SSSS-SAVEDATA0").write_bytes(b"save")
        resultado = self.localizar(
            JogoPC(None, "Saint Seiya Soldiers' Soul", self.raiz)
        )
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado.caminho, save)

    def test_log_nomeia_onde_procurou_quando_nao_acha(self):
        from savebridge.save_pc import localizar_save_pc_detalhado

        resultado = localizar_save_pc_detalhado(
            JogoPC(None, "DRAGON BALL FighterZ", self.raiz),
            raizes_steam=[],
            documentos=self.documentos,
            appdata_local=self.local,
            appdata_roaming=self.roaming,
        )
        self.assertIsNone(resultado.save)
        texto = "\n".join(resultado.log)
        self.assertIn("AppData/Local", texto)
        self.assertIn("AppData/Roaming", texto)
        self.assertIn("AppData/LocalLow", texto)
        self.assertIn("nenhum candidato", texto)
