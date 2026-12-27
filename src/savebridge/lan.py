"""Comunicação LAN autenticada entre Windows e o companion Android.

Fluxo: o Windows mostra um código de pareamento de 6 dígitos (válido por
5 minutos, uso único). O Android envia o código + id do aparelho e recebe
um token. Todas as chamadas seguintes exigem o token. Sem token, nada —
o servidor nunca expõe arquivos sem autenticação.

Transporte: HTTPS na rede local com certificado próprio do PC; o app
fixa a impressão digital anunciada na descoberta (ideia do SaveBridge
0.9.0). Sem certificado, cai para HTTP com token — o token não é a
senha de nada além deste pareamento e pode ser revogado.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import socket
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import __version__
from .discovery import sanitize_relative_path
from .sync import MAX_FILE_SIZE, atomic_copy, hash_file, scan_tree

PAIRING_TTL_SECONDS = 300
DEFAULT_PORT = 8765
DISCOVERY_PORT = 8766
DISCOVERY_MAGIC = b"SAVEBRIDGE_DISCOVER"


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class PairingManager:
    """Código de pareamento temporário + tokens por aparelho (hash no banco)."""

    def __init__(self, db):
        self.db = db
        self._code: str | None = None
        self._expires = 0.0
        self._lock = threading.Lock()

    def new_code(self) -> str:
        with self._lock:
            self._code = f"{secrets.randbelow(1_000_000):06d}"
            self._expires = time.time() + PAIRING_TTL_SECONDS
            return self._code

    @property
    def code_active(self) -> bool:
        return self._code is not None and time.time() < self._expires

    def pair(self, code: str, device_id: str, device_name: str) -> str | None:
        with self._lock:
            if not self.code_active or not hmac.compare_digest(code or "", self._code):
                return None
            self._code = None  # uso único
        token = secrets.token_urlsafe(32)
        self.db.save_pairing(device_id, device_name, _token_hash(token))
        return token

    def check(self, device_id: str, token: str) -> bool:
        stored = self.db.pairing_token_hash(device_id or "")
        if not stored or not token:
            return False
        return hmac.compare_digest(stored, _token_hash(token))


class SaveBridgeServer:
    """Servidor LAN do lado Windows. Expõe apenas a pasta espelho configurada."""

    def __init__(self, db, mirror_root: str | Path, port: int = DEFAULT_PORT,
                 host: str = "0.0.0.0", ssl_context=None,
                 fingerprint: str = ""):
        self.db = db
        self.mirror_root = Path(mirror_root)
        self.mirror_root.mkdir(parents=True, exist_ok=True)
        self.pairing = PairingManager(db)
        self.port = port
        self.host = host
        self.ssl_context = ssl_context
        self.fingerprint = fingerprint
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        # Apps Android reportados pelo companion no último /apps.
        self.android_apps: list[dict] = []
        self.android_report: dict = {}
        self.report_version = 0
        self.pending_pair_requests: list[dict] = []
        self._pair_tokens: dict[str, str] = {}
        self.jobs: list[dict] = []
        self.job_results: dict[str, dict] = {}
        self.last_summary: dict = {}
        self.sync_requested = False
        self.steam_titles: list[str] = []
        self.events: list[str] = []  # para o log detalhado (sem tokens)
        self._discovery_thread: threading.Thread | None = None
        self._discovery_stop = threading.Event()

    # -- ciclo de vida ----------------------------------------------------
    def start(self) -> int:
        handler = _make_handler(self)
        self._httpd = ThreadingHTTPServer((self.host, self.port), handler)
        if self.ssl_context:
            self._httpd.socket = self.ssl_context.wrap_socket(
                self._httpd.socket, server_side=True)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None

    def _event(self, text: str) -> None:
        self.events.append(text)
        del self.events[:-200]

    def drain_events(self) -> list[str]:
        events, self.events = self.events, []
        return events

    # -- descoberta automática na rede local ------------------------------
    def start_discovery(self) -> None:
        """Responde ao broadcast do celular para ele achar o PC sozinho."""
        def serve():
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("", DISCOVERY_PORT))
                sock.settimeout(1.0)
            except OSError:
                return
            while not self._discovery_stop.is_set():
                try:
                    data, addr = sock.recvfrom(1024)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if data.strip() == DISCOVERY_MAGIC:
                    reply = json.dumps({
                        "app": "SaveBridge", "port": self.port,
                        "version": __version__,
                        "tls": bool(self.ssl_context),
                        "fingerprint": self.fingerprint}).encode()
                    try:
                        sock.sendto(reply, addr)
                    except OSError:
                        pass
            sock.close()

        self._discovery_stop.clear()
        self._discovery_thread = threading.Thread(target=serve, daemon=True)
        self._discovery_thread.start()

    def stop_discovery(self) -> None:
        self._discovery_stop.set()

    # -- pareamento com confirmação no PC (sem digitar código) ------------
    def request_pairing(self, device_id: str, device_name: str) -> str:
        request_id = secrets.token_urlsafe(16)
        self.pending_pair_requests = [
            r for r in self.pending_pair_requests
            if r["device_id"] != device_id]
        self.pending_pair_requests.append(
            {"request_id": request_id, "device_id": device_id,
             "device_name": device_name, "created_at": time.time()})
        self._event(f"pedido de pareamento recebido de {device_name}")
        return request_id

    def approve_pairing(self, request_id: str) -> bool:
        for req in list(self.pending_pair_requests):
            if req["request_id"] == request_id:
                self.pending_pair_requests.remove(req)
                token = secrets.token_urlsafe(32)
                self.db.save_pairing(req["device_id"], req["device_name"],
                                     _token_hash(token))
                self._pair_tokens[request_id] = token
                self._event(f"pareamento aprovado: {req['device_name']}")
                return True
        return False

    def deny_pairing(self, request_id: str) -> None:
        self.pending_pair_requests = [
            r for r in self.pending_pair_requests
            if r["request_id"] != request_id]
        self._pair_tokens[request_id] = ""
        self._event("pareamento recusado no PC")

    def pair_result(self, request_id: str) -> str | None:
        """None = aguardando; '' = recusado; texto = token (uso único)."""
        if request_id in self._pair_tokens:
            return self._pair_tokens.pop(request_id)
        if any(r["request_id"] == request_id
               for r in self.pending_pair_requests):
            return None
        return ""

    # -- fila de trabalhos para o celular ----------------------------------
    def queue_job(self, job: dict) -> str:
        job = dict(job)
        job["job_id"] = secrets.token_urlsafe(12)
        self.jobs.append(job)
        self._event(f"trabalho enfileirado para o celular: {job.get('type')} "
                    f"{job.get('title', '')} ({job.get('android_path', '')})")
        return job["job_id"]

    def take_jobs(self) -> list[dict]:
        jobs, self.jobs = self.jobs, []
        return jobs

    # -- operações (testáveis sem HTTP) -----------------------------------
    def safe_path(self, rel: str) -> Path | None:
        clean = sanitize_relative_path(rel)
        if clean is None:
            return None
        target = (self.mirror_root / clean).resolve()
        if self.mirror_root.resolve() not in target.parents and \
                target != self.mirror_root.resolve():
            return None
        return target

    def list_files(self, rel: str = "") -> list[dict]:
        base = self.safe_path(rel) if rel else self.mirror_root
        if base is None or not base.is_dir():
            return []
        return [{"rel": e.rel, "size": e.size, "sha256": e.sha256}
                for e in scan_tree(base).values()]


def _make_handler(server: SaveBridgeServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # sem log de conteúdo pessoal
            pass

        def _send_json(self, code: int, payload: dict):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self, max_bytes: int = 1024 * 1024) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > max_bytes:
                server._event(f"corpo grande demais recusado: {length} bytes")
                return {}
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                return {}

        def _authed(self) -> bool:
            return server.pairing.check(self.headers.get("X-Device-Id", ""),
                                        self.headers.get("X-Token", ""))

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/status":
                return self._send_json(200, {"app": "SaveBridge",
                                             "version": __version__,
                                             "pairing_open": server.pairing.code_active})
            if parsed.path == "/pair-result":
                request_id = parse_qs(parsed.query).get("request_id", [""])[0]
                token = server.pair_result(request_id)
                if token is None:
                    return self._send_json(202, {"status": "aguardando"})
                if token == "":
                    return self._send_json(403, {"error": "pareamento recusado no PC"})
                return self._send_json(200, {"token": token,
                                             "version": __version__})
            if not self._authed():
                server._event(f"acesso recusado (não pareado): GET {parsed.path}")
                return self._send_json(401, {"error": "não pareado"})
            if parsed.path == "/sync-summary":
                return self._send_json(200, server.last_summary or
                                       {"status": "sem resultado ainda"})
            if parsed.path == "/steam-games":
                return self._send_json(
                    200, {"games": server.steam_titles})
            if parsed.path == "/jobs":
                return self._send_json(200, {"jobs": server.take_jobs()})
            if parsed.path == "/files":
                rel = parse_qs(parsed.query).get("path", [""])[0]
                return self._send_json(200, {"files": server.list_files(rel)})
            if parsed.path == "/download":
                rel = parse_qs(parsed.query).get("path", [""])[0]
                target = server.safe_path(rel)
                if target is None or not target.is_file():
                    return self._send_json(404, {"error": "arquivo não encontrado"})
                data = target.read_bytes()
                server._event(f"enviado ao celular: {rel} ({len(data)} bytes)")
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Sha256", hash_file(target))
                self.end_headers()
                self.wfile.write(data)
                return
            return self._send_json(404, {"error": "rota desconhecida"})

        def do_POST(self):
            parsed = urlparse(self.path)
            if parsed.path == "/pair":
                body = self._read_json()
                token = server.pairing.pair(str(body.get("code", "")),
                                            str(body.get("device_id", "")),
                                            str(body.get("device_name", "Android")))
                if token is None:
                    return self._send_json(403, {"error": "código inválido ou expirado"})
                return self._send_json(200, {"token": token, "version": __version__})
            if parsed.path == "/pair-request":
                body = self._read_json()
                device_id = str(body.get("device_id", ""))
                if not device_id:
                    return self._send_json(400, {"error": "device_id faltando"})
                request_id = server.request_pairing(
                    device_id, str(body.get("device_name", "Android")))
                return self._send_json(200, {"request_id": request_id,
                                             "status": "confirme no PC"})
            if not self._authed():
                return self._send_json(401, {"error": "não pareado"})
            if parsed.path == "/report":
                body = self._read_json(max_bytes=16 * 1024 * 1024)
                server.android_report = body
                server.android_apps = list(body.get("apps", []))[:2000]
                server.report_version += 1
                server._event(
                    f"relatório do celular recebido: "
                    f"{len(server.android_apps)} app(s), permissão de "
                    f"arquivos={body.get('all_files_access')}")
                return self._send_json(200, {"ok": True,
                                             "apps": len(server.android_apps)})
            if parsed.path == "/job-result":
                body = self._read_json()
                server.job_results[str(body.get("job_id", ""))] = body
                server._event(f"resultado do celular: ok={body.get('ok')} "
                              f"{body.get('detail', '')}")
                return self._send_json(200, {"ok": True})
            if parsed.path == "/sync-request":
                server.sync_requested = True
                server._event("sincronização pedida pelo celular")
                return self._send_json(200, {"ok": True})
            if parsed.path == "/apps":
                body = self._read_json()
                server.android_apps = list(body.get("apps", []))[:2000]
                return self._send_json(200, {"ok": True,
                                             "count": len(server.android_apps)})
            if parsed.path == "/upload":
                rel = parse_qs(parsed.query).get("path", [""])[0]
                target = server.safe_path(rel)
                if target is None:
                    return self._send_json(400, {"error": "caminho inválido"})
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > MAX_FILE_SIZE:
                    return self._send_json(413, {"error": "tamanho inválido"})
                data = self.rfile.read(length)
                expected = self.headers.get("X-Sha256", "")
                if expected and hashlib.sha256(data).hexdigest() != expected:
                    return self._send_json(422, {"error": "hash não confere; nada gravado"})
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + ".savebridge-tmp")
                tmp.write_bytes(data)
                tmp.replace(target)  # substituição atômica
                server._event(f"recebido do celular: {rel} ({length} bytes)")
                return self._send_json(200, {"ok": True, "sha256": hash_file(target)})
            return self._send_json(404, {"error": "rota desconhecida"})

    return Handler


class SaveBridgeClient:
    """Cliente do protocolo (usado em testes e por ferramentas; o Android
    implementa o mesmo protocolo em Kotlin)."""

    def __init__(self, base_url: str, device_id: str = "pc-test", token: str = ""):
        self.base_url = base_url.rstrip("/")
        self.device_id = device_id
        self.token = token

    def _request(self, method: str, path: str, body: bytes | None = None,
                 headers: dict | None = None):
        req = urllib.request.Request(self.base_url + path, data=body, method=method)
        req.add_header("X-Device-Id", self.device_id)
        if self.token:
            req.add_header("X-Token", self.token)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.headers, resp.read()

    def status(self) -> dict:
        _, _, data = self._request("GET", "/status")
        return json.loads(data)

    def pair(self, code: str, device_name: str = "Android") -> str:
        body = json.dumps({"code": code, "device_id": self.device_id,
                           "device_name": device_name}).encode()
        _, _, data = self._request("POST", "/pair", body,
                                   {"Content-Type": "application/json"})
        self.token = json.loads(data)["token"]
        return self.token

    def request_pairing(self, device_name: str = "Android") -> str:
        body = json.dumps({"device_id": self.device_id,
                           "device_name": device_name}).encode()
        _, _, data = self._request("POST", "/pair-request", body,
                                   {"Content-Type": "application/json"})
        return json.loads(data)["request_id"]

    def pair_result(self, request_id: str) -> str | None:
        try:
            _, _, data = self._request(
                "GET", f"/pair-result?request_id={quote(request_id)}")
        except Exception:
            return ""
        payload = json.loads(data)
        return payload.get("token")  # None enquanto aguarda (202)

    def report(self, report: dict) -> dict:
        body = json.dumps(report).encode()
        _, _, data = self._request("POST", "/report", body,
                                   {"Content-Type": "application/json"})
        return json.loads(data)

    def take_jobs(self) -> list[dict]:
        _, _, data = self._request("GET", "/jobs")
        return json.loads(data)["jobs"]

    def report_apps(self, apps: list[dict]) -> dict:
        body = json.dumps({"apps": apps}).encode()
        _, _, data = self._request("POST", "/apps", body,
                                   {"Content-Type": "application/json"})
        return json.loads(data)

    def list_files(self, rel: str = "") -> list[dict]:
        _, _, data = self._request("GET", f"/files?path={quote(rel)}")
        return json.loads(data)["files"]

    def upload(self, rel: str, local_path: str | Path) -> dict:
        data = Path(local_path).read_bytes()
        _, _, resp = self._request(
            "POST", f"/upload?path={quote(rel)}", data,
            {"Content-Type": "application/octet-stream",
             "X-Sha256": hashlib.sha256(data).hexdigest()})
        return json.loads(resp)

    def download(self, rel: str, local_path: str | Path) -> str:
        _, headers, data = self._request("GET", f"/download?path={quote(rel)}")
        expected = headers.get("X-Sha256", "")
        if expected and hashlib.sha256(data).hexdigest() != expected:
            raise IOError("hash do download não confere; arquivo descartado")
        target = Path(local_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".savebridge-tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        return expected
