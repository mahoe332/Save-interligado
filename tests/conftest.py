import pytest

from savebridge import profiles
from savebridge.db import Database
from savebridge.sync.sides import LocalSide


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "db.sqlite")
    yield database
    database.close()


@pytest.fixture
def pair(tmp_path, db):
    """Perfil e duas pastas a fingir o Android e o Windows."""
    android, windows = tmp_path / "android", tmp_path / "windows"
    android.mkdir()
    windows.mkdir()
    profile = profiles.new_profile("Jogo Fictício", "123456", "com.example.jogo")
    profile["android"].update(folder_id="f1", device_id="d1")
    profile["windows"]["save_paths"] = [str(windows)]
    db.save_profile(profile)
    return profile, LocalSide(android), LocalSide(windows), tmp_path / "backups"
