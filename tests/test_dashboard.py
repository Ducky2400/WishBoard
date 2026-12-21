import json
import threading
import urllib.request
from pathlib import Path

from wishboard.checkpoint import CheckpointManager
from wishboard.dashboard import make_server


def _start(store):
    srv = make_server(store, host="127.0.0.1", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, srv.server_address[1]


def test_dashboard_endpoints(store, run_with_ws):
    ws = Path(run_with_ws["workspace"])
    (ws / "a.txt").write_text("1", encoding="utf-8")
    CheckpointManager(store).create(label="init")
    (store.run_dir() / "screenshots" / "sch.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    store.append_event(None, "narrate", "hello cockpit")

    srv, port = _start(store)
    base = f"http://127.0.0.1:{port}"
    try:
        html = urllib.request.urlopen(base + "/", timeout=5).read().decode("utf-8")
        assert "驾驶舱" in html and "动作流" in html

        st = json.loads(urllib.request.urlopen(base + "/api/state", timeout=5).read().decode("utf-8"))
        assert st["state"]["id"] == run_with_ws["id"]
        assert st["events_total"] >= 2

        ev = json.loads(urllib.request.urlopen(base + "/api/events?since=0", timeout=5).read().decode("utf-8"))
        assert any(e["message"] == "hello cockpit" for e in ev["events"])

        shots = json.loads(urllib.request.urlopen(base + "/api/screenshots", timeout=5).read().decode("utf-8"))
        assert shots["files"] == ["sch.png"]
        img = urllib.request.urlopen(base + f"/screenshots/{run_with_ws['id']}/sch.png", timeout=5).read()
        assert img.startswith(b"\x89PNG")

        req = urllib.request.Request(base + "/api/pause", data=json.dumps({"paused": True}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        res = json.loads(urllib.request.urlopen(req, timeout=5).read().decode("utf-8"))
        assert res["ok"] is True and res["paused"] is True
        assert store.load_state()["paused"] is True

        req = urllib.request.Request(base + "/api/rollback", data=json.dumps({}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        res = json.loads(urllib.request.urlopen(req, timeout=5).read().decode("utf-8"))
        assert res["ok"] is True and res["checkpoint"] == "001_init"
    finally:
        srv.shutdown()
        srv.server_close()