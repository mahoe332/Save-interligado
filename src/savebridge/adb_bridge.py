"""Ponte ADB: o caminho sem root para a pasta Android/data/<jogo>.

O Android bloqueia a leitura direta de Android/data de outro app, mesmo
com "acesso a todos os arquivos", e o seletor de pastas também não deixa
autorizar essa pasta. Quem consegue ler/escrever ali é o ADB (o mesmo
canal oficial de depuração), depois que o usuário pareia o PC uma vez —
por QR code na Depuração sem fio ou pelo cabo USB. É o mesmo mecanismo
que o Arquivos do Android já usa no aparelho do usuário.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

REMOTE_BASES = ("files/Saved Games", "files/SaveGames", "files/Saved",
                "files/SaveData", "files/Documents", "files", "")
SAVE_LIKE_EXTS = (".sav", ".save", ".sjson", ".bin", ".dat", ".json",
                  ".xml", ".sqlite", ".db", ".profile", ".slot")
SAVE_LIKE_NAMES = ("persistent", "activeprofile", "save", "profile")
NON_SAVE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4",
                 ".mkv", ".opus", ".mp3", ".ogg", ".wav", ".heic",
                 ".ulog", ".log", ".dll", ".so", ".cache",
                 ".dxvk-cache", ".vkpipecache")


def find_adb() -> Path | None:
    env = os.environ.get("SAVEBRIDGE_ADB")
    candidates = []
    if env:
        candidates.append(Path(env))
    here = Path(__file__).resolve()
    # app/src/savebridge/adb_bridge.py -> app/tools/adb.exe (pacote pronto)
    candidates += [here.parents[2] / "tools" / "adb.exe",
                   here.parents[3] / "tools" / "adb.exe",
                   Path(sys.executable).parent / "tools" / "adb.exe",
                   Path.cwd() / "tools" / "adb.exe"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which("adb")
    return Path(found) if found else None


class AdbBridge:
    def __init__(self, adb_path: Path | None = None):
        self.adb = adb_path or find_adb()
        self.serial: str | None = None
        self.last_pull_errors: list[str] = []

    @property
    def available(self) -> bool:
        return self.adb is not None

    def _run(self, *args: str, timeout: int = 60) -> tuple[int, str]:
        if not self.adb:
            return 1, "adb não encontrado"
        cmd = [str(self.adb)]
        if self.serial and args and args[0] not in (
                "devices", "mdns", "pair", "connect", "start-server"):
            cmd += ["-s", self.serial]
        cmd += list(args)
        try:
            proc = subprocess.run(
                cmd, capture_output=True, timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out = (proc.stdout or b"").decode("utf-8", "replace")
            err = (proc.stderr or b"").decode("utf-8", "replace")
            return proc.returncode, (out + err).strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc)

    # -- conexão -----------------------------------------------------------
    def devices(self) -> list[str]:
        code, out = self._run("devices", timeout=20)
        if code != 0:
            return []
        serials = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                serials.append(parts[0])
        return serials

    def use_first_device(self) -> str | None:
        serials = self.devices()
        self.serial = serials[0] if serials else None
        return self.serial

    def mdns_services(self) -> list[dict]:
        code, out = self._run("mdns", "services", timeout=20)
        services = []
        if code != 0:
            return services
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 3 and "_adb-tls-" in parts[1]:
                services.append({"name": parts[0], "type": parts[1],
                                 "addr": parts[2]})
        return services

    def pair(self, addr: str, code: str) -> tuple[bool, str]:
        rc, out = self._run("pair", addr, code, timeout=30)
        return rc == 0 and "Successfully paired" in out, out

    def auto_connect(self) -> str | None:
        """Reconecta sem QR: o pareamento é uma vez só, a chave fica
        guardada no PC. Procura o anúncio de conexão do celular na rede
        (Depuração sem fio ligada) ou um cabo USB já autorizado."""
        serial = self.use_first_device()
        if serial:
            return serial
        for svc in self.mdns_services():
            if svc["type"] == "_adb-tls-connect._tcp":
                ok, _ = self.connect(svc["addr"])
                if ok:
                    return svc["addr"]
        return self.use_first_device()

    def connect(self, addr: str) -> tuple[bool, str]:
        rc, out = self._run("connect", addr, timeout=30)
        ok = rc == 0 and ("connected" in out.lower())
        if ok:
            self.serial = addr
        return ok, out

    # -- arquivos no celular -------------------------------------------------
    def shell(self, command: str, timeout: int = 60) -> tuple[int, str]:
        return self._run("shell", command, timeout=timeout)

    def list_remote_files(self, remote_dir: str) -> list[dict]:
        """[{rel, size}] dos arquivos de save sob remote_dir (sem mídia/logs)."""
        rc, out = self.shell(
            f"find {shlex.quote(remote_dir)} -type f 2>/dev/null | head -n 500")
        if rc != 0 or not out:
            return []
        files = []
        for path in out.splitlines():
            path = path.strip()
            if not path.startswith(remote_dir + "/"):
                continue
            rel = path[len(remote_dir) + 1:]
            lower = rel.lower()
            if any(part in ("cache", "code_cache", "no_backup",
                            ".savebridge-lixeira")
                   for part in lower.split("/")):
                continue
            if lower.startswith("files/layouts/") or \
                    lower.startswith("files/ftpconfig/") or \
                    ".savebridge-backup-" in lower or \
                    lower.endswith(".savebridge-tmp"):
                continue
            if lower.rsplit("/", 1)[-1] in (
                    "pipelines.bin", "shader_cache.bin") or \
                    lower.rsplit("/", 1)[-1].endswith("_cache.bin") or \
                    lower.endswith(NON_SAVE_EXTS) or \
                    lower.endswith("/.nomedia") or lower == ".nomedia":
                continue
            files.append({"rel": rel, "remote": path})
        return files

    def describe_package_folder(self, package: str) -> str:
        """Listagem (só nomes) da pasta do jogo, para o log detalhado
        mostrar onde o save realmente está quando não é achado."""
        data, own, obb = (shlex.quote(p) for p in (
            f"/sdcard/Android/data/{package}", f"/sdcard/{package}",
            f"/sdcard/Android/obb/{package}"))
        rc, out = self.shell(
            f"ls -la {data} 2>&1; "
            f"find {data} {own} {obb} -maxdepth 3 2>/dev/null | head -n 80")
        return out if rc == 0 else f"(erro {rc}: {out})"

    # Varredura geral e superficial: só olha os nomes das pastas de
    # primeiro nível nos lugares onde jogo costuma ficar, e só
    # aprofunda na pasta cujo nome bate com o jogo. Recompilado a
    # partir de arquivo data nem sempre mora em Android/data.
    SHALLOW_ROOTS = ("/sdcard", "/sdcard/Android/data",
                     "/sdcard/Android/obb", "/sdcard/Documents",
                     "/sdcard/Download", "/sdcard/Games")

    @staticmethod
    def _squash(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower())

    def _shallow_game_folders(self, package: str,
                              title: str) -> list[str]:
        needles = {self._squash(package),
                   self._squash(package.rsplit(".", 1)[-1])}
        title_squashed = self._squash(title)
        if len(title_squashed) >= 4:
            needles.add(title_squashed)
        tokens = [self._squash(t) for t in re.split(r"[^A-Za-z0-9]+", title)
                  if len(t) >= 4]
        # Sigla do título: pasta "DBFZ" é Dragon Ball FighterZ.
        initials = "".join(t[0] for t in
                           re.split(r"[^A-Za-z0-9]+", title.lower()) if t)
        if len(initials) >= 3:
            needles.add(initials)
        aliases = {"dragonballfighterz": "dbfz",
                   "narutoshippudenultimateninjastorm4": "narutostorm4"}
        if self._squash(title) in aliases:
            needles.add(aliases[self._squash(title)])
        found: list[str] = []
        for root in self.SHALLOW_ROOTS:
            rc, out = self.shell(f"ls -1 {shlex.quote(root)} 2>/dev/null")
            if rc != 0 or not out:
                continue
            for name in out.splitlines():
                name = name.strip()
                if not name:
                    continue
                squashed = self._squash(name)
                if squashed in needles or \
                        any(n and (n in squashed or squashed in n)
                            for n in needles if len(n) >= 4) or \
                        (tokens and all(t in squashed
                                        for t in tokens[:2])):
                    found.append(f"{root}/{name}")
        # Pasta padrão do pacote sempre entra, mesmo sem bater o nome.
        standard = f"/sdcard/Android/data/{package}"
        if standard not in found:
            found.insert(0, standard)
        return found

    def candidate_for_package(self, package: str,
                              title: str = "",
                              pc_save_path: str = "",
                              pc_save_files: list | None = None) -> dict | None:
        """Melhor pasta de save do jogo via ADB.

        Dois tipos de jogo no aparelho do usuário: nativo de Android
        (save em Android/data/<pacote>/files/..., ex.: Absolum) e
        recompilado a partir de arquivo data (save junto dos
        arquivos do jogo, onde quer que a pasta dele esteja). A
        varredura é geral e superficial; só aprofunda na pasta que
        tem o nome do jogo."""
        def save_like(rel: str) -> bool:
            name = rel.rsplit("/", 1)[-1].lower()
            return name.endswith(SAVE_LIKE_EXTS) or \
                name.startswith(SAVE_LIKE_NAMES)

        self.last_scan_detail = []
        for folder in self._shallow_game_folders(package, title):
            self.last_scan_detail.append(f"pasta casada: {folder}")
            # Primeiro só as subpastas com nome de save (save, saved,
            # savedata, steamcloud, remote...): evita listar os 500+
            # arquivos do jogo inteiro para achar meia dúzia de saves.
            _rc, dirs = self.shell(
                f"find {shlex.quote(folder)} -maxdepth 4 -type d "
                "\\( -iname '*save*' -o -iname '*saved*' "
                "-o -iname 'steamcloud' -o -iname 'remote' \\) "
                "2>/dev/null | head -n 20")
            save_dirs = [d.strip() for d in dirs.splitlines() if d.strip()]
            # Mais fundo primeiro: Saved Games/Hades vale mais que
            # Saved Games (o jogo lê de dentro da subpasta dele).
            save_dirs.sort(key=lambda d: -d.count("/"))
            # Filtro pelo arquivo em si: procura no celular o mesmo
            # nome de arquivo do save do PC (Profile1.sav) e a pasta
            # onde ele está é onde a sincronização deve ocorrer.
            for fname in (pc_save_files or [])[:5]:
                _rc, hits = self.shell(
                    f"find {shlex.quote(folder)} -maxdepth 6 -type f "
                    f"-iname {shlex.quote(fname)} 2>/dev/null | head -n 5")
                parents = []
                for hit in hits.splitlines():
                    hit = hit.strip()
                    if "/" in hit:
                        parents.append(hit.rsplit("/", 1)[0])
                if parents:
                    save_dirs = parents + save_dirs
                    break
            # Filtro pelo caminho do PC: Documents/Saved Games/Hades
            # no PC vira */Saved Games/Hades dentro da pasta do jogo
            # no celular, que copia a estrutura da versão de PC.
            if pc_save_path:
                parts = [p for p in pc_save_path.replace("\\", "/")
                         .split("/") if p]
                for tail_len in (3, 2):
                    if len(parts) < tail_len:
                        continue
                    tail = "/".join(parts[-tail_len:])
                    _rc, hits = self.shell(
                        f"find {shlex.quote(folder)} -maxdepth 6 -type d "
                        f"-ipath {shlex.quote('*/' + tail)} 2>/dev/null")
                    found_dirs = [d.strip() for d in hits.splitlines()
                                  if d.strip()]
                    if found_dirs:
                        save_dirs = found_dirs + save_dirs
                        break
            remotes = save_dirs + (
                [f"{folder}/{base}" if base else folder
                 for base in REMOTE_BASES]
                if folder.endswith("/" + package) else [folder])
            for remote in remotes:
                files = self.list_remote_files(remote)
                self.last_scan_detail.append(
                    f"  {remote}: {len(files)} arquivo(s) ["
                    + ", ".join(f["rel"] for f in files[:30]) + "]")
                # Tamanho e data de tudo na pasta, inclusive o que não
                # dá para ler (pipelines.bin): se ele muda ao salvar
                # no jogo, é o save compactado; se não muda, é cache.
                _rc, listing = self.shell(
                    f"ls -la {shlex.quote(remote)} 2>/dev/null")
                for line in listing.splitlines():
                    self.last_scan_detail.append(f"    {line}")
                if not files:
                    continue
                # Pasta só com cache/config não é save (caso Hades:
                # files/ só tinha pipelines.bin e o save de verdade
                # estava em outro lugar).
                if not any(save_like(f["rel"]) for f in files):
                    continue
                remote, files = self._narrow_to_save_folder(
                    remote, files)
                # Saved Games/Hades/* no celular x Saved Games/Hades
                # direto no PC: se todos os saves estão numa única
                # subpasta, ela é a pasta do save.
                tops = {f["rel"].split("/")[0] for f in files
                        if "/" in f["rel"]}
                if len(tops) == 1 and all("/" in f["rel"]
                                          for f in files):
                    top = tops.pop()
                    remote = remote + "/" + top
                    files = [{"rel": f["rel"][len(top) + 1:]}
                             for f in files]
                return {"path": f"adb://{remote}", "confidence": 0.97,
                        "files": [{"rel": f["rel"]} for f in files]}
        return None

    @staticmethod
    def _narrow_to_save_folder(remote: str, files: list[dict]):
        """Aponta para a subpasta que é o save de verdade, para não
        sincronizar o resto do jogo junto. Casos reais do log:
        Ren'Py guarda em files/saves/*.save (e files/data.rpa é o jogo,
        não save); Absolum guarda em files/GuardCrushGames/Absolum/
        Save.bin."""
        rels = [f["rel"] for f in files]
        for prefix in ("saves/",):
            inside = [f for f in files if f["rel"].startswith(prefix)]
            if inside and any(f["rel"].endswith((".save", "persistent"))
                              for f in inside):
                return remote + "/" + prefix.rstrip("/"), [
                    {"rel": f["rel"][len(prefix):]} for f in inside]
        # Recompilado de PC: pasta do jogo inteiro, save numa subpasta
        # conhecida (Saved Games, saves, SteamCloud, steam/remote).
        # Sincronizar a pasta inteira traz o jogo todo e falha.
        for marker in ("/saved games/", "/savegames/", "/savedata/",
                       "/steamcloud/", "/steam/remote/", "/saves/"):
            inside = [f for f in files
                      if marker in ("/" + f["rel"].lower())]
            if inside and len(inside) < len(files):
                cut = ("/" + inside[0]["rel"].lower()).index(marker)
                prefix = inside[0]["rel"][:cut + len(marker) - 2]
                chosen = [f for f in files
                          if f["rel"].lower().startswith(
                              prefix.lower() + "/")]
                return remote + "/" + prefix, [
                    {"rel": f["rel"][len(prefix) + 1:]} for f in chosen]
        for rel in rels:
            if rel.endswith("/Save.bin") or rel.endswith("/save.bin"):
                folder = rel.rsplit("/", 1)[0]
                inside = [f for f in files
                          if f["rel"].startswith(folder + "/")]
                return remote + "/" + folder, [
                    {"rel": f["rel"][len(folder) + 1:]} for f in inside]
        return remote, files

    def recent_save_files(self, days: int = 14) -> str:
        """Arquivos com cara de save alterados recentemente em todo o
        armazenamento compartilhado, com data. É o instrumento para
        achar onde um recompilado guarda o save de verdade: jogue,
        salve no aparelho e o arquivo que acabou de mudar aparece
        aqui, mesmo fora de Android/data."""
        rc, out = self.shell(
            "find /sdcard -maxdepth 6 -type f "
            "\\( -iname '*.sav' -o -iname '*.save' -o -iname 'save*.bin' "
            "-o -iname '*profile*.sav' -o -iname 'persistent' "
            "-o -iname '*.sjson' \\) -mtime -" + str(days) +
            " 2>/dev/null | head -n 60", timeout=120)
        if rc != 0 or not out.strip():
            return "(nenhum arquivo de save recente no armazenamento " \
                "compartilhado — o save pode estar dentro do próprio " \
                "app, onde nem o ADB alcança sem root)"
        lines = []
        for path in out.splitlines():
            path = path.strip()
            if not path:
                continue
            _rc, stamp = self.shell(
                f"stat -c '%y %s bytes' {shlex.quote(path)} 2>/dev/null")
            lines.append(f"{stamp.strip()}  {path}")
        return "\n".join(sorted(lines, reverse=True))

    def config_hints(self, package: str) -> str:
        """Lê .ini/.log da pasta do jogo: recompilado costuma apontar
        ali onde ficam os arquivos data e o save."""
        rc, out = self.shell(
            f"for f in /sdcard/Android/data/{package}/files/*.ini "
            f"/sdcard/Android/data/{package}/files/*.log; do "
            "[ -f \"$f\" ] && echo \"== $f\" && head -n 40 \"$f\"; "
            "done 2>/dev/null", timeout=60)
        return out.strip()[:4000]

    def run_as_probe(self, package: str) -> str:
        """O app deixa o ADB agir como ele (run-as)? Só funciona se o
        APK for depurável — recompilado muitas vezes é. Se deixar,
        dá para ler/escrever até o arquivo fechado do save."""
        rc, out = self.shell(
            f"run-as {package} ls -la files 2>&1 | head -n 30",
            timeout=30)
        return out.strip()[:2000] or f"(sem resposta, rc={rc})"

    def package_flags(self, package: str) -> str:
        """O app permite backup pelo ADB? É a última porta sem root
        para tirar uma amostra do save fechado e estudar o formato."""
        rc, out = self.shell(
            f"dumpsys package {package} 2>/dev/null | "
            "grep -E 'flags=|privateFlags=|allowBackup|debuggable' "
            "| head -n 10", timeout=30)
        return out.strip()[:1000] or f"(sem resposta, rc={rc})"

    def pull_folder(self, remote_dir: str, local_dir: Path) -> int:
        local_dir.mkdir(parents=True, exist_ok=True)
        self.last_pull_errors = []
        sent = 0
        for entry in self.list_remote_files(remote_dir):
            target = local_dir / entry["rel"]
            target.parent.mkdir(parents=True, exist_ok=True)
            rc, out = self._run("pull", entry["remote"], str(target),
                                timeout=120)
            if rc == 0 and target.is_file() and target.stat().st_size > 0:
                sent += 1
            else:
                self.last_pull_errors.append(
                    f"{entry['rel']}: rc={rc} {out[:200]}")
        return sent

    def push_folder(self, local_dir: Path, remote_dir: str) -> int:
        """Envia o espelho de volta, com cópia de segurança da pasta
        inteira no celular antes de trocar qualquer arquivo."""
        import time
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup = f"{remote_dir}.savebridge-backup-{stamp}"
        self.shell(f"cp -r {shlex.quote(remote_dir)} "
                   f"{shlex.quote(backup)} 2>/dev/null; "
                   f"mkdir -p {shlex.quote(remote_dir)}")
        sent = 0
        for path in sorted(local_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(local_dir).as_posix()
            if ".savebridge-backup-" in rel or \
                    rel.endswith(".savebridge-tmp"):
                continue
            remote = f"{remote_dir}/{rel}"
            parent = remote.rsplit("/", 1)[0]
            self.shell(f"mkdir -p {shlex.quote(parent)}")
            rc, _ = self._run("push", str(path), remote, timeout=120)
            if rc == 0:
                sent += 1
        self._trash_removed(local_dir, remote_dir, stamp)
        return sent

    def _trash_removed(self, local_dir: Path, remote_dir: str,
                       stamp: str) -> None:
        """O que a sincronização tirou do espelho sai também do celular
        (para uma lixeira), senão voltaria na próxima vez."""
        keep = {p.relative_to(local_dir).as_posix()
                for p in local_dir.rglob("*") if p.is_file()}
        if not keep:
            return
        trash = f"{remote_dir}.savebridge-lixeira-{stamp}"
        for entry in self.list_remote_files(remote_dir):
            if entry["rel"] in keep:
                continue
            target = f"{trash}/{entry['rel']}"
            parent = target.rsplit("/", 1)[0]
            self.shell(f"mkdir -p {shlex.quote(parent)} && "
                       f"mv {shlex.quote(entry['remote'])} {shlex.quote(target)}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()
