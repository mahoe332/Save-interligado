"""Sincronização a três vias com manifesto, backups, verificação e reposição em caso de falha."""
from __future__ import annotations

import json
import shutil
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .. import profiles
from ..adapters import get_adapter
from ..adapters.base import TO_ANDROID, TO_WINDOWS
from ..paths import check_relpath
from .running import game_running
from .sides import FileInfo, sha256

BOTH = "both"
DIRECTIONS = (BOTH, TO_WINDOWS, TO_ANDROID)
EQUAL, CONFLICT, DELETED, SKIPPED = "igual", "conflito", "apagado", "ignorado"
WRITES = (TO_WINDOWS, TO_ANDROID)
_LOCK = threading.Lock()


class SyncError(Exception):
    pass


@dataclass
class Item:
    relpath: str
    action: str
    android: FileInfo | None
    windows: FileInfo | None
    reason: str = ""


@dataclass
class Plan:
    profile: dict
    direction: str
    items: list[Item]
    first_sync: bool
    warnings: list[str] = field(default_factory=list)

    def of(self, *actions) -> list[Item]:
        return [i for i in self.items if i.action in actions]


@dataclass
class Result:
    written: list[str]
    backup_dir: str
    dry_run: bool
    message: str


def _decide(a, w, base) -> tuple[str, str]:
    a_sha, w_sha = a and a.sha256, w and w.sha256
    if a_sha and a_sha == w_sha:
        return EQUAL, "conteúdo idêntico"
    if base:
        a_changed, w_changed = a_sha != base[0], w_sha != base[1]
        if not a_changed and not w_changed:
            return EQUAL, "sem alterações desde a última sincronização"
        if not a or not w:
            survivor_changed = a_changed if a else w_changed
            if survivor_changed:
                return CONFLICT, "apagado num lado e alterado no outro"
            return DELETED, "apagado no " + ("Windows" if a else "Android") + " (não é propagado)"
        if a_changed and w_changed:
            return CONFLICT, "alterado nos dois lados desde a última sincronização"
        return (TO_WINDOWS, "alterado no Android") if a_changed else (TO_ANDROID, "alterado no Windows")
    if a and w:
        return CONFLICT, "diferente nos dois lados e sem histórico comum"
    return (TO_WINDOWS, "só existe no Android") if a else (TO_ANDROID, "só existe no Windows")


def make_plan(db, profile: dict, android, windows, direction: str = BOTH,
              resolutions: dict[str, str] | None = None) -> Plan:
    if direction not in DIRECTIONS:
        raise SyncError("direção desconhecida")
    if profile["compatibility"]["mode"] == "incompatible":
        raise SyncError("Perfil marcado como incompatível.")
    a_files = {check_relpath(k): v for k, v in android.list().items() if profiles.included(profile, k)}
    w_files = {k: v for k, v in windows.list().items() if profiles.included(profile, k)}
    base = db.manifest(profile["id"], profiles.binding(profile))
    warnings = []
    names = sorted(set(a_files) | set(w_files))
    if len({n.casefold() for n in names}) != len(names):
        raise SyncError("Há nomes que só diferem em maiúsculas; o Windows não os distingue.")
    items = []
    for rel in names:
        a, w = a_files.get(rel), w_files.get(rel)
        action, reason = _decide(a, w, base.get(rel))
        choice = (resolutions or {}).get(rel)
        if choice and action in (CONFLICT, DELETED):
            if choice == "android" and a:
                action, reason = TO_WINDOWS, "escolhido pelo utilizador: versão Android"
            elif choice == "windows" and w:
                action, reason = TO_ANDROID, "escolhido pelo utilizador: versão Windows"
        source = a if action == TO_WINDOWS else w
        if action in WRITES and source.size == 0:
            action, reason = SKIPPED, "o ficheiro de origem está vazio (possível escrita incompleta)"
        if action in WRITES and direction != BOTH and action != direction:
            action, reason = SKIPPED, reason + " (fora da direção escolhida)"
        items.append(Item(rel, action, a, w, reason))
    if not items:
        warnings.append("Não há ficheiros em nenhum dos lados.")
    return Plan(profile, direction, items, first_sync=not base, warnings=warnings)


