"""Sincronização automática: só quando não há nada que exija uma decisão."""
from __future__ import annotations

from . import engine


def auto_sync(db, profile: dict, android, windows, backups, *, android_closed: bool,
              running=engine.game_running) -> str:
    if not profile["sync"]["auto"]:
        return "desligada"
    if not profile["compatibility"]["validated"]:
        return "perfil por validar"
    plan = engine.make_plan(db, profile, android, windows)
    if plan.first_sync:
        return "falta a primeira sincronização manual"
    if plan.of(engine.CONFLICT):
        return "há conflitos"
    if plan.of(engine.DELETED):
        return "há ficheiros apagados"
    if not plan.of(*engine.WRITES):
        return "sem alterações"
    return engine.execute(db, plan, android, windows, backups, dry_run=False,
                          android_closed=android_closed, running=running).message
