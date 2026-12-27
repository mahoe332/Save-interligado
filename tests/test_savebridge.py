"""Testes do núcleo do SaveBridge (unittest, sem dependências externas)."""
import json
import sys
import shlex
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from savebridge.adapters import (DirectCopyAdapter, analyze_sample,
                                 compare_samples)
from savebridge.db import Database
from savebridge.discovery import discover_windows_saves, sanitize_relative_path
from savebridge.lan import SaveBridgeClient, SaveBridgeServer
from savebridge.profiles import GameProfile, match_confidence, suggest_matches
from savebridge.steam import scan_steam
from savebridge.sync import execute_sync, scan_tree, manifest_of
from savebridge.vdf import parse_vdf


def make_fake_steam(root: Path) -> Path:
    steam = root / "Steam"
    library2 = root / "SteamLibrary2"
    for lib, app_id, name, folder in (
            (steam, "123456", "Example Game", "Example Game"),
            (library2, "789", "Outro Jogo: Edição", "OutroJogo")):
        common = lib / "steamapps" / "common" / folder
        common.mkdir(parents=True)
        (lib / "steamapps" / f"appmanifest_{app_id}.acf").write_text(
            '"AppState"\n{\n'
            f'\t"appid"\t\t"{app_id}"\n'
            f'\t"name"\t\t"{name}"\n'
            f'\t"installdir"\t\t"{folder}"\n'
            '\t"StateFlags"\t\t"4"\n'
            '\t"SizeOnDisk"\t\t"1048576"\n'
            '\t"LastUpdated"\t\t"1700000000"\n}\n', encoding="utf-8")
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n'
        f'\t\t"path"\t\t"{steam}"\n\t}}\n\t"1"\n\t{{\n'
        f'\t\t"path"\t\t"{library2}"\n\t}}\n}}\n', encoding="utf-8")
    # Steam Cloud do Example Game
    remote = steam / "userdata" / "999" / "123456" / "remote"
    remote.mkdir(parents=True)
    (remote / "save1.dat").write_bytes(b"progresso")
    return steam

from savebridge.adb_bridge import AdbBridge
from savebridge.sync import mirror_is_complete
from savebridge.tls import server_context


class TestVdf(unittest.TestCase):
    def test_parse_nested_and_comments(self):
        data = parse_vdf('// comentário\n"a"\n{\n "b" "1"\n "c" { "d" "2" }\n}')
        self.assertEqual(data["a"]["b"], "1")
        self.assertEqual(data["a"]["c"]["d"], "2")

    def test_duplicate_keys_preserved(self):
        data = parse_vdf('"a" "1" "a" "2"')
        self.assertEqual(data["a"], ["1", "2"])


