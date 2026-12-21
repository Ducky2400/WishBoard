"""旁观驾驶舱：本地网页（仅绑定 127.0.0.1）。

- 实时动作流（SSE 轮询 events.jsonl）
- 检查点时间线 + 一键回滚
- 阶段截图展示（runs/<id>/screenshots/）
- 暂停 / 继续
"""

from __future__ import annotations

import json
import mimetypes
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .checkpoint import CheckpointError, CheckpointManager
from .runstore import RunNotFoundError, RunStore

COCKPIT_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>许愿板 WishBoard · 驾驶舱</title>
<style>
  :root { --bg:#0b1020; --panel:#121a2e; --line:#22304d; --fg:#e6edf7; --muted:#8fa3c0; --acc:#4da3ff; --ok:#3ddc97; --warn:#ffb454; --bad:#ff6b6b; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); font:14px/1.5 "Segoe UI", "Microsoft YaHei", system-ui, sans-serif; }
  header { display:flex; align-items:center; gap:16px; padding:14px 22px; background:linear-gradient(90deg,#101a33,#0e1730); border-bottom:1px solid var(--line); position:sticky; top:0; z-index:2; }
  header h1 { font-size:17px; margin:0; letter-spacing:.5px; }
  .badge { padding:2px 10px; border-radius:999px; border:1px solid var(--line); font-size:12px; color:var(--muted); }
  .badge.stage { color:var(--acc); border-color:#2b5a94; }
  .badge.paused { color:var(--warn); border-color:#7a5a22; }
  .badge.grade { color:var(--ok); border-color:#1e6f54; }
  .spacer { flex:1; }
  button { background:#1b2a49; color:var(--fg); border:1px solid var(--line); border-radius:8px; padding:6px 12px; cursor:pointer; font-size:13px; }
  button:hover { border-color:var(--acc); }
  button.warn { color:var(--warn); }
  button.bad { color:var(--bad); }
  main { display:grid; grid-template-columns: 1.25fr 1fr; gap:16px; padding:18px 22px; max-width:1500px; margin:0 auto; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:14px 16px; }
  .card h2 { font-size:13px; color:var(--muted); margin:0 0 10px; font-weight:600; letter-spacing:.5px; text-transform:uppercase; }
  .wish { font-size:15px; margin-bottom:4px; }
  .meta { color:var(--muted); font-size:12px; }
  #feed { height: 62vh; overflow-y:auto; display:flex; flex-direction:column; gap:6px; }
  .ev { padding:7px 10px; border-radius:8px; background:#0f1729; border-left:3px solid var(--line); font-size:13px; }
  .ev .ts { color:var(--muted); font-size:11px; margin-right:8px; font-variant-numeric:tabular-nums; }
  .ev .kind { color:var(--acc); font-size:11px; margin-right:8px; }
  .ev.checkpoint { border-left-color: var(--ok); }
  .ev.rollback, .ev.verify.fail, .ev.error { border-left-color: var(--bad); }
  .ev.stage { border-left-color: var(--warn); }
  .ev.control { border-left-color: var(--warn); }
  .side { display:flex; flex-direction:column; gap:16px; }
  #ckpts { display:flex; flex-direction:column; gap:8px; max-height:30vh; overflow-y:auto; }
  .ck { display:flex; align-items:center; gap:10px; padding:8px 10px; background:#0f1729; border-radius:8px; }
  .ck .name { font-family:Consolas,monospace; font-size:12px; color:var(--ok); }
  .ck .note { color:var(--muted); font-size:12px; flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .ck button { padding:2px 8px; font-size:12px; }
  #shots { display:grid; grid-template-columns:repeat(auto-fill,minmax(150px,1fr)); gap:8px; }
  #shots img { width:100%; border-radius:8px; border:1px solid var(--line); background:#0b1020; }
  .empty { color:var(--muted); font-size:13px; }
  .foot { color:var(--muted); font-size:12px; padding:0 22px 22px; max-width:1500px; margin:0 auto; }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<header>
  <h1>许愿板 WishBoard · 驾驶舱</h1>
  <span id="runBadge" class="badge">run —</span>
  <span id="stageBadge" class="badge stage">stage —</span>
  <span id="gradeBadge" class="badge grade" style="display:none"></span>
  <span id="pausedBadge" class="badge paused" style="display:none">已暂停</span>
  <span class="spacer"></span>
  <span id="conn" class="badge">连接中…</span>
  <button id="pauseBtn" class="warn">暂停</button>
</header>
<main>
  <section class="card">
    <div class="wish" id="wish">（尚无运行，请先执行 wishboard run start）</div>
    <div class="meta" id="meta"></div>
    <h2 style="margin-top:14px">动作流 · 时间线</h2>
    <div id="feed"><div class="empty">等待事件…</div></div>
  </section>
  <aside class="side">
    <section class="card">
      <h2>检查点</h2>
      <div id="ckpts"><div class="empty">尚无检查点</div></div>
    </section>
    <section class="card">
      <h2>阶段截图</h2>
      <div id="shots"><div class="empty">尚无截图（把截图放进 runs/&lt;id&gt;/screenshots/）</div></div>
    </section>
  </aside>
</main>
<div class="foot">只读旁路 + 本地控制（暂停 / 回滚）。数据来源：.wishboard/runs/&lt;run_id&gt;/ · 仅监听 127.0.0.1</div>
<script>
const qs = new URLSearchParams(location.search);
let runId = qs.get("run") || "";
let lastCount = 0;
let paused = false;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;"}[c]));

async function api(path, opts) { const r = await fetch(path, opts); if (!r.ok) throw new Error(r.status); return r.json(); }

function renderEvent(ev) {
  const div = document.createElement("div");
  const cls = ["ev", ev.kind || ""];
  if (ev.kind === "verify" && ev.ok === false) cls.push("fail");
  div.className = cls.join(" ");
  const ts = (ev.ts || "").replace("T", " ").replace("+00:00", "").replace("Z", "");
  div.innerHTML = `<span class="ts">${esc(ts.slice(11, 19))}</span><span class="kind">${esc(ev.kind || "")}</span>${esc(ev.message || "")}`;
  return div;
}

function appendEvents(events) {
  const feed = $("feed");
  if (lastCount === 0) feed.innerHTML = "";
  for (const ev of events) feed.appendChild(renderEvent(ev));
  feed.scrollTop = feed.scrollHeight;
}

function renderState(st) {
  if (!st) return;
  $("runBadge").textContent = "run " + st.id.slice(-6);
  $("stageBadge").textContent = "stage " + (st.stage || "—");
  $("wish").textContent = st.wish || st.title || "（未填写愿望）";
  $("meta").textContent = `标题：${st.title || "—"} · 更新：${(st.updated_at || "").replace("T", " ").slice(0, 19)}`;
  paused = !!st.paused;
  $("pausedBadge").style.display = paused ? "" : "none";
  $("pauseBtn").textContent = paused ? "继续" : "暂停";
  if (st.grade) { $("gradeBadge").style.display = ""; $("gradeBadge").textContent = "定级 " + st.grade; }
  const box = $("ckpts");
  const cks = st.checkpoints || [];
  if (!cks.length) { box.innerHTML = '<div class="empty">尚无检查点</div>'; }
  else {
    box.innerHTML = "";
    for (const c of cks.slice().reverse()) {
      const row = document.createElement("div");
      row.className = "ck";
      row.innerHTML = `<span class="name">${esc(c.name)}</span><span class="note">${esc(c.note || "")} · ${c.file_count} 文件</span>`;
      const btn = document.createElement("button");
      btn.className = "bad";
      btn.textContent = "回滚";
      btn.onclick = async () => {
        if (!confirm(`确定回滚到检查点 ${c.name}？当前工作区未保存的改动会被覆盖。`)) return;
        btn.disabled = true;
        try { await api("/api/rollback?run=" + encodeURIComponent(runId), { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({ checkpoint: c.name }) }); }
        catch (e) { alert("回滚失败：" + e.message); }
        btn.disabled = false;
      };
      row.appendChild(btn);
      box.appendChild(row);
    }
  }
}

async function refreshShots() {
  try {
    const data = await api("/api/screenshots?run=" + encodeURIComponent(runId));
    const box = $("shots");
    if (!data.files.length) return;
    box.innerHTML = "";
    for (const f of data.files) {
      const img = document.createElement("img");
      img.src = `/screenshots/${encodeURIComponent(runId)}/${encodeURIComponent(f)}?t=${Date.now()}`;
      img.alt = f;
      box.appendChild(img);
    }
  } catch (e) { /* ignore */ }
}

async function init() {
  let data;
  try { data = await api("/api/state" + (runId ? "?run=" + encodeURIComponent(runId) : "")); }
  catch (e) { $("conn").textContent = "未连接"; return; }
  if (!data.state) { $("conn").textContent = "无运行"; $("wish").textContent = "尚无运行，请先执行 wishboard run start"; return; }
  runId = data.state.id;
  renderState(data.state);
  $("conn").textContent = "实时";
  const stream = new EventSource("/api/stream?run=" + encodeURIComponent(runId));
  stream.onmessage = (e) => {
    const payload = JSON.parse(e.data);
    if (payload.reset) { $("feed").innerHTML = ""; lastCount = 0; }
    if (payload.events && payload.events.length) appendEvents(payload.events);
    if (payload.state) renderState(payload.state);
    lastCount = payload.total ?? lastCount;
  };
  stream.onerror = () => { $("conn").textContent = "重连中…"; };
  $("pauseBtn").onclick = async () => {
    try { await api("/api/pause?run=" + encodeURIComponent(runId), { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({ paused: !paused }) }); }
    catch (e) { alert("操作失败：" + e.message); }
  };
  await refreshShots();
  setInterval(refreshShots, 4000);
  // 状态（检查点、阶段）每 2 秒刷新一次
  setInterval(async () => { try { const d = await api("/api/state?run=" + encodeURIComponent(runId)); if (d.state) renderState(d.state); } catch (e) {} }, 2000);
}
init();
</script>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    store: RunStore
    server_version = "WishBoardCockpit/0.1"

    # 由 make_server 注入
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        if self.server.verbose:  # type: ignore[attr-defined]
            super().log_message(fmt, *args)

    # ------------------------------------------------------------------ helpers
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _run_id(self, query: dict) -> str | None:
        rid = (query.get("run") or [None])[0]
        try:
            return self.store.resolve(rid)
        except RunNotFoundError:
            return None

    def _body_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    # ------------------------------------------------------------------ GET
    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        query = parse_qs(url.query)
        try:
            if url.path == "/" or url.path == "/index.html":
                self._send(200, COCKPIT_HTML.encode("utf-8"), "text/html; charset=utf-8")
                return
            if url.path == "/api/state":
                rid = self._run_id(query)
                if not rid:
                    self._json(200, {"state": None})
                    return
                state = self.store.load_state(rid)
                total = len(self.store.read_events(rid))
                self._json(200, {"state": state, "events_total": total})
                return
            if url.path == "/api/events":
                rid = self._run_id(query)
                if not rid:
                    self._json(200, {"events": [], "total": 0})
                    return
                since = int((query.get("since") or ["0"])[0])
                events = self.store.read_events(rid, since=since)
                self._json(200, {"events": events, "total": since + len(events)})
                return
            if url.path == "/api/screenshots":
                rid = self._run_id(query)
                files: list[str] = []
                if rid:
                    d = self.store.run_dir(rid) / "screenshots"
                    if d.is_dir():
                        files = sorted(p.name for p in d.iterdir() if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"})
                self._json(200, {"files": files})
                return
            if url.path == "/api/stream":
                self._sse(query)
                return
            if url.path.startswith("/screenshots/"):
                self._serve_screenshot(url.path)
                return
            self._json(404, {"error": "not found"})
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            try:
                self._json(500, {"error": str(exc)})
            except Exception:  # noqa: BLE001
                pass

    def _serve_screenshot(self, path: str) -> None:
        parts = [p for p in path.split("/") if p]
        # /screenshots/<run_id>/<file>
        if len(parts) != 3:
            self._json(404, {"error": "not found"})
            return
        _, rid, filename = parts
        if "/" in filename or "\\" in filename or filename in {".", ".."}:
            self._json(400, {"error": "bad filename"})
            return
        try:
            run_dir = self.store.run_dir(rid)
        except RunNotFoundError:
            self._json(404, {"error": "run not found"})
            return
        target = (run_dir / "screenshots" / filename).resolve()
        if not str(target).startswith(str((run_dir / "screenshots").resolve())):
            self._json(400, {"error": "bad path"})
            return
        if not target.is_file():
            self._json(404, {"error": "not found"})
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send(200, target.read_bytes(), ctype)

    def _sse(self, query: dict) -> None:
        rid = self._run_id(query)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        since = 0
        first = True
        try:
            while True:
                if rid:
                    events = self.store.read_events(rid, since=since)
                    since += len(events)
                    try:
                        state = self.store.load_state(rid)
                    except Exception:  # noqa: BLE001
                        state = None
                    if events or first:
                        payload = {"events": events, "total": since, "state": state, "reset": first and since == 0}
                        first = False
                        self.wfile.write(f"data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                else:
                    if first:
                        self.wfile.write(b"data: {\"events\":[],\"total\":0,\"state\":null,\"reset\":true}\n\n")
                        self.wfile.flush()
                        first = False
                time.sleep(0.8)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    # ------------------------------------------------------------------ POST
    def do_POST(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        query = parse_qs(url.query)
        rid = self._run_id(query)
        if not rid:
            self._json(404, {"error": "run not found"})
            return
        body = self._body_json()
        try:
            if url.path == "/api/pause":
                paused = body.get("paused")
                if paused is None:
                    paused = not self.store.load_state(rid).get("paused", False)
                state = self.store.set_paused(rid, paused=bool(paused))
                self._json(200, {"ok": True, "paused": state["paused"]})
                return
            if url.path == "/api/rollback":
                ck = body.get("checkpoint")
                res = CheckpointManager(self.store).rollback(rid, checkpoint=ck)
                self._json(200, {"ok": True, **res})
                return
            self._json(404, {"error": "not found"})
        except (CheckpointError, RunNotFoundError, ValueError) as exc:
            self._json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"ok": False, "error": str(exc)})


def make_server(store: RunStore | None = None, host: str = "127.0.0.1", port: int = 8765, verbose: bool = False) -> ThreadingHTTPServer:
    store = store or RunStore()

    class Handler(_Handler):
        pass

    Handler.store = store
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.verbose = verbose  # type: ignore[attr-defined]
    return srv


def serve(store: RunStore | None = None, host: str = "127.0.0.1", port: int = 8765, verbose: bool = False) -> None:
    srv = make_server(store, host, port, verbose)
    print(f"WishBoard 驾驶舱: http://{host}:{port}/  （Ctrl+C 退出）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()