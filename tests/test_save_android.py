import fnmatch
import shlex
import unittest
from pathlib import PurePosixPath

from savebridge.jogos import JogoAndroid
from savebridge.save_android import localizar_save_android


class ADBSimulado:
    """ADB falso com uma árvore de arquivos em memória."""

    def __init__(self, arquivos, conectado=True):
        self.arquivos = set(arquivos)
        self.conectado = conectado
        self.pastas = set()
        for arquivo in self.arquivos:
            pai = PurePosixPath(arquivo).parent
            while str(pai) != "/":
                self.pastas.add(str(pai))
                pai = pai.parent

    def shell(self, comando, timeout=None):
        partes = shlex.split(comando)
        if partes[:2] == ["ls", "-1"]:
            pasta = partes[2]
            nomes = set()
            for caminho in self.pastas | self.arquivos:
                pai = str(PurePosixPath(caminho).parent)
                if pai == pasta:
                    nomes.add(PurePosixPath(caminho).name)
            return "\n".join(sorted(nomes))
        if partes[:2] == ["test", "-d"]:
            return "sim" if partes[2] in self.pastas else ""
        if partes and partes[0] == "find":
            base = partes[1]
            maxdepth = int(partes[partes.index("-maxdepth") + 1])
            tipo = None
            padrao = None
            if "-type" in partes:
                tipo = partes[partes.index("-type") + 1]
            if "-iname" in partes:
                padrao = partes[partes.index("-iname") + 1]
            padroes_pasta = [
                partes[i + 1]
                for i, parte in enumerate(partes)
                if parte == "-iname" and i + 1 < len(partes)
            ]
            universo = self.arquivos if tipo == "f" else self.pastas
            encontrados = []
            for caminho in sorted(universo):
                if caminho != base and not caminho.startswith(base + "/"):
                    continue
                relativo = caminho[len(base) :].strip("/")
                profundidade = 0 if not relativo else relativo.count("/") + 1
                if profundidade > maxdepth:
                    continue
                nome = PurePosixPath(caminho).name
                if tipo == "f" and padrao:
                    if not fnmatch.fnmatch(nome.lower(), padrao.lower()):
                        continue
                if tipo == "d" and padroes_pasta:
                    if not any(
                        fnmatch.fnmatch(nome.lower(), p.lower())
                        for p in padroes_pasta
                    ):
                        continue
                encontrados.append(caminho)
            return "\n".join(encontrados)
        return ""

    def pull(self, remoto, local):
        return False

    def push(self, local, remoto):
        return False


class TestSaveAndroid(unittest.TestCase):
    def test_hades_pelo_arquivo_igual_ao_pc(self):
        adb = ADBSimulado(
            [
                "/sdcard/Download/Hades_PC/Content/Game/Animations/a.sjson",
                "/sdcard/Download/Hades_PC/user/Documents/Saved Games/Hades/Profile1.sav",
                "/sdcard/Download/Hades_PC/user/Documents/Saved Games/Hades/Profile1.sjson",
                "/sdcard/Download/Hades_PC/user/Documents/Saved Games/Hades/activeProfile",
                "/sdcard/Android/data/com.shadow.hadesnativo/files/naruto.ini",
            ]
        )
        resultado = localizar_save_android(
            adb,
            JogoAndroid("com.shadow.hadesnativo", "Hades (PC nativo)"),
            "Hades",
            ["Profile1.sav", "Profile1.sjson"],
        )
        self.assertIsNotNone(resultado.save, resultado.motivo)
        self.assertEqual(
            resultado.save.caminho_remoto,
            "/sdcard/Download/Hades_PC/user/Documents/Saved Games/Hades",
        )
        self.assertIn("Profile1.sav", resultado.save.arquivos)

    def test_pasta_base_pela_sigla_dbfz(self):
        adb = ADBSimulado(
            [
                "/sdcard/Download/DBFZ/saves/Save.dat",
                "/sdcard/Download/DBFZ/game.bin",
            ]
        )
        resultado = localizar_save_android(
            adb,
            JogoAndroid(
                "com.shadow.dbfznativo", "DRAGON BALL FighterZ (PC nativo)"
            ),
            "DRAGON BALL FighterZ",
            ["Save.dat"],
        )
        self.assertIsNotNone(resultado.save, resultado.motivo)
        self.assertEqual(
            resultado.save.caminho_remoto, "/sdcard/Download/DBFZ/saves"
        )

    def test_pasta_com_mais_de_60_arquivos_nunca_eh_save(self):
        arquivos = ["/sdcard/Download/Hades_PC/Profile1.sav"]
        arquivos += [
            f"/sdcard/Download/Hades_PC/conteudo{i}.sav" for i in range(70)
        ]
        adb = ADBSimulado(arquivos)
        resultado = localizar_save_android(
            adb,
            JogoAndroid("com.shadow.hadesnativo", "Hades (PC nativo)"),
            "Hades",
            ["Profile1.sav"],
        )
        self.assertIsNone(resultado.save)

    def test_sem_adb_motivo_claro(self):
        adb = ADBSimulado([], conectado=False)
        resultado = localizar_save_android(
            adb, JogoAndroid("com.exemplo", "Hades"), "Hades", ["Profile1.sav"]
        )
        self.assertIsNone(resultado.save)
        self.assertIn("não conectado", resultado.motivo)


if __name__ == "__main__":
    unittest.main()


class TestSaveAndroidEditoraDiminutivo(unittest.TestCase):
    def test_saint_seiya_steamcloud_sem_nome_do_pc(self):
        adb = ADBSimulado(
            [
                "/sdcard/Android/data/com.shadow.ssss/files/SteamCloud/SSSS-SAVEDATA0",
                "/sdcard/Android/data/com.shadow.ssss/files/steam/remote/SSSS-SAVEDATA0",
                "/sdcard/Android/data/com.shadow.ssss/files/saves/save_meu",
            ]
        )
        resultado = localizar_save_android(
            adb,
            JogoAndroid("com.shadow.ssss", "Saint Seiya Soldiers Soul"),
            "Saint Seiya Soldiers' Soul",
            [],
        )
        self.assertIsNotNone(resultado.save, resultado.motivo)
        self.assertIn("SSSS-SAVEDATA0", resultado.save.arquivos)

    def test_fighterz_pasta_diminutiva_files_saves(self):
        adb = ADBSimulado(
            [
                "/sdcard/Download/DBFZ/files/saves/DBFZ.sav",
                "/sdcard/Android/data/com.shadow.dbfznativo/files/naruto.ini",
            ]
        )
        resultado = localizar_save_android(
            adb,
            JogoAndroid(
                "com.shadow.dbfznativo", "DRAGON BALL FighterZ (PC nativo)"
            ),
            "DRAGON BALL FighterZ",
            ["DBFZ.sav"],
        )
        self.assertIsNotNone(resultado.save, resultado.motivo)
        self.assertEqual(
            resultado.save.caminho_remoto,
            "/sdcard/Download/DBFZ/files/saves",
        )

    def test_log_nomeia_bases_quando_nao_acha(self):
        adb = ADBSimulado(
            ["/sdcard/Android/data/com.shadow.ssss/files/config.ini"]
        )
        resultado = localizar_save_android(
            adb,
            JogoAndroid("com.shadow.ssss", "Saint Seiya Soldiers Soul"),
            "Saint Seiya Soldiers' Soul",
            [],
        )
        self.assertIsNone(resultado.save)
        texto = "\n".join(resultado.log)
        self.assertIn("com.shadow.ssss", texto)
        self.assertIn("SSSS-SAVEDATA0", texto)
