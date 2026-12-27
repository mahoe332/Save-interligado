"""Motor de sincronização seguro entre duas pastas (Windows ↔ Android espelhado).

Regras inegociáveis:
- nunca alterar o único exemplar: backup versionado antes de sobrescrever;
- conflito = os dois lados mudaram desde o último manifesto (nunca decidir
  só pela data de modificação);
- substituição atômica (arquivo temporário + rename no mesmo volume);
- dry-run mostra o plano sem tocar em nada;
- se a validação pós-cópia falhar, restaura o backup.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from .discovery import sanitize_relative_path

MAX_FILE_SIZE = 512 * 1024 * 1024  # save maior que isso é suspeito; aborta

# Só isto é removido do lado perdedor sem histórico de sincronização. A
# pasta do PC pode ter outros arquivos (config, dados do jogo): ficam.
FORCE_DELETE_EXTS = (".sav", ".save", ".sjson", ".slot", ".profile")


def _belongs_to_save(rel: str, last_manifest: dict) -> bool:
    name = rel.rsplit("/", 1)[-1].lower()
    return (name == "persistent" or name.endswith(FORCE_DELETE_EXTS)
            or any(rel in last_manifest.get(k, {}) for k in ("a", "b")))


@dataclass
class FileEntry:
    rel: str
    size: int
    sha256: str
    mtime: float


@dataclass
class SyncPlan:
    direction: str                       # android_to_windows | windows_to_android | bidirectional
    copies: list[tuple[str, str]] = field(default_factory=list)   # (rel, origem: 'a'|'b')
    deletes: list[tuple[str, str]] = field(default_factory=list)  # (rel, lado)
    conflicts: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)

    @property
    def has_work(self) -> bool:
        return bool(self.copies or self.deletes)

    def describe(self) -> list[str]:
        lines = []
        for rel, side in self.copies:
            origem = "Android → Windows" if side == "a" else "Windows → Android"
            lines.append(f"copiar ({origem}): {rel}")
        for rel, side in self.deletes:
            lines.append(f"remover do {'Android' if side == 'a' else 'Windows'}: {rel}")
        for rel in self.conflicts:
            lines.append(f"CONFLITO (os dois lados mudaram): {rel}")
        if not lines:
            lines.append("nada a fazer — os dois lados já estão iguais")
        return lines


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scan_tree(root: str | Path) -> dict[str, FileEntry]:
    root = Path(root)
    entries: dict[str, FileEntry] = {}
    if not root.is_dir():
        return entries
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith(".savebridge-tmp") \
                and ".savebridge-backup-" not in path.name \
                and ".savebridge-lixeira" not in path.parts:
            rel = path.relative_to(root).as_posix()
            if sanitize_relative_path(rel) is None:
                continue
            stat = path.stat()
            entries[rel] = FileEntry(rel, stat.st_size, hash_file(path), stat.st_mtime)
    return entries


def manifest_of(entries: dict[str, FileEntry]) -> dict:
    return {rel: {"size": e.size, "sha256": e.sha256} for rel, e in entries.items()}


def plan_sync(a: dict[str, FileEntry], b: dict[str, FileEntry],
              last_manifest: dict, direction: str = "bidirectional") -> SyncPlan:
    """a = Android (espelho local), b = Windows. last_manifest = última sync."""
    plan = SyncPlan(direction=direction)
    last_a = last_manifest.get("a", {})
    last_b = last_manifest.get("b", {})
    for rel in sorted(set(a) | set(b)):
        ea, eb = a.get(rel), b.get(rel)
        if ea and eb and ea.sha256 == eb.sha256:
            plan.unchanged.append(rel)
            continue
        changed_a = (ea.sha256 if ea else None) != (last_a.get(rel, {}).get("sha256"))
        changed_b = (eb.sha256 if eb else None) != (last_b.get(rel, {}).get("sha256"))
        first_sync = rel not in last_a and rel not in last_b
        if direction == "android_to_windows":
            if ea:
                plan.copies.append((rel, "a"))
            elif eb and not first_sync:
                plan.deletes.append((rel, "b"))
            continue
        if direction == "windows_to_android":
            if eb:
                plan.copies.append((rel, "b"))
            elif ea and not first_sync:
                plan.deletes.append((rel, "a"))
            continue
        # bidirecional
        if first_sync and ea and eb:
            plan.conflicts.append(rel)   # dois saves diferentes, sem histórico
        elif changed_a and changed_b:
            plan.conflicts.append(rel)
        elif changed_a:
            plan.copies.append((rel, "a")) if ea else plan.deletes.append((rel, "b"))
        elif changed_b:
            plan.copies.append((rel, "b")) if eb else plan.deletes.append((rel, "a"))
        elif ea and not eb:
            plan.copies.append((rel, "a"))
        elif eb and not ea:
            plan.copies.append((rel, "b"))
    return plan


def make_backup(root: str | Path, backup_base: str | Path, label: str) -> Path | None:
    """Copia versionada da pasta inteira. None se a pasta estiver vazia/inexistente."""
    root = Path(root)
    if not root.is_dir() or not any(root.rglob("*")):
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = Path(backup_base) / f"{label}-{stamp}"
    suffix = 1
    while dest.exists():
        suffix += 1
        dest = Path(backup_base) / f"{label}-{stamp}-{suffix}"
    shutil.copytree(root, dest, ignore=shutil.ignore_patterns(
        "*.savebridge-tmp", "*.savebridge-backup-*", ".savebridge-lixeira"))
    return dest


def atomic_copy(src: Path, dst: Path) -> None:
    if src.stat().st_size > MAX_FILE_SIZE:
        raise ValueError(f"arquivo grande demais para um save: {src} "
                         f"({src.stat().st_size} bytes)")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".savebridge-tmp")
    shutil.copyfile(src, tmp)
    if hash_file(tmp) != hash_file(src):
        tmp.unlink(missing_ok=True)
        raise IOError(f"validação falhou ao copiar {src.name}; destino intacto")
    os.replace(tmp, dst)  # atômico no mesmo volume


@dataclass
class SyncResult:
    plan: SyncPlan
    dry_run: bool
    backups: list[str] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    new_manifest: dict = field(default_factory=dict)


def execute_sync(android_dir: str | Path, windows_dir: str | Path,
                 backup_base: str | Path, last_manifest: dict | None = None,
                 direction: str = "bidirectional", dry_run: bool = False,
                 resolve_conflicts: str | None = None,
                 force_side: str | None = None,
                 game_label: str = "jogo") -> SyncResult:
    """resolve_conflicts: None (não toca nos conflitos) | 'android' |
    'windows'. Conflito nunca é resolvido pela data do arquivo: quem
    decide é o usuário, mesmo no modo de um clique."""
    android_dir, windows_dir = Path(android_dir), Path(windows_dir)
    a, b = scan_tree(android_dir), scan_tree(windows_dir)
    plan = plan_sync(a, b, last_manifest or {}, direction)
    if not a or not b:
        # Um lado vazio (pasta nova, pc-saves de outra extração) não
        # apaga o save do outro: só recebe a cópia.
        plan.deletes = []
    result = SyncResult(plan=plan, dry_run=dry_run)
    if dry_run:
        return result

    if force_side in ("android", "windows"):
        # O conjunto do save viaja inteiro de um lado só: misturar
        # arquivos dos dois lados (ex.: saves do celular com o
        # persistent do PC) pode deixar o save "corrompido" no jogo.
        side = "a" if force_side == "android" else "b"
        source, dest = (a, b) if side == "a" else (b, a)
        other = "b" if side == "a" else "a"
        if not source:
            plan.copies, plan.deletes, plan.conflicts = [], [], []
            result.errors.append("o lado escolhido não tem arquivos de "
                                 "save; nada foi alterado.")
            return result
        plan.copies = [(rel, side) for rel in sorted(source)
                       if rel not in dest or dest[rel].sha256 != source[rel].sha256]
        plan.deletes = [(rel, other) for rel in sorted(set(dest) - set(source))
                        if _belongs_to_save(rel, last_manifest or {})]
        plan.conflicts = []
    copies = list(plan.copies)
    if resolve_conflicts in ("android", "windows"):
        side = "a" if resolve_conflicts == "android" else "b"
        copies += [(rel, side) for rel in plan.conflicts]
    elif plan.conflicts and direction == "bidirectional":
        result.errors.append(
            f"{len(plan.conflicts)} conflito(s) sem resolução — nada foi "
            "sobrescrito nesses arquivos. Escolha qual lado vence.")
        # arquivos sem conflito ainda sincronizam; conflitos ficam intactos.

    # Backup dos dois lados antes de qualquer escrita, organizado em
    # backups/mobile/<jogo>/<data> e backups/pc/<jogo>/<data>: é o save
    # substituído de cada plataforma, guardado dentro da pasta do
    # programa no PC.
    slug = "".join(c if c.isalnum() or c in "-_" else "-"
                   for c in game_label).strip("-") or "jogo"
    # Sem nada a escrever não há cópia: senão, sincronizações repetidas
    # empurrariam para fora (retenção) o backup do save substituído.
    sides = ((android_dir, "mobile"), (windows_dir, "pc"))
    for root, side in sides if (copies or plan.deletes) else ():
        backup = make_backup(root, Path(backup_base) / side / slug,
                             "save")
        if backup:
            result.backups.append(str(backup))

    roots = {"a": android_dir, "b": windows_dir}
    try:
        for rel, side in copies:
            src = roots[side] / rel
            dst = roots["b" if side == "a" else "a"] / rel
            if not src.is_file():
                continue
            atomic_copy(src, dst)
            result.applied.append(f"{rel} ({'Android→Windows' if side == 'a' else 'Windows→Android'})")
        for rel, side in plan.deletes:
            target = roots[side] / rel
            if target.is_file():
                target.unlink()
                result.applied.append(f"removido: {rel}")
    except Exception as exc:  # restaura a partir do backup mais recente de cada lado
        result.errors.append(f"erro durante a sincronização: {exc}")
        for backup_path in result.backups:
            side = Path(backup_path).parent.parent.name
            target = android_dir if side == "mobile" else windows_dir
            restore_backup(backup_path, target)
        result.errors.append("backups restaurados; os saves voltaram ao estado anterior")
        return result

    result.new_manifest = {"a": manifest_of(scan_tree(android_dir)),
                           "b": manifest_of(scan_tree(windows_dir))}
    return result


def mirror_is_complete(mirror: str | Path, expected: int) -> bool:
    """O celular entregou pelo menos os arquivos que a varredura viu?
    Espelho incompleto pareceria "apagado no celular" e apagaria no PC."""
    received = len(scan_tree(mirror))
    return received > 0 and received >= expected


def prune_backups(backup_base: str | Path, keep: int = 15) -> int:
    """Mantém só as cópias mais recentes por jogo e lado
    (backups/mobile/<jogo>/..., backups/pc/<jogo>/...)."""
    removed = 0
    base = Path(backup_base)
    if not base.is_dir():
        return 0
    for side in ("mobile", "pc"):
        side_dir = base / side
        if not side_dir.is_dir():
            continue
        for game_dir in side_dir.iterdir():
            if not game_dir.is_dir():
                continue
            copies = sorted((d for d in game_dir.iterdir() if d.is_dir()),
                            key=lambda d: d.name, reverse=True)
            for old in copies[keep:]:
                shutil.rmtree(old, ignore_errors=True)
                removed += 1
    return removed


def restore_backup(backup_dir: str | Path, target_dir: str | Path) -> None:
    backup_dir, target_dir = Path(backup_dir), Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    for path in backup_dir.rglob("*"):
        if path.is_file():
            atomic_copy(path, target_dir / path.relative_to(backup_dir))
