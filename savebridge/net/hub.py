"""Fila de tarefas entre o PC (que decide) e o telemóvel (que executa nas pastas autorizadas)."""
from __future__ import annotations

import hmac
import queue
import secrets
import threading
import time

from ..db import Database
from ..paths import MAX_FILE_BYTES, MAX_FILES_PER_FOLDER, check_relpath
from ..sync.sides import FileInfo, sha256

PAIR_TTL = 300
PAIR_ATTEMPTS = 5
ONLINE_WINDOW = 45
JOB_TIMEOUT = 600.0  # pastas grandes são lentas através do SAF


class DeviceError(Exception):
    pass


class Job:
    def __init__(self, op: str, folder_id: str, path: str = "", blob: bytes | None = None):
        self.id = secrets.token_hex(12)
        self.payload = {"id": self.id, "op": op, "folder": folder_id, "path": path}
        if blob is not None:
            self.payload["sha256"] = sha256(blob)
        self.blob = blob
        self.upload: bytes | None = None
        self.result: dict | None = None
        self.done = threading.Event()


class Device:
    def __init__(self):
        self.queue: queue.Queue[Job] = queue.Queue()
        self.jobs: dict[str, Job] = {}
        self.folders: list[dict] = []
        self.apps: list[dict] = []
        self.games_closed = False
        self.last_seen = 0.0


class Hub:
    def __init__(self, db: Database, confirm_pairing=lambda name, address: False):
        self.db = db
        self.confirm_pairing = confirm_pairing
        self.devices: dict[str, Device] = {}
        self._code: str | None = None
        self._code_expires = 0.0
        self._attempts = 0
        self._lock = threading.Lock()

    # emparelhamento
    def start_pairing(self) -> str:
        with self._lock:
            self._code = f"{secrets.randbelow(10**8):08d}"
            self._code_expires = time.monotonic() + PAIR_TTL
            self._attempts = 0
            return self._code

    def pair(self, code: str, name: str, address: str) -> tuple[str, str]:
        with self._lock:
            if not self._code or time.monotonic() > self._code_expires:
                raise DeviceError("não há emparelhamento ativo")
            if not hmac.compare_digest(code.encode(), self._code.encode()):
                self._attempts += 1
                if self._attempts >= PAIR_ATTEMPTS:
                    self._code = None
                raise DeviceError("código errado")
            self._code = None  # um só uso
        if not self.confirm_pairing(name, address):
            raise DeviceError("recusado no computador")
        return self.db.add_device(name)

    # estado
    def device(self, device_id: str) -> Device:
        with self._lock:
            return self.devices.setdefault(device_id, Device())

    def online(self, device_id: str) -> bool:
        device = self.devices.get(device_id)
        # enquanto executa uma tarefa, o telemóvel não envia mais pedidos
        return bool(device) and (bool(device.jobs) or time.monotonic() - device.last_seen < ONLINE_WINDOW)

    def touch(self, device_id: str):
        self.device(device_id).last_seen = time.monotonic()

    def revoke(self, device_id: str):
        self.db.revoke_device(device_id)
        with self._lock:
            self.devices.pop(device_id, None)

    def hello(self, device_id: str, data: dict):
        device = self.device(device_id)

        def clean(items, keys, limit):
            return [{k: str(i.get(k, ""))[:200] for k in keys} for i in items[:limit] if isinstance(i, dict)]

        device.folders = clean(data.get("folders", []), ("id", "label", "package"), 200)
        device.apps = clean(data.get("apps", []), ("package", "label", "version"), 2000)
        device.games_closed = data.get("games_closed") is True
        device.last_seen = time.monotonic()

    def next_job(self, device_id: str, wait: float = 20.0) -> Job | None:
        device = self.device(device_id)
        device.last_seen = time.monotonic()
        try:
            return device.queue.get(timeout=wait)
        except queue.Empty:
            return None

    def run(self, device_id: str, job: Job, timeout: float = JOB_TIMEOUT) -> Job:
        if not self.online(device_id):
            raise DeviceError("O telemóvel não está ligado. Abra o SaveBridge no Android e toque em Ligar.")
        device = self.device(device_id)
        device.jobs[job.id] = job
        device.queue.put(job)
        try:
            if not job.done.wait(timeout):
                job.payload["op"] = "cancelled"
                raise DeviceError("O telemóvel não respondeu a tempo.")
        finally:
            device.jobs.pop(job.id, None)
        if not job.result or job.result.get("ok") is not True:
            raise DeviceError(f"Erro no Android: {(job.result or {}).get('error', 'desconhecido')}")
        return job


class AndroidSide:
    def __init__(self, hub: Hub, device_id: str, folder_id: str, timeout: float = JOB_TIMEOUT):
        self.hub, self.device_id, self.folder_id, self.timeout = hub, device_id, folder_id, timeout

    def _run(self, op, path="", blob=None) -> Job:
        return self.hub.run(self.device_id, Job(op, self.folder_id, path, blob), self.timeout)

    def list(self) -> dict[str, FileInfo]:
        files = self._run("list").result.get("files")
        if not isinstance(files, list) or len(files) > MAX_FILES_PER_FOLDER:
            raise DeviceError("lista de ficheiros inválida ou demasiado grande")
        found = {}
        for entry in files:
            rel = check_relpath(entry["path"])
            if rel.endswith((".sbtmp", ".sbold")):
                continue
            size = int(entry["size"])
            if not 0 <= size <= MAX_FILE_BYTES or rel in found:
                raise DeviceError(f"entrada inválida: {rel}")
            found[rel] = FileInfo(str(entry["sha256"]).lower(), size, float(entry.get("modified", 0)))
        return found

    def read(self, relpath: str) -> bytes:
        job = self._run("read", check_relpath(relpath))
        if job.upload is None:
            raise DeviceError(f"o telemóvel não enviou {relpath}")
        return job.upload

    def write(self, relpath: str, data: bytes) -> None:
        self._run("write", check_relpath(relpath), data)

    def delete(self, relpath: str) -> None:
        self._run("delete", check_relpath(relpath))
