from __future__ import annotations
import asyncio
import json
import os
import time
import threading
from typing import List

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse

from .config import Config
from .session_manager import SessionManager
from .state import ChartPoint, SessionStatus


INDEX_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Battery Cycler</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
 body { font-family: system-ui, sans-serif; margin: 16px; background: #f5f5f5; }
 .cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
 .card { background: #fff; padding: 12px; border-radius: 8px; box-shadow: 0 1px 3px #0002; }
 .card h3 { margin: 0 0 8px; }
 .row { display: flex; justify-content: space-between; font-size: 14px; }
 .charts { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; }
 canvas { width: 100% !important; height: 140px !important; }
 .controls { margin: 8px 0; }
 button { padding: 4px 10px; margin-right: 4px; }
 .history { background: #fff; padding: 12px; border-radius: 8px; margin-top: 16px; }
 table { width: 100%; border-collapse: collapse; font-size: 13px; }
 th, td { padding: 4px 6px; border-bottom: 1px solid #eee; text-align: left; }
 .win { margin-left: 8px; font-size: 12px; }
</style>
</head>
<body>
<h1>Battery Cycler</h1>
<div class="cards" id="cards"></div>
<div class="history">
  <h3>History (last 200 rows, current run)</h3>
  <table id="hist"><thead><tr>
    <th>time</th><th>bat</th><th>cycle</th><th>kind</th><th>cap mAh</th><th>dur s</th><th>note</th>
  </tr></thead><tbody></tbody></table>
</div>
<script>
const charts = {};
const stateMap = {};

function ensureCard(bn) {
  if (document.getElementById('card-'+bn)) return;
  const c = document.createElement('div');
  c.className = 'card'; c.id = 'card-'+bn;
  c.innerHTML = `
    <h3>Bat ${bn}</h3>
    <div class="row"><span>Status</span><span id="st-${bn}">-</span></div>
    <div class="row"><span>Phase</span><span id="ph-${bn}">-</span></div>
    <div class="row"><span>Cycle</span><span id="cy-${bn}">-</span></div>
    <div class="row"><span>State</span><span id="bs-${bn}">-</span></div>
    <div class="row"><span>V / I</span><span id="vi-${bn}">-</span></div>
    <div class="row"><span>Duration</span><span id="du-${bn}">-</span></div>
    <div class="controls">
      <button onclick="send({cmd:'start', batnum:${bn}})">start</button>
      <button onclick="send({cmd:'stop', batnum:${bn}})">stop</button>
      <select class="win" id="win-${bn}" onchange="setWindow(${bn})">
        <option value="300">5m</option>
        <option value="900" selected>15m</option>
        <option value="3600">1h</option>
        <option value="all">all</option>
      </select>
      <a href="/api/download/${bn}" download><button>CSV</button></a>
    </div>
    <div class="charts">
      <canvas id="cv-${bn}"></canvas>
      <canvas id="ci-${bn}"></canvas>
      <canvas id="cc-${bn}"></canvas>
    </div>
  `;
  document.getElementById('cards').appendChild(c);

  charts[bn] = {
    v: mkChart('cv-'+bn, 'V', '#0a7'),
    i: mkChart('ci-'+bn, 'A', '#07a'),
    c: mkChart('cc-'+bn, 'mAh', '#a70'),
  };
}

function mkChart(id, label, color) {
  return new Chart(document.getElementById(id), {
    type: 'line',
    data: { datasets: [{ label, borderColor: color, data: [], tension: 0.1, pointRadius: 0 }] },
    options: {
      animation: false, parsing: false,
      scales: {
        x: { type: 'linear', ticks: { maxTicksLimit: 6, callback: v => new Date(v*1000).toLocaleTimeString() } },
        y: { beginAtZero: false }
      },
      plugins: { legend: { display: false } }
    }
  });
}

function setWindow(bn) {
  const sel = document.getElementById('win-'+bn).value;
  const win = sel === 'all' ? 'all' : parseInt(sel);
  fetch(`/api/charts/${bn}?window=${win}`).then(r => r.json()).then(pts => {
    charts[bn].v.data.datasets[0].data = pts.map(p => ({x:p.t,y:p.v}));
    charts[bn].i.data.datasets[0].data = pts.map(p => ({x:p.t,y:p.i}));
    charts[bn].c.data.datasets[0].data = pts.filter(p=>p.c!=null).map(p => ({x:p.t,y:p.c}));
    charts[bn].v.update(); charts[bn].i.update(); charts[bn].c.update();
  });
}

function send(obj) { if (ws && ws.readyState===1) ws.send(JSON.stringify(obj)); }

let ws;
function connectWS() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.type === 'state') {
      m.data.forEach(row => {
        ensureCard(row.batnum);
        stateMap[row.batnum] = row;
        document.getElementById('st-'+row.batnum).textContent = row.session_status;
        document.getElementById('ph-'+row.batnum).textContent = row.phase || '-';
        document.getElementById('cy-'+row.batnum).textContent = `${row.cycle}/${row.num_cycles}`;
        document.getElementById('bs-'+row.batnum).textContent = row.state || '-';
        document.getElementById('vi-'+row.batnum).textContent =
          row.voltage!=null ? `${row.voltage.toFixed(2)}V / ${row.current.toFixed(2)}A` : '-';
        document.getElementById('du-'+row.batnum).textContent =
          row.duration_s ? row.duration_s.toFixed(0)+'s' : '-';
      });
    } else if (m.type === 'point') {
      const bn = m.batnum;
      ensureCard(bn);
      const pt = m.point;
      const c = charts[bn];
      c.v.data.datasets[0].data.push({x:pt.t,y:pt.v});
      c.i.data.datasets[0].data.push({x:pt.t,y:pt.i});
      if (pt.c != null) c.c.data.datasets[0].data.push({x:pt.t,y:pt.c});
      const win = document.getElementById('win-'+bn)?.value || '900';
      if (win !== 'all') {
        const cutoff = pt.t - parseInt(win);
        [c.v,c.i,c.c].forEach(ch => {
          ch.data.datasets[0].data = ch.data.datasets[0].data.filter(p => p.x >= cutoff);
        });
      }
      c.v.update('none'); c.i.update('none'); c.c.update('none');
    } else if (m.type === 'history') {
      const tb = document.querySelector('#hist tbody');
      tb.innerHTML = '';
      m.data.forEach(r => {
        const tr = document.createElement('tr');
        tr.innerHTML = `<td>${r.t}</td><td>${r.batnum}</td><td>${r.cycle}</td>
          <td>${r.kind}</td><td>${r.capacity_mAh}</td><td>${r.duration_s}</td><td>${r.note}</td>`;
        tb.appendChild(tr);
      });
    }
  };
  ws.onclose = () => setTimeout(connectWS, 1000);
}

function init() {
  connectWS();
  [0,1,2].forEach(bn => {
    ensureCard(bn);
    setWindow(bn);
  });
}
window.onload = init;
</script>
</body>
</html>
"""


def _downsample(points: List[ChartPoint], max_pts: int = 2000) -> List[ChartPoint]:
    if len(points) <= max_pts:
        return points
    step = len(points) // max_pts
    out = []
    for i in range(0, len(points), step):
        bucket = points[i:i + step]
        if not bucket:
            continue
        avg_v = sum(p.voltage for p in bucket) / len(bucket)
        avg_i = sum(p.current for p in bucket) / len(bucket)
        last_cap = next((p.capacity_mAh for p in reversed(bucket) if p.capacity_mAh is not None), None)
        out.append(ChartPoint(
            timestamp=bucket[0].timestamp,
            voltage=avg_v, current=avg_i, pwm=bucket[0].pwm,
            state=bucket[0].state, capacity_mAh=last_cap,
        ))
    return out


def create_app(config: Config, mgr: SessionManager) -> FastAPI:
    app = FastAPI()
    program_start_ts = time.time()

    @app.get("/")
    async def index():
        return HTMLResponse(INDEX_HTML)

    @app.get("/api/state")
    async def api_state():
        return JSONResponse(mgr.status_snapshot())

    @app.get("/api/charts/{batnum}")
    async def api_charts(batnum: int, window: str = "900"):
        buf = mgr.buffers.get(batnum)
        if not buf:
            return JSONResponse([])
        pts = buf.snapshot()
        if window != "all":
            try:
                win_s = float(window)
                cutoff = time.time() - win_s
                pts = [p for p in pts if p.timestamp >= cutoff]
            except ValueError:
                pass
        pts = _downsample(pts)
        return JSONResponse([
            {"t": p.timestamp, "v": p.voltage, "i": p.current,
             "c": p.capacity_mAh, "s": p.state}
            for p in pts
        ])

    @app.get("/api/download/{batnum}")
    async def api_download(batnum: int):
        lg = mgr.loggers.get(batnum)
        if not lg or not os.path.exists(lg.capacity_path):
            return JSONResponse({"error": "no file"}, status_code=404)
        return FileResponse(lg.capacity_path, filename=f"capacity_bat{batnum}.csv")

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        try:
            while True:
                # periodic state push
                await ws.send_json({"type": "state", "data": mgr.status_snapshot()})
                # history push
                await ws.send_json({"type": "history", "data": _read_history(mgr)})
                # new points since last send
                await asyncio.sleep(0.5)
        except WebSocketDisconnect:
            return

    return app


def _read_history(mgr: SessionManager, max_rows: int = 200):
    """Read last N rows from all logs/run_*/capacity.csv created after program start."""
    import csv as _csv
    rows = []
    logs_dir = mgr.config.logs_dir
    if not os.path.isdir(logs_dir):
        return rows
    for name in os.listdir(logs_dir):
        if not name.startswith("run_"):
            continue
        p = os.path.join(logs_dir, name, "capacity.csv")
        if not os.path.exists(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                rd = _csv.DictReader(f, delimiter=";")
                for r in rd:
                    r["_run"] = name
                    rows.append(r)
        except Exception:
            continue
    rows.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
    return rows[:max_rows]


def run_web(config: Config, mgr: SessionManager) -> None:
    app = create_app(config, mgr)
    uvicorn.run(app, host=config.web_host, port=config.web_port, log_level="warning")