def _write_backup(folder: Path, side: str, rel: str, data: bytes):
    target = folder / side / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    if sha256(target.read_bytes()) != sha256(data):
        raise SyncError(f"Não foi possível verificar o backup de {rel}.")


def _new_backup_dir(backups: Path, profile_id: int) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    folder = backups / f"perfil-{profile_id}" / stamp
    folder.mkdir(parents=True)
    return folder


def _current(side, rel) -> str | None:
    info = side.list().get(rel)
    return info.sha256 if info else None


def execute(db, plan: Plan, android, windows, backups: Path, *, dry_run: bool = True,
            confirmed: bool = False, allow_experimental: bool = False, android_closed: bool = False,
            running=game_running) -> Result:
    profile = plan.profile
    ops = plan.of(*WRITES)
    if dry_run:
        return Result([i.relpath for i in ops], "", True, f"Simulação: {len(ops)} ficheiro(s) seriam escritos.")
    if not profile["compatibility"]["validated"] and not allow_experimental:
        raise SyncError("Compatibilidade não validada: é necessária confirmação explícita.")
    if plan.first_sync and not confirmed:
        raise SyncError("Primeira sincronização deste perfil: é necessária confirmação.")
    if running(profile["game"]["steam_app_id"], profile["windows"]["game_dir"]):
        raise SyncError("O jogo está aberto no Windows. Feche-o antes de sincronizar.")
    if ops and not android_closed:
        raise SyncError("Confirme na aplicação Android que o jogo está fechado.")
    adapter = get_adapter(profile["compatibility"]["adapter"])

    if not _LOCK.acquire(blocking=False):
        raise SyncError("Já há uma sincronização em curso.")
    try:
        def still_closed():
            if running(profile["game"]["steam_app_id"], profile["windows"]["game_dir"]):
                raise SyncError("O jogo foi aberto durante a sincronização.")

        return _apply(db, plan, ops, adapter, android, windows, backups, still_closed)
    finally:
        _LOCK.release()


def _apply(db, plan, ops, adapter, android, windows, backups, still_closed) -> Result:
    profile = plan.profile
    a_now, w_now = android.list(), windows.list()
    for item in plan.items:
        for seen, fresh in ((item.android, a_now), (item.windows, w_now)):
            latest = fresh.get(item.relpath)
            if (seen and seen.sha256) != (latest and latest.sha256):
                raise SyncError(f"'{item.relpath}' mudou depois da análise. Volte a analisar.")

    backup_dir = _new_backup_dir(backups, profile["id"]) if ops else None
    try:
        prepared = _prepare(plan, ops, adapter, android, windows, backup_dir)
    except Exception as exc:
        if backup_dir:
            shutil.rmtree(backup_dir, ignore_errors=True)  # nada foi escrito
        db.add_history(profile["id"], plan.direction, False, f"Erro antes de escrever: {exc}")
        raise

    done = []
    try:
        for item, dst, data, previous in prepared:
            still_closed()
            done.append((item, dst, previous))  # antes de escrever: uma escrita parcial também é reposta
            dst.write(item.relpath, data)
            if _current(dst, item.relpath) != sha256(data):
                raise SyncError(f"Validação pós-escrita falhou: {item.relpath}")
    except Exception as exc:
        failed = _rollback(done)
        note = "Os ficheiros anteriores foram repostos." if not failed else \
            f"ATENÇÃO: não foi possível repor {', '.join(failed)}. Use o backup em {backup_dir}."
        db.add_history(profile["id"], plan.direction, False, f"Erro: {exc}. {note}", backup_dir)
        raise SyncError(f"{exc}. {note}") from exc
    return _finish(db, plan, prepared, backup_dir)


