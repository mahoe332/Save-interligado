import pytest

from savebridge import profiles
from savebridge.sync import engine
from savebridge.sync.auto import auto_sync


def closed(*_):
    return False


def plan(db, profile, a, w, **kw):
    return engine.make_plan(db, profile, a, w, **kw)


def run(db, p, a, w, backups, **kw):
    options = dict(dry_run=False, confirmed=True, allow_experimental=True, android_closed=True, running=closed)
    options.update(kw)
    return engine.execute(db, p, a, w, backups, **options)


def actions(p):
    return {i.relpath: i.action for i in p.items}


def test_first_sync_copies_and_never_guesses_conflicts(db, pair):
    profile, a, w, backups = pair
    a.write("slot1.sav", b"android")
    w.write("slot2.sav", b"windows")
    a.write("both.sav", b"A")
    w.write("both.sav", b"B")
    p = plan(db, profile, a, w)
    assert p.first_sync
    assert actions(p) == {"slot1.sav": engine.TO_WINDOWS, "slot2.sav": engine.TO_ANDROID, "both.sav": engine.CONFLICT}
    run(db, p, a, w, backups)
    assert w.read("slot1.sav") == b"android" and a.read("slot2.sav") == b"windows"
    assert a.read("both.sav") == b"A" and w.read("both.sav") == b"B"


def test_dry_run_changes_nothing(db, pair):
    profile, a, w, backups = pair
    a.write("s.sav", b"1")
    result = engine.execute(db, plan(db, profile, a, w), a, w, backups)
    assert result.dry_run and not w.list() and not backups.exists()


@pytest.mark.parametrize("option,text", [("confirmed", "Primeira"), ("allow_experimental", "validada"),
                                         ("android_closed", "fechado")])
def test_guards(db, pair, option, text):
    profile, a, w, backups = pair
    a.write("s.sav", b"1")
    with pytest.raises(engine.SyncError, match=text):
        run(db, plan(db, profile, a, w), a, w, backups, **{option: False})
    assert not w.list()


def test_running_game_blocks(db, pair):
    profile, a, w, backups = pair
    a.write("s.sav", b"1")
    with pytest.raises(engine.SyncError, match="aberto"):
        run(db, plan(db, profile, a, w), a, w, backups, running=lambda *_: True)


def test_three_way_update_conflict_delete_and_backup(db, pair):
    profile, a, w, backups = pair
    for name in ("u.sav", "c.sav", "d.sav"):
        a.write(name, b"v1")
    run(db, plan(db, profile, a, w), a, w, backups)
    w.write("u.sav", b"v2")
    a.write("c.sav", b"a2")
    w.write("c.sav", b"w2")
    a.delete("d.sav")
    p = plan(db, profile, a, w)
    assert actions(p) == {"u.sav": engine.TO_ANDROID, "c.sav": engine.CONFLICT, "d.sav": engine.DELETED}
    result = run(db, p, a, w, backups)
    assert a.read("u.sav") == b"v2" and w.read("d.sav") == b"v1"
    assert (engine.Path(result.backup_dir) / "android" / "u.sav").read_bytes() == b"v1"
    chosen = plan(db, profile, a, w, resolutions={"c.sav": "windows"})
    run(db, chosen, a, w, backups)
    assert a.read("c.sav") == b"w2"


def test_one_way_never_overwrites_the_source(db, pair):
    profile, a, w, backups = pair
    a.write("s.sav", b"v1")
    run(db, plan(db, profile, a, w), a, w, backups)
    w.write("s.sav", b"v2")
    p = plan(db, profile, a, w, direction=engine.TO_WINDOWS)
    assert actions(p) == {"s.sav": engine.SKIPPED}


def test_stale_plan_is_rejected(db, pair):
    profile, a, w, backups = pair
    a.write("s.sav", b"v1")
    p = plan(db, profile, a, w)
    w.write("s.sav", b"criado entretanto")
    with pytest.raises(engine.SyncError, match="mudou"):
        run(db, p, a, w, backups)
    assert w.read("s.sav") == b"criado entretanto"


def test_failure_rolls_back_everything(db, pair):
    profile, a, w, backups = pair
    a.write("a.sav", b"new-a")
    a.write("b.sav", b"new-b")
    w.write("a.sav", b"old-a")
    p = plan(db, profile, a, w, resolutions={"a.sav": "android"})

    class Broken(type(w)):
        def write(self, rel, data):
            if rel == "b.sav":
                raise OSError("disco cheio")
            super().write(rel, data)

    with pytest.raises(engine.SyncError, match="repostos"):
        run(db, p, a, Broken(w.root), backups)
    assert w.read("a.sav") == b"old-a" and "b.sav" not in w.list()


def test_changing_folder_forgets_history(db, pair):
    profile, a, w, backups = pair
    a.write("s.sav", b"1")
    run(db, plan(db, profile, a, w), a, w, backups)
    profile["android"]["folder_id"] = "outra"
    assert plan(db, profile, a, w).first_sync


def test_restore_disables_auto(db, pair):
    profile, a, w, backups = pair
    w.write("s.sav", b"antigo")
    a.write("s.sav", b"novo")
    result = run(db, plan(db, profile, a, w, resolutions={"s.sav": "android"}), a, w, backups)
    profile["sync"]["auto"] = True
    engine.restore(db, profile, engine.Path(result.backup_dir), "windows", w, backups, running=closed)
    assert w.read("s.sav") == b"antigo" and not db.profile(profile["id"])["sync"]["auto"]


def test_auto_only_when_safe(db, pair):
    profile, a, w, backups = pair
    a.write("s.sav", b"1")
    kw = dict(android_closed=True, running=closed)
    profile["sync"]["auto"] = True
    assert auto_sync(db, profile, a, w, backups, **kw) == "perfil por validar"
    profile["compatibility"]["validated"] = True
    assert "primeira" in auto_sync(db, profile, a, w, backups, **kw)
    run(db, plan(db, profile, a, w), a, w, backups)
    a.write("s.sav", b"2")
    assert "sincronizado" in auto_sync(db, profile, a, w, backups, **kw)
    a.write("s.sav", b"3")
    w.write("s.sav", b"4")
    assert auto_sync(db, profile, a, w, backups, **kw) == "há conflitos"


def test_export_import_strips_local_data(db, pair, tmp_path):
    profile, *_ = pair
    profile["compatibility"]["validated"] = True
    out = tmp_path / "p.json"
    profiles.export_profile(profile, out)
    loaded = profiles.import_profile(out)
    assert not loaded["compatibility"]["validated"] and not loaded["android"]["folder_id"]


def test_empty_source_is_never_copied(db, pair):
    profile, a, w, backups = pair
    a.write("s.sav", b"bom")
    run(db, plan(db, profile, a, w), a, w, backups)
    w.write("s.sav", b"")
    p = plan(db, profile, a, w)
    assert actions(p) == {"s.sav": engine.SKIPPED}
    run(db, p, a, w, backups)
    assert a.read("s.sav") == b"bom"


def test_game_opened_midway_rolls_back(db, pair):
    profile, a, w, backups = pair
    a.write("a.sav", b"1")
    a.write("b.sav", b"2")
    calls = iter([False, False, True])
    with pytest.raises(engine.SyncError, match="aberto durante"):
        run(db, plan(db, profile, a, w), a, w, backups, running=lambda *_: next(calls))
    assert not w.list()


def test_profile_ids_are_not_reused(db, pair):
    profile, *_ = pair
    db.delete_profile(profile["id"])
    other = profiles.new_profile("Outro", "1")
    assert db.save_profile(other) > profile["id"]
