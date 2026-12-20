import asyncio
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse


HTML_PAGE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Capacity Meter</title>
<style>
body { font-family: -apple-system, sans-serif; margin: 20px; background: #f5f5f5; }
h1, h2 { margin-top: 20px; }
.cards { display: flex; gap: 20px; flex-wrap: wrap; }
.card { background: #fff; padding: 15px; border-radius: 8px; min-width: 260px; box-shadow: 0 2px 4px rgba(0,0,0,.1); border-left: 4px solid #999; }
.card.active { border-left-color: #4caf50; }
.card.error { border-left-color: #f44336; }
.card.stopped { border-left-color: #ff9800; }
.card h3 { margin: 0 0 10px 0; }
.row { display: flex; justify-content: space-between; padding: 2px 0; font-size: 14px; }
.row .label { color: #666; }
.controls { margin: 15px 0; }
.controls button { margin-right: 5px; padding: 6px 12px; cursor: pointer; }
table { width: 100%; border-collapse: collapse; margin-top: 20px; background: #fff; }
th, td { padding: 6px 8px; border-bottom: 1px solid #ddd; text-align: left; font-size: 12px; }
th { background: #f0f0f0; position: sticky; top: 0; }
.event-log { margin-top: 20px; background: #333; color: #eee; padding: 10px; font-family: monospace; font-size: 12px; max-height: 200px; overflow-y: auto; border-radius: 4px; white-space: pre-wrap; }
.toast { position: fixed; top: 10px; right: 10px; background: #333; color: #fff; padding: 10px; border-radius: 4px; z-index: 999; display: none; }
</style>
</head>
<body>
<h1>Capacity Meter</h1>
<div class="controls">
  <b>Start:</b>
  <button onclick="startBat(0)">Bat 0</button>
  <button onclick="startBat(1)">Bat 1</button>
  <button onclick="startBat(2)">Bat 2</button>
  &nbsp;&nbsp;<b>Stop:</b>
  <button onclick="stopBat(0)">Bat 0</button>
  <button onclick="stopBat(1)">Bat 1</button>
  <button onclick="stopBat(2)">Bat 2</button>
  <button onclick="stopAll()">Stop All</button>
</div>
<div class="cards" id="cards"></div>
<h2>Event Log</h2>
<div class="event-log" id="events"></div>
<h2>History (last 200 rows)</h2>
<table>
<thead><tr>
  <th>timestamp</th><th>run</th><th>bat</th><th>kind</th>
  <th>charge_mA</th><th>discharge_mA</th><th>soc50_mA</th>
  <th>capacity_mAh</th><th>duration_s</th><th>note</th>
</tr></thead>
<tbody id="history"></tbody>
</table>
<div class="toast" id="toast"></div>
<script>
let lastEvCount = -1;
function fmt(v, d) {
  if (v === null || v === undefined) return "-";
  return (typeof v === "number") ? v.toFixed(d) : String(v);
}
function renderSnapshot(snap) {
  const cards = document.getElementById("cards");
  cards.innerHTML = "";
  [0,1,2].forEach(bn => {
    const b = snap.batteries[bn];
    let cls = "idle";
    if (b.active) {
      if (b.kind === "error") cls = "error";
      else if (b.kind === "stopped") cls = "stopped";
      else cls = "active";
    }
    const card = document.createElement("div");
    card.className = "card " + cls;
    card.innerHTML = `
      <h3>Battery ${bn} ${b.active ? "[" + b.phase + "]" : "(idle)"}</h3>
      <div class="row"><span class="label">State</span><span>${b.state ?? "-"}</span></div>
      <div class="row"><span class="label">Voltage</span><span>${fmt(b.voltage,2)} V</span></div>
      <div class="row"><span class="label">Current</span><span>${fmt(b.current,2)} A</span></div>
      <div class="row"><span class="label">PWM</span><span>${b.pwm ?? "-"}</span></div>
      <div class="row"><span class="label">Integrated</span><span>${b.integrated_mAh != null ? b.integrated_mAh.toFixed(2) + " mAh" : "-"}</span></div>
      <div class="row"><span class="label">Duration</span><span>${b.duration_s != null ? b.duration_s.toFixed(1) + " s" : "-"}</span></div>
      <div class="row"><span class="label">Last measure</span><span>${b.last_measure_mAh != null ? b.last_measure_mAh.toFixed(2) + " mAh" : "-"}</span></div>
    `;
    cards.appendChild(card);
  });
  const evDiv = document.getElementById("events");
  if (snap.events.length !== lastEvCount) {
    lastEvCount = snap.events.length;
    evDiv.textContent = snap.events.slice(-50).map(e => {
      const t = new Date(e.timestamp * 1000).toLocaleTimeString();
      return `[${t}] [${e.level}] ${e.message}`;
    }).join("\n");
    evDiv.scrollTop = evDiv.scrollHeight;
  }
}
function renderHistory(history) {
  const tbody = document.getElementById("history");
  tbody.innerHTML = history.map(r => `
    <tr>
      <td>${r.timestamp ?? ""}</td>
      <td>${r._run_dir ?? ""}</td>
      <td>${r.batnum ?? ""}</td>
      <td>${r.kind ?? ""}</td>
      <td>${r.charge_current_mA ?? ""}</td>
      <td>${r.discharge_current_mA ?? ""}</td>
      <td>${r.soc50_charge_current_mA ?? ""}</td>
      <td>${r.capacity_mAh ?? ""}</td>
      <td>${r.duration_s ?? ""}</td>
      <td>${r.note ?? ""}</td>
    </tr>
  `).join("");
}
function connectWS() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = ev => {
    try {
      const data = JSON.parse(ev.data);
      if (data.snapshot) renderSnapshot(data.snapshot);
      if (data.history) renderHistory(data.history);
    } catch (e) { console.error(e); }
  };
  ws.onclose = () => setTimeout(connectWS, 2000);
}
async function startBat(n) {
  const r = await fetch(`/api/start/${n}`, {method:"POST"});
  const j = await r.json();
  if (!j.ok) toast(j.error);
}
async function stopBat(n) { await fetch(`/api/stop/${n}`, {method:"POST"}); }
async function stopAll() { await fetch(`/api/stop_all`, {method:"POST"}); }
function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.style.display = "block";
  setTimeout(() => t.style.display = "none", 3000);
}
connectWS();
</script>
</body>
</html>
"""


def create_app(shared):
    app = FastAPI()

    @app.get("/")
    async def index():
        return HTMLResponse(HTML_PAGE)

    @app.post("/api/start/{batnum}")
    async def api_start(batnum: int):
        session, err = shared.start_session(batnum)
        if err:
            return {"ok": False, "error": err}
        return {"ok": True}

    @app.post("/api/stop/{batnum}")
    async def api_stop(batnum: int):
        err = shared.stop_session(batnum)
        if err:
            return {"ok": False, "error": err}
        return {"ok": True}

    @app.post("/api/stop_all")
    async def api_stop_all():
        shared.stop_all()
        return {"ok": True}

    @app.get("/api/state")
    async def api_state():
        return shared.get_snapshot()

    @app.get("/api/history")
    async def api_history():
        return shared.get_history(200)

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        try:
            while True:
                await websocket.send_json({
                    "snapshot": shared.get_snapshot(),
                    "history": shared.get_history(200),
                })
                await asyncio.sleep(0.5)
        except WebSocketDisconnect:
            pass
        except Exception:
            pass

    return app