def _prepare(plan, ops, adapter, android, windows, backup_dir):
    """Lê, faz backup e converte tudo antes de escrever o que quer que seja."""
    profile = plan.profile
    prepared = []  # (item, lado destino, dados novos, dados anteriores | None)
    for item in ops:
        src, dst = (android, windows) if item.action == TO_WINDOWS else (windows, android)
        src_info, dst_info = (item.android, item.windows) if item.action == TO_WINDOWS \
            else (item.windows, item.android)
        src_name, dst_name = ("android", "windows") if item.action == TO_WINDOWS else ("windows", "android")
        data = src.read(item.relpath)
        if sha256(data) != src_info.sha256:
            raise SyncError(f"Transferência corrompida: {item.relpath}")
        previous = dst.read(item.relpath) if dst_info else None
        if previous is not None and sha256(previous) != dst_info.sha256:
            raise SyncError(f"Transferência corrompida: {item.relpath}")
        _write_backup(backup_dir, src_name, item.relpath, data)
        if previous is not None:
            _write_backup(backup_dir, dst_name, item.relpath, previous)
        try:
            converted = adapter.convert(data, item.action, previous)
            adapter.validate(converted, item.action)
        except (ValueError, NotImplementedError) as exc:
            raise SyncError(f"Conversão não validada ({item.relpath}): {exc}") from exc
        prepared.append((item, dst, converted, previous))
    if backup_dir:
        (backup_dir / "meta.json").write_text(json.dumps(
            {"profile_id": profile["id"], "title": profile["game"]["title"],
             "operations": {i.relpath: i.action for i in ops}}, ensure_ascii=False, indent=2), encoding="utf-8")
    return prepared


def _finish(db, plan, prepared, backup_dir) -> Result:
    profile = plan.profile
    entries = {}
    written = {item.relpath: sha256(data) for item, _, data, _ in prepared}
    for item in plan.items:
        a, w = item.android and item.android.sha256, item.windows and item.windows.sha256
        if item.action == TO_WINDOWS:
            entries[item.relpath] = (a, written[item.relpath])
        elif item.action == TO_ANDROID:
            entries[item.relpath] = (written[item.relpath], w)
        elif item.action == EQUAL and a and w:
            entries[item.relpath] = (a, w)
    db.update_manifest(profile["id"], profiles.binding(profile), entries)
    pending = len(plan.of(CONFLICT))
    message = f"{len(written)} ficheiro(s) sincronizado(s)" + (f", {pending} conflito(s) por resolver" if pending else "")
    db.add_history(profile["id"], plan.direction, True, message, backup_dir or "")
    return Result(sorted(written), str(backup_dir or ""), False, message)


def _rollback(done) -> list[str]:
    failed = []
    for item, dst, previous in reversed(done):
        try:
            if previous is None:
                dst.delete(item.relpath)
            else:
                dst.write(item.relpath, previous)
        except Exception:
            failed.append(item.relpath)
    return failed


def restore(db, profile: dict, backup_dir: Path, side_name: str, side, backups: Path, *,
            android_closed: bool = False, running=game_running) -> list[str]:
    """Repõe os ficheiros de um lado a partir de um backup, fazendo antes backup do estado atual."""
    if side_name not in ("android", "windows"):
        raise SyncError("lado desconhecido")
    if side_name == "windows" and running(profile["game"]["steam_app_id"], profile["windows"]["game_dir"]):
        raise SyncError("O jogo está aberto no Windows.")
    if side_name == "android" and not android_closed:
        raise SyncError("Confirme na aplicação Android que o jogo está fechado.")
    source = backup_dir / side_name
    files = [p for p in source.rglob("*") if p.is_file()]
    if not files:
        raise SyncError("Este backup não tem ficheiros desse lado.")
    with _LOCK:
        current = side.list()
        safety = _new_backup_dir(backups, profile["id"])
        done = []
        try:
            for path in files:
                rel = check_relpath(path.relative_to(source).as_posix())
                previous = side.read(rel) if rel in current else None
                if previous is not None:
                    _write_backup(safety, side_name, rel, previous)
                if side_name == "windows" and running(profile["game"]["steam_app_id"], profile["windows"]["game_dir"]):
                    raise SyncError("o jogo foi aberto durante a reposição")
                done.append((Item(rel, "", None, None), side, previous))
                side.write(rel, path.read_bytes())
        except Exception as exc:
            failed = _rollback(done)
            raise SyncError(f"Reposição falhou: {exc}" + (f" (por repor: {failed})" if failed else "")) from exc
    profile["sync"]["auto"] = False  # um restauro nunca se propaga sozinho
    db.save_profile(profile)
    restored = [i.relpath for i, _, _ in done]
    db.add_history(profile["id"], "restauro:" + side_name, True, f"{len(restored)} ficheiro(s) repostos", safety)
    return restored
