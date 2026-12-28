import tempfile
import unittest
from pathlib import Path

from savebridge.jogos import JogoAndroid, JogoPC, casar_jogos
from savebridge.substituir import TransferenciaIncompleta, substituir_local


class TestJogosESubstituir(unittest.TestCase):
    def test_casa_nome_limpo_sem_enfeite(self):
        pc = [
            JogoPC(1145360, "Hades", Path(".")),
            JogoPC(349040, "NARUTO SHIPPUDEN: Ultimate Ninja STORM 4", Path(".")),
        ]
        android = [
            JogoAndroid("com.shadow.hadesnativo", "Hades (PC nativo)"),
            JogoAndroid("com.naruto.storm4nativo", "Naruto Storm 4 (PC nativo)"),
        ]
        pares = casar_jogos(pc, android)
        self.assertEqual(len(pares), 2)

    def test_substituir_local_troca_pasta_inteira(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            origem = raiz / "origem"
            destino = raiz / "destino"
            origem.mkdir()
            destino.mkdir()
            (origem / "Profile1.sav").write_bytes(b"novo")
            (destino / "Profile1.sav").write_bytes(b"velho")
            (destino / "Profile2.sav").write_bytes(b"sobra")
            (destino / "config.ini").write_text("fica")
            substituir_local(origem, destino)
            self.assertEqual((destino / "Profile1.sav").read_bytes(), b"novo")
            self.assertFalse((destino / "Profile2.sav").exists())
            self.assertFalse((destino / "config.ini").exists())
            # Backup dentro da pasta de destino, com o conteúdo antigo.
            backups = [d for d in destino.iterdir()
                       if d.name.startswith("backup-")]
            self.assertEqual(len(backups), 1)
            self.assertEqual(
                (backups[0] / "Profile1.sav").read_bytes(), b"velho")
            self.assertEqual(
                (backups[0] / "Profile2.sav").read_bytes(), b"sobra")

    def test_origem_vazia_nunca_apaga(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            origem = raiz / "origem"
            destino = raiz / "destino"
            origem.mkdir()
            destino.mkdir()
            (destino / "Save.bin").write_bytes(b"save")
            with self.assertRaises(TransferenciaIncompleta):
                substituir_local(origem, destino)
            self.assertTrue((destino / "Save.bin").exists())


if __name__ == "__main__":
    unittest.main()


import hashlib
import shlex
import shutil

from savebridge.substituir import sincronizar_jogo


class ADBSimulado:
    """Android falso: pasta remota é uma pasta local de verdade."""

    conectado = True

    def __init__(self, raiz_remota: Path) -> None:
        self.raiz = raiz_remota

    def _local(self, remoto: str) -> Path:
        return self.raiz / remoto.lstrip("/")

    def shell(self, comando: str, timeout=None) -> str:
        partes = [p for p in shlex.split(comando)
                  if not p.startswith("2>")]
        if partes[:1] == ["find"]:
            pasta = self._local(partes[1])
            if not pasta.is_dir():
                return ""
            return "\n".join(
                "/" + caminho.relative_to(self.raiz).as_posix()
                for caminho in sorted(pasta.rglob("*"))
                if caminho.is_file()
            )
        if partes[:1] == ["sha256sum"]:
            caminho = self._local(partes[1])
            if not caminho.is_file():
                return ""
            digest = hashlib.sha256(caminho.read_bytes()).hexdigest()
            return f"{digest}  {partes[1]}"
        if partes[:2] == ["mkdir", "-p"]:
            self._local(partes[2]).mkdir(parents=True, exist_ok=True)
            return ""
        if partes[:2] == ["rm", "-f"]:
            self._local(partes[2]).unlink(missing_ok=True)
            return ""
        if partes[:2] == ["rm", "-rf"]:
            for alvo_remoto in partes[2:]:
                alvo = self._local(alvo_remoto)
                if alvo.is_dir():
                    shutil.rmtree(alvo)
                else:
                    alvo.unlink(missing_ok=True)
            return ""
        if partes[:1] == ["ls"]:
            pasta = self._local(partes[-1])
            if not pasta.is_dir():
                return ""
            nomes = sorted(item.name for item in pasta.iterdir())
            if "-1a" in partes:
                nomes = [".", ".."] + nomes
            return "\n".join(nomes)
        if partes[:1] == ["stat"]:
            caminho = self._local(partes[-1])
            if not caminho.exists():
                return ""
            return str(int(caminho.stat().st_mtime))
        return ""

    def pull(self, remoto, local) -> bool:
        origem = self._local(remoto)
        if origem.is_dir():
            shutil.copytree(origem, local)
            return True
        if not origem.is_file():
            return False
        Path(local).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(origem, local)
        return True

    def push(self, local, remoto) -> bool:
        destino = self._local(remoto)
        destino.parent.mkdir(parents=True, exist_ok=True)
        if Path(local).is_dir():
            shutil.copytree(local, destino)
        else:
            shutil.copy2(local, destino)
        return True


class TestSaveNovoDepoisDoManifesto(unittest.TestCase):
    def test_segunda_sincronizacao_traz_save_novo_do_android(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta_pc = raiz / "pc" / "Hades"
            pasta_pc.mkdir(parents=True)
            (pasta_pc / "Profile1.sav").write_bytes(b"save-velho")
            remoto = raiz / "android" / "sdcard" / "Hades_PC" / "Hades"
            remoto.mkdir(parents=True)
            (remoto / "Profile1.sav").write_bytes(b"save-velho")
            adb = ADBSimulado(raiz / "android")
            programa = raiz / "programa"

            primeira = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android="/sdcard/Hades_PC/Hades",
                adb=adb, programa_dir=programa,
                confirmar_conflito=lambda motivo, rec: None,
            )
            self.assertTrue(primeira.sucesso)
            self.assertEqual(primeira.direcao, "nada")
            self.assertTrue(
                any("Passo 1 de 4" in linha for linha in primeira.detalhe)
            )

            # Save novo feito no Android depois do manifesto.
            (remoto / "Profile1.sav").write_bytes(b"save-novo-mais-longo")
            segunda = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android="/sdcard/Hades_PC/Hades",
                adb=adb, programa_dir=programa,
                confirmar_conflito=lambda motivo, rec: "android",
            )
            self.assertTrue(segunda.sucesso)
            self.assertEqual(segunda.direcao, "android_para_pc")
            self.assertEqual(
                (pasta_pc / "Profile1.sav").read_bytes(),
                b"save-novo-mais-longo",
            )
            detalhe = "\n".join(segunda.detalhe)
            self.assertIn("Android (baixado agora): Profile1.sav", detalhe)
            self.assertIn("Passo 4 de 4", detalhe)
            self.assertIn("hash conferido", detalhe)
            self.assertIn("Direção: android_para_pc", detalhe)

    def test_casa_pelo_pacote_sem_nome_do_app(self):
        pc = [
            JogoPC(1904480, "Absolum", Path(".")),
            JogoPC(1989270, "Slay the Princess — The Pristine Cut", Path(".")),
            JogoPC(349040, "NARUTO SHIPPUDEN: Ultimate Ninja STORM 4", Path(".")),
            JogoPC(1145360, "Hades", Path(".")),
            JogoPC(1145350, "Hades II", Path(".")),
        ]
        # dumpsys sem rótulo: nome = pacote.
        android = [
            JogoAndroid("com.playdigious.absolum", "com.playdigious.absolum"),
            JogoAndroid("su.viende.slaytheprincess", "su.viende.slaytheprincess"),
            JogoAndroid("com.naruto.storm4nativo", "com.naruto.storm4nativo"),
            JogoAndroid("com.shadow.hadesnativo", "com.shadow.hadesnativo"),
            JogoAndroid("com.shadow.ssss", "com.shadow.ssss"),
        ]
        pares = casar_jogos(pc, android)
        casados = {par.pc.nome for par in pares}
        self.assertEqual(
            casados,
            {"Absolum", "Slay the Princess — The Pristine Cut",
             "NARUTO SHIPPUDEN: Ultimate Ninja STORM 4", "Hades"},
        )


class TestSubstituicaoForcadaSavesIguais(unittest.TestCase):
    def _cenario(self, raiz: Path):
        pasta_pc = raiz / "pc" / "Hades"
        pasta_pc.mkdir(parents=True)
        (pasta_pc / "Profile1.sav").write_bytes(b"save-igual")
        remoto = raiz / "android" / "sdcard" / "Hades_PC" / "Hades"
        remoto.mkdir(parents=True)
        (remoto / "Profile1.sav").write_bytes(b"save-igual")
        return pasta_pc, remoto, ADBSimulado(raiz / "android"), raiz / "programa"

    def test_pc_substitui_android_mesmo_com_saves_iguais(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta_pc, remoto, adb, programa = self._cenario(Path(tmp))
            perguntas = []
            resultado = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android="/sdcard/Hades_PC/Hades",
                adb=adb, programa_dir=programa,
                confirmar_conflito=lambda motivo, rec: (
                    perguntas.append(motivo) or "pc"
                ),
            )
            self.assertEqual(len(perguntas), 1)
            self.assertIn("iguais", perguntas[0])
            self.assertTrue(resultado.sucesso)
            self.assertEqual(resultado.direcao, "pc_para_android")
            # Backup dentro da pasta de save do Android (destino).
            self.assertEqual(len(resultado.backups), 1)
            backup_remoto = remoto / resultado.backups[0].name
            self.assertTrue(backup_remoto.name.startswith("backup-"))
            self.assertEqual(
                (backup_remoto / "Profile1.sav").read_bytes(), b"save-igual"
            )
            self.assertEqual(
                (remoto / "Profile1.sav").read_bytes(), b"save-igual"
            )
            detalhe = "\n".join(resultado.detalhe)
            self.assertIn(
                "Passo 1 de 4 — escolha: save do PC", detalhe
            )

    def test_android_substitui_pc_mesmo_com_saves_iguais(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta_pc, remoto, adb, programa = self._cenario(Path(tmp))
            resultado = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android="/sdcard/Hades_PC/Hades",
                adb=adb, programa_dir=programa,
                confirmar_conflito=lambda motivo, rec: "android",
            )
            self.assertTrue(resultado.sucesso)
            self.assertEqual(resultado.direcao, "android_para_pc")
            self.assertEqual(len(resultado.backups), 1)
            self.assertEqual(resultado.backups[0].parent, pasta_pc)
            self.assertEqual(
                (resultado.backups[0] / "Profile1.sav").read_bytes(),
                b"save-igual",
            )
            self.assertIn(
                "Passo 1 de 4 — escolha: save do Android",
                "\n".join(resultado.detalhe),
            )

    def test_cancelar_com_saves_iguais_nao_faz_nada(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta_pc, remoto, adb, programa = self._cenario(Path(tmp))
            resultado = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android="/sdcard/Hades_PC/Hades",
                adb=adb, programa_dir=programa,
                confirmar_conflito=lambda motivo, rec: None,
            )
            self.assertTrue(resultado.sucesso)
            self.assertEqual(resultado.direcao, "nada")
            self.assertEqual(resultado.backups, ())
            self.assertIn(
                "escolha: não fazer nada", "\n".join(resultado.detalhe)
            )
            self.assertFalse(
                any(d.name.startswith("backup-") for d in remoto.iterdir())
            )
            self.assertFalse(
                any(d.name.startswith("backup-") for d in pasta_pc.iterdir())
            )


class TestTrocaPastaInteira(unittest.TestCase):
    def test_pc_substitui_pasta_inteira_do_android(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta_pc = raiz / "pc" / "Saved Games" / "Hades"
            pasta_pc.mkdir(parents=True)
            (pasta_pc / "Profile1.sav").write_bytes(b"save-pc")
            (pasta_pc / "Profile1.sjson").write_bytes(b"{}")
            remoto = (raiz / "android" / "sdcard" / "Download"
                      / "Hades_PC" / "user" / "Documents"
                      / "Saved Games" / "Hades")
            remoto.mkdir(parents=True)
            (remoto / "Profile1.sav").write_bytes(b"save-android-velho")
            (remoto / "Profile2.sav").write_bytes(b"sobra")
            (remoto / "Hades.log").write_text("log velho")
            adb = ADBSimulado(raiz / "android")
            resultado = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android=(
                    "/sdcard/Download/Hades_PC/user/Documents"
                    "/Saved Games/Hades"
                ),
                adb=adb, programa_dir=raiz / "programa",
                confirmar_conflito=lambda motivo, rec: "pc",
            )
            self.assertTrue(resultado.sucesso, resultado.motivo)
            self.assertEqual(resultado.direcao, "pc_para_android")
            # Conteúdo apagado e arquivos do PC colados; a sobra e o
            # log saíram do topo e ficaram só no backup interno.
            nomes = sorted(p.name for p in remoto.iterdir())
            self.assertIn("Profile1.sav", nomes)
            self.assertIn("Profile1.sjson", nomes)
            self.assertNotIn("Profile2.sav", nomes)
            self.assertNotIn("Hades.log", nomes)
            backups = [n for n in nomes if n.startswith("backup-")]
            self.assertEqual(len(backups), 1)
            self.assertEqual(
                (remoto / backups[0] / "Profile2.sav").read_bytes(),
                b"sobra",
            )
            self.assertEqual(
                (remoto / "Profile1.sav").read_bytes(), b"save-pc"
            )
            self.assertIn("Passo 2 de 4", "\n".join(resultado.detalhe))
            self.assertIn("Passo 3 de 4", "\n".join(resultado.detalhe))
            self.assertIn("Passo 4 de 4", "\n".join(resultado.detalhe))

    def test_android_substitui_pasta_inteira_do_pc(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta_pc = raiz / "pc" / "Saved Games" / "Hades"
            pasta_pc.mkdir(parents=True)
            (pasta_pc / "Profile1.sav").write_bytes(b"save-pc-velho")
            (pasta_pc / "config.ini").write_text("sai na troca inteira")
            remoto = raiz / "android" / "sdcard" / "Hades_PC" / "Hades"
            remoto.mkdir(parents=True)
            (remoto / "Profile1.sav").write_bytes(b"save-android-novo")
            adb = ADBSimulado(raiz / "android")
            resultado = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android="/sdcard/Hades_PC/Hades",
                adb=adb, programa_dir=raiz / "programa",
                confirmar_conflito=lambda motivo, rec: "android",
            )
            self.assertTrue(resultado.sucesso, resultado.motivo)
            self.assertEqual(resultado.direcao, "android_para_pc")
            nomes = sorted(p.name for p in pasta_pc.iterdir())
            self.assertIn("Profile1.sav", nomes)
            self.assertNotIn("config.ini", nomes)
            backups = [n for n in nomes if n.startswith("backup-")]
            self.assertEqual(len(backups), 1)
            self.assertEqual(
                (pasta_pc / backups[0] / "config.ini").read_text(),
                "sai na troca inteira",
            )
            self.assertEqual(
                (pasta_pc / "Profile1.sav").read_bytes(),
                b"save-android-novo",
            )

    def test_pasta_remota_rasa_nunca_apaga(self):
        from savebridge.substituir import enviar_android
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta_pc = raiz / "pc" / "Hades"
            pasta_pc.mkdir(parents=True)
            (pasta_pc / "Profile1.sav").write_bytes(b"save")
            adb = ADBSimulado(raiz / "android")
            with self.assertRaises(TransferenciaIncompleta):
                enviar_android(adb, pasta_pc, "/sdcard/Download")


class TestFluxoQuatroPassos(unittest.TestCase):
    def test_fluxo_completo_pc_para_android(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta_pc = raiz / "pc" / "Saved Games" / "Hades"
            (pasta_pc / "slots").mkdir(parents=True)
            (pasta_pc / "Profile1.sav").write_bytes(b"save-pc-novo")
            (pasta_pc / "slots" / "slot1.save").write_bytes(b"slot")
            # Aninhada com o mesmo nome: sujeira, nunca viaja.
            (pasta_pc / "hades").mkdir()
            (pasta_pc / "hades" / "Profile1.sav").write_bytes(b"sujeira")
            remoto = (raiz / "android" / "sdcard" / "Download"
                      / "Hades_PC" / "Saved Games" / "Hades")
            remoto.mkdir(parents=True)
            (remoto / "Profile1.sav").write_bytes(b"save-android")
            # Três backups velhos já dentro da pasta de save.
            for dia in ("20261220", "20261221", "20261222"):
                velho = remoto / f"backup-{dia}-000000"
                velho.mkdir()
                (velho / "Profile1.sav").write_bytes(b"backup-velho")
            adb = ADBSimulado(raiz / "android")
            perguntas = []
            resultado = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android=(
                    "/sdcard/Download/Hades_PC/Saved Games/Hades"
                ),
                adb=adb, programa_dir=raiz / "programa",
                confirmar_conflito=lambda motivo, rec: (
                    perguntas.append((motivo, rec)) or "pc"
                ),
            )
            self.assertTrue(resultado.sucesso, resultado.motivo)
            # Passo 1: sempre pergunta, com recomendação.
            self.assertEqual(len(perguntas), 1)
            self.assertIn("Qual save você quer?", perguntas[0][0])
            # Passos nomeados e na ordem 1-2-3-4.
            detalhe = "\n".join(resultado.detalhe)
            posicoes = [detalhe.index(f"Passo {n} de 4") for n in (1, 2, 3, 4)]
            self.assertEqual(posicoes, sorted(posicoes))
            # Arquivos colados, subpasta legítima junto, nada aninhado.
            self.assertEqual(
                (remoto / "Profile1.sav").read_bytes(), b"save-pc-novo")
            self.assertEqual(
                (remoto / "slots" / "slot1.save").read_bytes(), b"slot")
            self.assertFalse((remoto / "hades").exists())
            self.assertFalse((remoto / "Hades").exists())
            # Máximo 3 backups dentro; o mais velho saiu, o novo ficou
            # com o conteúdo que estava no Android.
            backups = sorted(
                d.name for d in remoto.iterdir()
                if d.name.startswith("backup-")
            )
            self.assertEqual(len(backups), 3)
            self.assertNotIn("backup-20261220-000000", backups)
            novo = [b for b in backups if b not in (
                "backup-20261221-000000", "backup-20261222-000000")][0]
            self.assertEqual(
                (remoto / novo / "Profile1.sav").read_bytes(),
                b"save-android",
            )

    def test_backup_interno_nao_e_save_na_proxima_rodada(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta_pc = raiz / "pc" / "Hades"
            pasta_pc.mkdir(parents=True)
            (pasta_pc / "Profile1.sav").write_bytes(b"igual")
            remoto = raiz / "android" / "sdcard" / "Hades_PC" / "Hades"
            (remoto / "backup-20261222-000000").mkdir(parents=True)
            (remoto / "Profile1.sav").write_bytes(b"igual")
            (remoto / "backup-20261222-000000" / "Profile1.sav").write_bytes(
                b"outro")
            adb = ADBSimulado(raiz / "android")
            resultado = sincronizar_jogo(
                jogo="Hades", pasta_pc=pasta_pc,
                pasta_remota_android="/sdcard/Hades_PC/Hades",
                adb=adb, programa_dir=raiz / "programa",
                confirmar_conflito=lambda motivo, rec: "android",
            )
            self.assertTrue(resultado.sucesso, resultado.motivo)
            # Só o save de verdade foi colado no PC; backup ficou lá
            # e o backup novo do PC guarda o conteúdo anterior.
            self.assertEqual(
                (pasta_pc / "Profile1.sav").read_bytes(), b"igual")
            self.assertFalse(
                (pasta_pc / "backup-20261222-000000").exists())
            backups_pc = [d for d in pasta_pc.iterdir()
                          if d.name.startswith("backup-")]
            self.assertEqual(len(backups_pc), 1)
