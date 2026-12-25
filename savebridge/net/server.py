"""Servidor HTTPS local. Sem token só existe o emparelhamento."""
from __future__ import annotations

import json
import re
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..paths import MAX_FILE_BYTES
from .hub import DeviceError, Hub
from .tls import ensure_certificate

DEFAULT_PORT = 47821
MAX_JSON = 4 * 1024 * 1024
JOB_WAIT = 20.0


class _Handler(BaseHTTPRequestHandler):
    server_version = "SaveBridge"
    sys_version = ""
    timeout = 60

    def log_message(self, *args):  # sem registo de pedidos
        pass

    def _send(self, status: int, body: bytes = b"", kind: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict):
        self._send(status, json.dumps(data).encode())

    def _body(self, limit: int) -> bytes:
        length = int(self.headers.get("Content-Length", "-1"))
        if not 0 <= length <= limit:
            raise ValueError("tamanho inválido")
        data = self.rfile.read(length)
        if len(data) != length:
            raise ValueError("corpo incompleto")
        return data

    def _body_json(self) -> dict:
        data = json.loads(self._body(MAX_JSON) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("JSON inválido")
        return data

    def _device(self) -> str | None:
        header = self.headers.get("Authorization", "")
        return self.server.hub.db.authenticate(header[7:]) if header.startswith("Bearer ") else None

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def _route(self, method: str):
        hub: Hub = self.server.hub
        try:
            if method == "POST" and self.path == "/v1/pair":
                data = self._body_json()
                device_id, token = hub.pair(str(data.get("code", "")), str(data.get("name", "Android"))[:80],
                                            self.client_address[0])
                return self._json(200, {"device_id": device_id, "token": token})
            device_id = self._device()
            if not device_id:
                return self._json(401, {"error": "não autorizado"})
            hub.touch(device_id)
            if method == "POST" and self.path == "/v1/hello":
                hub.hello(device_id, self._body_json())
                return self._json(200, {"ok": True})
            if method == "GET" and self.path == "/v1/job":
                job = hub.next_job(device_id, JOB_WAIT)
                return self._json(200, {"job": job.payload if job else None})
            match = re.fullmatch(r"/v1/(blob|result)/([0-9a-f]{24})", self.path)
            job = match and hub.device(device_id).jobs.get(match[2])
            if not job:
                return self._json(404, {"error": "tarefa desconhecida"})
            if match[1] == "blob" and method == "GET" and job.blob is not None:
                return self._send(200, job.blob, "application/octet-stream")
            if match[1] == "blob" and method == "POST" and job.payload["op"] == "read":
                job.upload = self._body(MAX_FILE_BYTES)
                return self._json(200, {"ok": True})
            if match[1] == "result" and method == "POST":
                job.result = self._body_json()
                job.done.set()
                return self._json(200, {"ok": True})
            return self._json(404, {"error": "não encontrado"})
        except DeviceError as exc:
            self._json(403, {"error": str(exc)})
        except (ValueError, UnicodeDecodeError) as exc:
            self._json(400, {"error": str(exc)})


class Server:
    def __init__(self, hub: Hub, folder: Path, host: str = "0.0.0.0", port: int = DEFAULT_PORT):
        cert, key, self.fingerprint = ensure_certificate(folder)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        self.httpd = ThreadingHTTPServer((host, port), _Handler)
        self.httpd.daemon_threads = True
        # handshake na thread do pedido, para um cliente lento não bloquear os outros
        self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True,
                                                do_handshake_on_connect=False)
        self.httpd.hub = hub
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def pairing_uri(self, address: str, code: str) -> str:
        return f"savebridge://pair?h={address}&p={self.port}&f={self.fingerprint}&c={code}"
