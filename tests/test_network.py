"""Emparelhamento e sincronização por HTTPS real, com um telemóvel simulado."""
import http.client
import json
import ssl
import threading

import pytest

from savebridge.net import server as server_module
from savebridge.net.hub import AndroidSide, DeviceError, Hub
from savebridge.net.server import Server
from savebridge.sync import engine
from savebridge.sync.sides import LocalSide, sha256


class Phone:
    def __init__(self, port, folder):
        self.port, self.token, self.side = port, "", LocalSide(folder)
        self.stop = threading.Event()

    def call(self, method, path, body=None):
        context = ssl._create_unverified_context()
        con = http.client.HTTPSConnection("127.0.0.1", self.port, context=context, timeout=10)
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        con.request(method, path, data, headers)
        response = con.getresponse()
        payload = response.read()
        con.close()
        return response.status, payload

    def pair(self, code):
        status, body = self.call("POST", "/v1/pair", {"code": code, "name": "Teste"})
        if status == 200:
            self.token = json.loads(body)["token"]
        return status

    def serve(self):
        while not self.stop.is_set():
            job = json.loads(self.call("GET", "/v1/job")[1])["job"]
            if not job:
                continue
            result = {"ok": True}
            if job["op"] == "list":
                result["files"] = [{"path": k, "size": v.size, "sha256": v.sha256}
                                   for k, v in self.side.list().items()]
            elif job["op"] == "read":
                self.call("POST", f"/v1/blob/{job['id']}", self.side.read(job["path"]))
            elif job["op"] == "write":
                data = self.call("GET", f"/v1/blob/{job['id']}")[1]
                assert sha256(data) == job["sha256"]
                self.side.write(job["path"], data)
            else:
                self.side.delete(job["path"])
            self.call("POST", f"/v1/result/{job['id']}", result)


@pytest.fixture
def net(tmp_path, db, monkeypatch):
    monkeypatch.setattr(server_module, "JOB_WAIT", 0.05)
    hub = Hub(db, lambda name, address: True)
    server = Server(hub, tmp_path, "127.0.0.1", 0)
    server.start()
    (tmp_path / "phone").mkdir()
    phone = Phone(server.port, tmp_path / "phone")
    yield hub, server, phone
    phone.stop.set()
    server.stop()


def test_unauthenticated_and_bad_code(net):
    hub, _, phone = net
    assert phone.call("GET", "/v1/job")[0] == 401
    code = hub.start_pairing()
    wrong = "0" * 8 if code != "0" * 8 else "1" * 8
    for _ in range(5):
        assert phone.pair(wrong) == 403
    assert phone.pair(code) == 403  # invalidado após 5 tentativas


def test_device_with_running_job_stays_online(net):
    hub, *_ = net
    device = hub.device("d")
    device.last_seen = -1000.0
    assert not hub.online("d")
    device.jobs["x"] = object()
    assert hub.online("d")


def test_rejected_on_pc(net):
    hub, _, phone = net
    hub.confirm_pairing = lambda *_: False
    assert phone.pair(hub.start_pairing()) == 403
    assert not hub.db.devices()


def test_full_sync_over_https_and_revoke(net, pair, db):
    hub, _, phone = net
    profile, _, windows, backups = pair
    assert phone.pair(hub.start_pairing()) == 200
    device_id = db.devices()[0]["id"]
    assert phone.call("POST", "/v1/hello", {"games_closed": True, "folders": [], "apps": []})[0] == 200
    profile["android"]["device_id"] = device_id
    phone.side.write("sub/slot.sav", b"do telemovel")
    windows.write("pc.sav", b"do pc")
    threading.Thread(target=phone.serve, daemon=True).start()
    android = AndroidSide(hub, device_id, "f1", timeout=10)
    plan = engine.make_plan(db, profile, android, windows)
    engine.execute(db, plan, android, windows, backups, dry_run=False, confirmed=True,
                   allow_experimental=True, android_closed=True, running=lambda *_: False)
    assert windows.read("sub/slot.sav") == b"do telemovel"
    assert phone.side.read("pc.sav") == b"do pc"
    phone.stop.set()
    hub.revoke(device_id)
    assert phone.call("GET", "/v1/job")[0] == 401
    with pytest.raises(DeviceError):
        android.list()