class TestSteamScan(unittest.TestCase):
    def test_scan_two_libraries(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam = make_fake_steam(Path(tmp))
            install = scan_steam(str(steam))
            self.assertEqual(len(install.libraries), 2)
            self.assertEqual([g.app_id for g in install.games], ["123456", "789"]
                             if install.games[0].name == "Example Game"
                             else ["789", "123456"])
            game = next(g for g in install.games if g.app_id == "123456")
            self.assertTrue(game.fully_installed)
            self.assertTrue(game.install_dir.endswith("Example Game"))

    def test_discovery_finds_steam_cloud(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam = make_fake_steam(Path(tmp))
            install = scan_steam(str(steam))
            game = next(g for g in install.games if g.app_id == "123456")
            candidates = discover_windows_saves(game, install.root, bases=[])
            self.assertTrue(any(c.path.endswith("remote") for c in candidates))
            self.assertGreaterEqual(candidates[0].confidence, 0.9)

    def test_discovery_publisher_folder_and_concatenated_name(self):
        # Herdado do scanner da v0.3: descer pela pasta da editora e
        # reconhecer o nome do jogo colado (ExampleGame).
        from savebridge.steam import SteamGame
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "Local"
            save = base / "Editora" / "ExampleGame" / "Saved"
            save.mkdir(parents=True)
            (save / "save.dat").write_bytes(b"x")
            cache = base / "cache" / "ExampleGame"
            cache.mkdir(parents=True)
            game = SteamGame("42", "Example Game", str(Path(tmp) / "game"),
                             "/lib", "/m")
            candidates = discover_windows_saves(game, None, bases=[base])
            paths = [c.path for c in candidates]
            self.assertTrue(any(p.endswith("Saved") for p in paths))
            self.assertFalse(any("cache" in p for p in paths))
            self.assertGreaterEqual(candidates[0].confidence, 0.9)

    def test_import_v03_profiles_and_known_match(self):
        from savebridge.automatch import build_matches
        from savebridge.profiles import load_v03_profiles
        from savebridge.steam import SteamGame
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "savebridge-profiles.json"
            path.write_text(json.dumps({"profiles": [{
                "steam_appid": "42", "game": "Example Game",
                "android_package_id": "com.exemplo.jogo",
                "candidate_files": [
                    {"path": r"C:\Users\x\Saved Games\Example\save.dat"}],
                "notes": "confirmado"}]}), encoding="utf-8")
            imported = load_v03_profiles(path)
            self.assertEqual(imported[0]["android_package"],
                             "com.exemplo.jogo")
            self.assertTrue(imported[0]["windows_paths"][0].endswith("Example"))
            games = [SteamGame("42", "Example Game", "/g", "/lib", "/m")]
            apps = [{"package": "com.exemplo.jogo", "name": "Outro Nome",
                     "save_candidates": [{"path": "Android/data/x/files",
                                          "confidence": 0.9,
                                          "files": [{"rel": "s.dat"}]}]}]
            known = {"42": {"android_package": "com.exemplo.jogo",
                            "windows_path": imported[0]["windows_paths"][0]}}
            matches = build_matches(games, apps, known=known,
                                    discover=lambda g, r=None: [])
            self.assertEqual(matches[0].status, "pronto")
            self.assertEqual(matches[0].confidence, 1.0)


class TestProfiles(unittest.TestCase):
    def test_roundtrip_and_status(self):
        profile = GameProfile(
            title="Example Game", steam_app_id="123456",
            android_packages=["com.example.game"],
            android_save_paths=["Android/data/com.example.game/files"],
            windows_save_paths=[r"%USERPROFILE%\Saved Games\Example"],
            compat_mode="direct", validated=True)
        self.assertEqual(profile.validate(), [])
        self.assertEqual(profile.status, "compatible_direct")
        clone = GameProfile.from_json_dict(profile.to_json_dict())
        self.assertEqual(clone.title, profile.title)
        self.assertEqual(clone.android_packages, ["com.example.game"])

    def test_unvalidated_is_experimental(self):
        profile = GameProfile(title="X", android_save_paths=["a"],
                              windows_save_paths=["b"], compat_mode="direct")
        self.assertEqual(profile.status, "conversion_experimental")

    def test_matching(self):
        self.assertEqual(match_confidence("Example Game", "Example Game"), 1.0)
        self.assertGreater(match_confidence("Example Game Remastered",
                                            "Example Game"), 0.9)
        self.assertLess(match_confidence("Corrida Maluca", "Example Game"), 0.55)


class TestSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.android = base / "android"
        self.windows = base / "windows"
        self.backups = base / "backups"
        self.android.mkdir()
        self.windows.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_direct_sync_with_backup_and_manifest(self):
        (self.android / "save.dat").write_bytes(b"android-v1")
        (self.windows / "save.dat").write_bytes(b"windows-v0")
        result = execute_sync(self.android, self.windows, self.backups,
                              direction="android_to_windows")
        self.assertEqual((self.windows / "save.dat").read_bytes(), b"android-v1")
        self.assertTrue(result.backups)
        backup_save = Path(result.backups[-1]) / "save.dat"
        self.assertEqual(backup_save.read_bytes(), b"windows-v0")

    def test_dry_run_changes_nothing(self):
        (self.android / "save.dat").write_bytes(b"novo")
        result = execute_sync(self.android, self.windows, self.backups,
                              direction="android_to_windows", dry_run=True)
        self.assertTrue(result.plan.has_work)
        self.assertFalse((self.windows / "save.dat").exists())

    def test_conflict_both_changed(self):
        (self.android / "save.dat").write_bytes(b"base")
        (self.windows / "save.dat").write_bytes(b"base")
        manifest = {"a": manifest_of(scan_tree(self.android)),
                    "b": manifest_of(scan_tree(self.windows))}
        (self.android / "save.dat").write_bytes(b"android-mudou")
        (self.windows / "save.dat").write_bytes(b"windows-mudou")
        result = execute_sync(self.android, self.windows, self.backups,
                              last_manifest=manifest)
        self.assertEqual(result.plan.conflicts, ["save.dat"])
        # Sem resolução, nenhum dos dois é sobrescrito.
        self.assertEqual((self.android / "save.dat").read_bytes(), b"android-mudou")
        self.assertEqual((self.windows / "save.dat").read_bytes(), b"windows-mudou")
        resolved = execute_sync(self.android, self.windows, self.backups,
                                last_manifest=manifest, resolve_conflicts="android")
        self.assertEqual((self.windows / "save.dat").read_bytes(), b"android-mudou")
        self.assertEqual(resolved.errors, [])

    def test_first_sync_different_saves_is_conflict(self):
        (self.android / "save.dat").write_bytes(b"a")
        (self.windows / "save.dat").write_bytes(b"b")
        result = execute_sync(self.android, self.windows, self.backups)
        self.assertEqual(result.plan.conflicts, ["save.dat"])


class TestAdaptersAndAnalysis(unittest.TestCase):
    def test_direct_copy_adapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "src", Path(tmp) / "dst"
            (src / "slots").mkdir(parents=True)
            (src / "slots" / "s1.sav").write_bytes(b"dados")
            adapter = DirectCopyAdapter("Example", "123", ["com.example.game"])
            logs = adapter.convert(src, dst, "android_to_windows")
            self.assertEqual((dst / "slots" / "s1.sav").read_bytes(), b"dados")
            self.assertTrue(logs)
            self.assertFalse(adapter.info.validated)

    def test_analyze_zip_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "save.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zf.writestr("progress.json", '{"level": 3}')
            self.assertIn("ZIP", analyze_sample(zpath).detected)
            jpath = Path(tmp) / "save.json"
            jpath.write_text('{"level": 3}')
            self.assertEqual(analyze_sample(jpath).detected, "JSON")
            same = compare_samples(jpath, jpath)
            self.assertIn("idênticos", same[0])


class TestLan(unittest.TestCase):
    def test_pair_upload_download_and_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            server = SaveBridgeServer(db, Path(tmp) / "mirror", port=0,
                                      host="127.0.0.1")
            port = server.start()
            try:
                client = SaveBridgeClient(f"http://127.0.0.1:{port}",
                                          device_id="celular-teste")
                self.assertEqual(client.status()["app"], "SaveBridge")
                with self.assertRaises(Exception):
                    client.list_files()  # sem parear, nada é exposto
                code = server.pairing.new_code()
                client.pair(code, "Celular de teste")
                local = Path(tmp) / "save.dat"
                local.write_bytes(b"progresso-android")
                client.upload("jogo/save.dat", local)
                self.assertEqual(client.list_files()[0]["rel"], "jogo/save.dat")
                downloaded = Path(tmp) / "baixado.dat"
                client.download("jogo/save.dat", downloaded)
                self.assertEqual(downloaded.read_bytes(), b"progresso-android")
                with self.assertRaises(Exception):
                    client.upload("../fora.dat", local)  # traversal bloqueado
                self.assertFalse((Path(tmp) / "fora.dat").exists())
                # código é de uso único
                other = SaveBridgeClient(f"http://127.0.0.1:{port}",
                                         device_id="outro")
                with self.assertRaises(Exception):
                    other.pair(code)
            finally:
                server.stop()
                db.close()

    def test_sanitize(self):
        self.assertIsNone(sanitize_relative_path("../segredo"))
        self.assertIsNone(sanitize_relative_path(r"C:\Windows\system32"))
        self.assertEqual(sanitize_relative_path("a/b/c.dat"), "a/b/c.dat")


class TestDatabase(unittest.TestCase):
    def test_association_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "t.db")
            assoc_id = db.save_association("123", "com.example.game", "Example",
                                           confidence=1.0, confirmed=True)
            db.set_manifest(assoc_id, {"a": {}, "b": {}})
            self.assertEqual(db.get_manifest(assoc_id), {"a": {}, "b": {}})
            self.assertEqual(len(db.list_associations()), 1)
            db.close()


class TestAutomatch(unittest.TestCase):
    def test_ready_ambiguous_and_missing(self):
        from savebridge.automatch import build_matches
        from savebridge.discovery import SaveCandidate
        from savebridge.steam import SteamGame

        games = [
            SteamGame("1", "Example Game", "/games/example", "/lib", "/m1"),
            SteamGame("2", "Corrida Maluca", "/games/corrida", "/lib", "/m2"),
            SteamGame("3", "Sem Celular", "/games/sem", "/lib", "/m3"),
        ]
        apps = [
            {"package": "com.example.game", "name": "Example Game",
             "save_candidates": [{"path": "Android/data/com.example.game/files",
                                  "confidence": 0.9,
                                  "files": [{"rel": "save.dat", "size": 3,
                                             "sha256": "x"}]}]},
            {"package": "com.corrida.a", "name": "Corrida Maluca",
             "save_candidates": []},
            {"package": "com.corrida.b", "name": "Corrida Maluca",
             "save_candidates": []},
        ]

        def fake_discover(game, root=None):
            if game.app_id == "1":
                return [SaveCandidate("/pc/example/save", "steam cloud", 0.95)]
            return []

        matches = build_matches(games, apps, discover=fake_discover)
        by_id = {m.steam_app_id: m for m in matches}
        self.assertEqual(by_id["1"].status, "pronto")
        self.assertEqual(by_id["1"].windows_path, "/pc/example/save")
        self.assertEqual(by_id["2"].status, "ambiguo")
        self.assertEqual(by_id["3"].status, "sem_correspondencia")
        self.assertTrue(matches[0].ready)  # prontos primeiro

    def test_package_name_match_and_windows_ambiguity(self):
        from savebridge.automatch import build_matches
        from savebridge.discovery import SaveCandidate
        from savebridge.steam import SteamGame

        games = [SteamGame("9", "Example Game", "/g", "/lib", "/m")]
        apps = [{"package": "com.empresa.examplegame", "name": "EG",
                 "save_candidates": [{"path": "Android/data/x/files",
                                      "confidence": 0.9,
                                      "files": [{"rel": "s.dat"}]}]}]
        nested = build_matches(games, apps, discover=lambda g, r=None: [
            SaveCandidate(r"C:\Steam\userdata\1\9\remote", "cloud", 0.95),
            SaveCandidate(r"C:\Steam\userdata\1\9", "userdata", 0.8)])
        self.assertEqual(nested[0].status, "pronto")
        self.assertTrue(nested[0].windows_path.endswith("remote"))

        ambiguous = build_matches(games, apps, discover=lambda g, r=None: [
            SaveCandidate(r"C:\Users\x\Documents\Example Game", "docs", 0.9),
            SaveCandidate(r"C:\Users\x\Saved Games\Example Game", "saved", 0.9)])
        self.assertEqual(ambiguous[0].status, "ambiguo")

    def test_scan_tree_ignores_own_backups(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "save.dat").write_bytes(b"save")
            (root / "save.dat.savebridge-backup-123").write_bytes(b"old")
            (root / "save.dat.savebridge-tmp").write_bytes(b"tmp")
            self.assertEqual(sorted(scan_tree(root)), ["save.dat"])


class TestPairRequestAndJobs(unittest.TestCase):
    def test_pair_request_report_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            server = SaveBridgeServer(db, Path(tmp) / "mirror", port=0,
                                      host="127.0.0.1")
            port = server.start()
            try:
                client = SaveBridgeClient(f"http://127.0.0.1:{port}",
                                          device_id="celular-auto")
                request_id = client.request_pairing("Celular Auto")
                self.assertIsNone(client.pair_result(request_id))
                self.assertEqual(len(server.pending_pair_requests), 1)
                self.assertTrue(server.approve_pairing(request_id))
                token = client.pair_result(request_id)
                self.assertTrue(token)
                client.token = token
                client.report({"apps": [{"package": "com.example.game",
                                         "name": "Example Game",
                                         "save_candidates": []}]})
                self.assertEqual(server.report_version, 1)
                job_id = server.queue_job({"type": "upload",
                                           "android_path": "Android/data/x/files",
                                           "mirror": "123"})
                jobs = client.take_jobs()
                self.assertEqual(jobs[0]["job_id"], job_id)
                self.assertEqual(client.take_jobs(), [])
            finally:
                server.stop()
                db.close()

class TestDiagnostics(unittest.TestCase):
    def test_detail_log_and_zero_ready_explanation(self):
        from savebridge.automatch import build_matches
        from savebridge.diagnostics import (DetailLog, format_android_report,
                                           format_matches)
        from savebridge.steam import SteamGame
        with tempfile.TemporaryDirectory() as tmp:
            log = DetailLog(Path(tmp) / "log.txt")
            log.write("linha um\nlinha dois")
            text = log.read()
            self.assertIn("linha um", text)
            self.assertEqual(text.count("["), 2)  # hora em cada linha
        apps = [{"package": "com.exemplo.jogo", "name": "Example Gam",
                 "version": "1.0", "save_candidates": []}]
        report = {"device_name": "Xiaomi X", "all_files_access": False,
                  "scan_errors": ["com.exemplo.jogo: bloqueado"],
                  "phone_log": ["Escaneando apps…"]}
        rendered = format_android_report(report, apps)
        self.assertIn("permissão", rendered)
        self.assertIn("NÃO", rendered)
        self.assertIn("bloqueado", rendered)
        games = [SteamGame("42", "Example Game", "/g", "/lib", "/m")]
        matches = build_matches(games, apps, discover=lambda g, r=None: [])
        rendered = format_matches(matches, games, apps)
        self.assertIn("por que deu 0 prontos", rendered)

class TestRealGamesFromLog(unittest.TestCase):
    def test_slay_and_absolum_blocked_and_utilities_filtered(self):
        from savebridge.automatch import build_matches
        from savebridge.steam import SteamGame
        games = [
            SteamGame("1989270", "Slay the Princess — The Pristine Cut",
                      "/g", "/lib", "/m"),
            SteamGame("1904480", "Absolum", "/g", "/lib", "/m"),
            SteamGame("228980", "Steamworks Common Redistributables",
                      "/g", "/lib", "/m"),
            SteamGame("884260", "Akane", "/g", "/lib", "/m"),
        ]
        apps = [
            {"package": "su.viende.slaytheprincess",
             "name": "Slay the Princess", "data_dir_state": "bloqueado",
             "save_candidates": []},
            {"package": "com.playdigious.absolum", "name": "Absolum",
             "data_dir_state": "vazio", "save_candidates": []},
            {"package": "com.valvesoftware.android.steam.community",
             "name": "Steam", "save_candidates": []},
            {"package": "pt.card4b.navegante", "name": "navegante®",
             "save_candidates": []},
        ]
        matches = build_matches(games, apps, discover=lambda g, r=None: [])
        by_id = {m.steam_app_id: m for m in matches}
        self.assertNotIn("228980", by_id)
        self.assertEqual(by_id["1989270"].status, "sem_save_celular")
        self.assertIn("QR uma vez", by_id["1989270"].reason)
        self.assertGreaterEqual(by_id["1989270"].confidence, 0.85)
        self.assertIn("vazia", by_id["1904480"].reason)
        self.assertEqual(by_id["884260"].status, "sem_correspondencia")


class NarrowSaveFolderTests(unittest.TestCase):
    def test_renpy_saves_subfolder(self):
        from savebridge.adb_bridge import AdbBridge
        files = [{"rel": r} for r in
                 ["log.txt", "saves/persistent", "saves/1-1.save",
                  "data.rpa"]]
        remote, narrowed = AdbBridge._narrow_to_save_folder(
            "/sdcard/Android/data/su.viende.slaytheprincess/files", files)
        self.assertTrue(remote.endswith("/files/saves"))
        self.assertEqual([f["rel"] for f in narrowed],
                         ["persistent", "1-1.save"])

    def test_absolum_save_bin_folder(self):
        from savebridge.adb_bridge import AdbBridge
        files = [{"rel": r} for r in
                 ["GuardCrushGames/Absolum/Config.txt",
                  "GuardCrushGames/Absolum/Save.bin"]]
        remote, narrowed = AdbBridge._narrow_to_save_folder(
            "/sdcard/Android/data/com.playdigious.absolum/files", files)
        self.assertTrue(remote.endswith("/GuardCrushGames/Absolum"))
        self.assertEqual(len(narrowed), 2)


class ForceSideTests(unittest.TestCase):
    def test_whole_set_from_one_side(self):
        import tempfile
        from pathlib import Path
        from savebridge.sync import execute_sync
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            a.mkdir(); b.mkdir()
            (a / "1.save").write_bytes(b"celular")
            (a / "persistent").write_bytes(b"celular-p")
            (b / "1.save").write_bytes(b"pc")
            (b / "persistent").write_bytes(b"pc-p")
            result = execute_sync(a, b, Path(tmp) / "bk",
                                  force_side="android")
            self.assertEqual((b / "1.save").read_bytes(), b"celular")
            self.assertEqual((b / "persistent").read_bytes(), b"celular-p")
            self.assertFalse(result.errors)


class ProgressAndBackupTests(unittest.TestCase):
    def test_renpy_more_slots_wins(self):
        import tempfile
        from pathlib import Path
        from savebridge.progress import compare_progress
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            a.mkdir(); b.mkdir()
            for name in ("1-1.save", "1-2.save", "auto-1.save"):
                (a / name).write_bytes(b"x" * 5000)
            (a / "persistent").write_bytes(b"x" * 20000)
            (b / "1-1.save").write_bytes(b"x" * 1000)
            (b / "persistent").write_bytes(b"x" * 1000)
            _phone, _pc, verdict = compare_progress(a, b)
            self.assertIn("CELULAR", verdict)

    def test_backups_split_mobile_pc(self):
        import tempfile
        from pathlib import Path
        from savebridge.sync import execute_sync
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            a.mkdir(); b.mkdir()
            (a / "Save.bin").write_bytes(b"celular")
            (b / "Save.bin").write_bytes(b"pc")
            result = execute_sync(a, b, Path(tmp) / "backups",
                                  force_side="android",
                                  game_label="Absolum")
            self.assertTrue(any("mobile" in p for p in result.backups))
            self.assertTrue(any("/pc/" in p for p in result.backups))


class BackupLocationTests(unittest.TestCase):
    def test_backups_inside_program_folder(self):
        # No pacote pronto: <SaveBridge>/runtime/pythonw.exe e o backup
        # tem de cair em <SaveBridge>/backups, não no %APPDATA%.
        from unittest import mock
        from savebridge.db import backup_base_dir
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "SaveBridge"
            (program / "runtime").mkdir(parents=True)
            fake_exe = program / "runtime" / "pythonw.exe"
            with mock.patch.object(sys, "executable", str(fake_exe)):
                self.assertEqual(backup_base_dir(), program / "backups")


class PruneBackupsTests(unittest.TestCase):
    def test_keeps_newest_per_game_and_side(self):
        import tempfile
        from pathlib import Path
        from savebridge.sync import prune_backups
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "backups"
            for i in range(20):
                d = base / "mobile" / "Absolum" / f"save-202612{i:02d}-000000"
                d.mkdir(parents=True)
                (d / "Save.bin").write_bytes(b"x")
            removed = prune_backups(base, keep=15)
            self.assertEqual(removed, 5)
            left = list((base / "mobile" / "Absolum").iterdir())
            self.assertEqual(len(left), 15)


class SamePackageTwoGamesTests(unittest.TestCase):
    def test_package_stays_with_strongest_match(self):
        from types import SimpleNamespace
        from savebridge.automatch import build_matches
        games = [SimpleNamespace(app_id="1145360", name="Hades"),
                 SimpleNamespace(app_id="1145350", name="Hades II")]
        apps = [{"package": "com.hades.port", "name": "Hades",
                 "save_candidates": [], "data_dir_state": "bloqueado"}]
        matches = build_matches(games, apps,
                                discover=lambda g, r: [])
        by_title = {m.title: m for m in matches}
        self.assertEqual(by_title["Hades"].android_package,
                         "com.hades.port")
        self.assertEqual(by_title["Hades II"].status,
                         "sem_correspondencia")


class SaveSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.a, self.b, self.k = base / "a", base / "b", base / "bk"
        self.a.mkdir()
        self.b.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def sync(self, manifest=None, **kw):
        return execute_sync(self.a, self.b, self.k, last_manifest=manifest, **kw)

    def test_noop_sync_keeps_old_backup(self):
        (self.a / "s.sav").write_bytes(b"novo")
        (self.b / "s.sav").write_bytes(b"original")
        first = self.sync(resolve_conflicts="android", force_side="android")
        for _ in range(3):
            again = self.sync(first.new_manifest)
            self.assertEqual(again.backups, [])

    def test_force_side_leaves_no_mixture(self):
        (self.a / "s.sav").write_bytes(b"cel")
        (self.b / "s.sav").write_bytes(b"pc")
        (self.b / "persistent").write_bytes(b"pc")
        (self.b / "config.ini").write_bytes(b"tela")
        result = self.sync(resolve_conflicts="android", force_side="android")
        self.assertFalse((self.b / "persistent").exists())
        self.assertTrue((self.b / "config.ini").exists())  # não é save
        self.assertTrue(list(self.k.rglob("persistent")))  # no backup
        self.sync(result.new_manifest)
        self.assertFalse((self.a / "persistent").exists())

    def test_force_empty_side_changes_nothing(self):
        (self.b / "s.sav").write_bytes(b"pc")
        result = self.sync(force_side="android")
        self.assertTrue(result.errors)
        self.assertTrue((self.b / "s.sav").exists())

    def test_incomplete_mirror_is_refused(self):
        self.assertFalse(mirror_is_complete(self.a, 0))
        (self.a / "slot1.sav").write_bytes(b"x")
        self.assertFalse(mirror_is_complete(self.a, 2))
        self.assertTrue(mirror_is_complete(self.a, 1))


class AdbQuotingTests(unittest.TestCase):
    def test_apostrophe_and_trash(self):
        commands = []
        folder = "/sdcard/Assassin's Creed"

        class Fake(AdbBridge):
            def shell(self, command, timeout=60):
                commands.append(command)
                if command.startswith("find "):
                    return 0, f"{folder}/a.sav\n{folder}/velho.sav"
                return 0, ""

            def _run(self, *args, timeout=60):
                return 0, ""

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.sav").write_bytes(b"x")
            Fake(Path("adb")).push_folder(Path(tmp), folder)
        for command in commands:
            shlex.split(command)  # aspas sempre fechadas
        moves = [shlex.split(c) for c in commands if " mv " in c]
        self.assertEqual(len(moves), 1)
        self.assertIn(f"{folder}/velho.sav", moves[0])


class TlsDependencyTests(unittest.TestCase):
    def test_server_context_is_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            _context, fingerprint = server_context(Path(tmp))
            self.assertEqual(len(fingerprint), 64)


if __name__ == "__main__":
    unittest.main()
