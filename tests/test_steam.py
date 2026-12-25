import pytest

from savebridge import matching
from savebridge.discovery import discover
from savebridge.paths import check_relpath
from savebridge.steam import vdf
from savebridge.steam.library import export_library, scan_steam


def manifest(lib, appid, name, installdir, flags=4):
    steamapps = lib / "steamapps"
    (steamapps / "common" / installdir).mkdir(parents=True, exist_ok=True)
    (steamapps / f"appmanifest_{appid}.acf").write_text(
        f'"AppState"\n{{\n "appid" "{appid}"\n "name" "{name}"\n "StateFlags" "{flags}"\n'
        f' "installdir" "{installdir}"\n}}\n', encoding="utf-8")


def test_vdf_escapes_comments_and_truncation():
    assert vdf.loads('// c\n"a" { "p" "C:\\\\Jogos" }')["a"]["p"] == "C:\\Jogos"
    with pytest.raises(vdf.VdfError):
        vdf.loads('"a" { "b" "c"')


def test_scan_multiple_libraries(tmp_path, monkeypatch):
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        monkeypatch.delenv(var, raising=False)
    root, other = tmp_path / "Steam", tmp_path / "Outra"
    manifest(root, 10, "Alpha", "Alpha")
    manifest(other, 20, "=Beta", "Beta")
    manifest(other, 228980, "Steamworks Common Redistributables", "Steamworks Shared")
    (other / "steamapps" / "appmanifest_99.acf").write_text("lixo {", encoding="utf-8")
    escaped = str(other).replace("\\", "\\\\")
    (root / "steamapps" / "libraryfolders.vdf").write_text(
        f'"libraryfolders" {{ "0" {{ "path" "{escaped}" }} }}', encoding="utf-8")
    scan = scan_steam([root])
    assert [g.appid for g in scan.games] == ["20", "10"]
    assert len(scan.errors) == 1
    _, csv_path = export_library(scan, tmp_path / "lib.json")
    assert "'=Beta" in csv_path.read_text("utf-8-sig")


def test_discovery_is_conservative(tmp_path, monkeypatch):
    for var in ("USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    home = tmp_path / "home"
    for folder in ("Saved Games/Portal", "Saved Games/Portal 2"):
        (home / folder).mkdir(parents=True)
        (home / folder / "slot.sav").write_bytes(b"x")
    account = tmp_path / "userdata" / "42"
    (account / "400" / "remote").mkdir(parents=True)
    (account / "400" / "remote" / "cloud.bin").write_bytes(b"y")
    from savebridge.steam.library import SteamGame

    found = discover([SteamGame("400", "Portal", "", "")], [account], home)["400"]
    assert [c.confidence for c in found] == ["alta", "média"]
    assert not any(c.folder.endswith("Portal 2") for c in found)


def test_matching_never_certain():
    from savebridge.steam.library import SteamGame

    games = [SteamGame("1", "Star Quest", "", "")]
    found = matching.suggest("Star Quest Recompiled", "com.x.starquest", games)
    assert found[0][1] == 0.95 and not matching.is_ambiguous(found)
    assert matching.is_ambiguous(matching.suggest("Outra coisa", "com.x.y", games))


@pytest.mark.parametrize("bad", ["../x", "/x", "a/../../x", "C:/x", "a\\b", "con.sav", "a./b", ""])
def test_relpath_rejects_traversal(bad):
    with pytest.raises(ValueError):
        check_relpath(bad)
