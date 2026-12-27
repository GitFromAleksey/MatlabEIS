from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import math
from pathlib import Path
import secrets
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from serial.tools import list_ports

from . import __version__
from .auth import Auth, COOKIE
from .config import ConfigError, GLOBAL_FIELDS
from .controller import CommandError, Engine
from .history import plot, cycle_rows, zip_session

STATIC = Path(__file__).resolve().parent / "static"


def same_origin(origin: str | None, host: str, scheme="http") -> bool:
    if not origin:
        return False
    parsed = urlsplit(origin)
    return parsed.scheme == scheme and parsed.netloc.lower() == host.lower()


def make_app(engine: Engine):
    auth = Auth(engine.applied["auth"])
    feed = {"version": 0, "snapshot": None, "condition": None}

    async def tick():
        while True:
            try:
                state = await asyncio.to_thread(engine.snapshot)
                state["version"] = __version__
                async with feed["condition"]:
                    feed["snapshot"] = state
                    feed["version"] += 1
                    feed["condition"].notify_all()
            except Exception as exc:
                engine.message(f"Web snapshot failed: {exc}", "ERROR")
            await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan(app):
        feed["condition"] = asyncio.Condition()
        task = asyncio.create_task(tick())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Battery Cycler", version=__version__, docs_url=None,
                  redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.mount("/vendor", StaticFiles(directory=STATIC / "vendor"), name="vendor")

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self' ws:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.url.path.startswith("/api/") or request.url.path in ("/", "/login"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(CommandError)
    async def command_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ConfigError)
    async def config_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(OSError)
    async def os_error(request, exc):
        # Avoid leaking arbitrary local paths and credentials.
        return JSONResponse({"detail": "File or device operation failed; check application log."}, status_code=500)

    def account(request: Request, admin=False, write=False):
        login = auth.get(request.cookies.get(COOKIE))
        if not login:
            raise HTTPException(401, "Please sign in")
        if admin and login.role != "admin":
            raise HTTPException(403, "Administrator access required")
        if write:
            if not same_origin(request.headers.get("origin"), request.headers.get("host", "")):
                raise HTTPException(403, "Invalid request origin")
            csrf = request.headers.get("x-csrf-token", "")
            if not secrets.compare_digest(login.csrf.encode(), csrf.encode()):
                raise HTTPException(403, "Invalid request token")
        return login

    def find_session(sid):
        with engine.cv:
            s = engine.sessions.get(sid)
        if s is None:
            raise HTTPException(404, "Session not found in this application run")
        return s

    @app.get("/")
    def index(request: Request):
        if not auth.get(request.cookies.get(COOKIE)):
            return RedirectResponse("/login", status_code=303)
        return FileResponse(STATIC / "index.html")

    @app.get("/login")
    def login_page(request: Request):
        if auth.get(request.cookies.get(COOKIE)):
            return RedirectResponse("/", status_code=303)
        return FileResponse(STATIC / "login.html")

    @app.get("/assets/{name}")
    def assets(name: str):
        if name not in ("styles.css", "app.js", "login.js"):
            raise HTTPException(404)
        return FileResponse(STATIC / name)

    @app.post("/api/login")
    def login(request: Request, body: dict):
        if not same_origin(request.headers.get("origin"), request.headers.get("host", "")):
            raise HTTPException(403, "Invalid request origin")
        client = request.client.host if request.client else "unknown"
        token, error, code = auth.login(body.get("username"), body.get("password"), client)
        if not token:
            raise HTTPException(code, error)
        response = JSONResponse({"ok": True})
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                            max_age=int(auth.span), path="/", secure=False)
        return response

    @app.post("/api/logout")
    def logout(request: Request):
        account(request, write=True)
        auth.logout(request.cookies.get(COOKIE))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return response

    @app.get("/api/me")
    def me(request: Request):
        u = account(request)
        return {"username": u.username, "role": u.role, "csrf": u.csrf, "version": __version__}

    @app.get("/api/state")
    def state(request: Request):
        account(request)
        return {**engine.snapshot(), "version": __version__}

    @app.websocket("/ws")
    async def websocket(ws: WebSocket):
        token = ws.cookies.get(COOKIE)
        if not same_origin(ws.headers.get("origin"), ws.headers.get("host", "")) or not auth.get(token):
            await ws.close(code=1008)
            return
        await ws.accept()
        version = -1
        try:
            while auth.get(token):
                async with feed["condition"]:
                    try:
                        await asyncio.wait_for(feed["condition"].wait_for(lambda: feed["version"] != version), timeout=2)
                    except asyncio.TimeoutError:
                        continue
                    version = feed["version"]
                    data = feed["snapshot"]
                if data and auth.get(token):
                    await ws.send_json(data)
            await ws.close(code=1008)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass

    @app.post("/api/start/all")
    def start_all(request: Request):
        account(request, admin=True, write=True)
        return engine.start_all()

    @app.post("/api/start/{n}")
    def start(n: int, request: Request):
        account(request, admin=True, write=True)
        return engine.start(n)

    @app.post("/api/stop/all")
    def stop_all(request: Request):
        account(request, admin=True, write=True)
        return engine.stop_all()

    @app.post("/api/stop/{n}")
    def stop(n: int, request: Request):
        account(request, admin=True, write=True)
        return engine.stop(n)

    @app.post("/api/emergency")
    def emergency(request: Request):
        account(request, write=True)
        return engine.emergency()

    @app.post("/api/retry-stop/{n}")
    def retry(n: int, request: Request):
        account(request, admin=True, write=True)
        return engine.retry_stop(n)

    @app.post("/api/force-exit")
    def force_exit(request: Request, body: dict):
        account(request, admin=True, write=True)
        if body.get("confirm") != "FORCE EXIT":
            raise HTTPException(400, "Explicit FORCE EXIT confirmation required")
        return engine.force_exit()

    @app.get("/api/config")
    def config(request: Request):
        account(request, admin=True)
        return {"saved": engine.config.public(), "applied": {key: engine.applied[key] for key in GLOBAL_FIELDS}}

    @app.put("/api/config/global")
    def save_global(request: Request, body: dict):
        account(request, admin=True, write=True)
        return {"saved": engine.config.save_global(body), "message": "Settings saved; manual restart required"}

    @app.put("/api/config/battery/{n}")
    def save_battery(n: int, request: Request, body: dict):
        account(request, admin=True, write=True)
        return engine.update_battery(n, body)

    @app.get("/api/ports")
    def ports(request: Request):
        account(request, admin=True)
        return [{"device": p.device, "description": p.description} for p in list_ports.comports()]

    @app.post("/api/info/{n}")
    def info(n: int, request: Request):
        account(request, admin=True, write=True)
        return engine.diagnostic(n)

    @app.get("/api/sessions/{sid}/plot")
    def get_plot(sid: str, request: Request, start: float | None = None,
                 end: float | None = None, window: float | None = None):
        account(request)
        for value in (start, end, window):
            if value is not None and (not math.isfinite(value) or value < 0):
                raise HTTPException(400, "Invalid time range")
        s = find_session(sid)
        with engine.cv:
            dur = s.elapsed()
            hi = min(dur, end) if end is not None else dur
            lo = min(hi, start) if start is not None else max(0, hi-window) if window else 0
            # Use the bounded ring when it covers the requested range; disk
            # remains authoritative for all earlier/historical points.
            cached = list(s.points) if s.points and s.points[0]["elapsed_s"] <= lo and hi <= s.points[-1]["elapsed_s"] + 2 else None
        return plot(s, start, end, window, cached=cached)

    @app.get("/api/sessions/{sid}/cycles")
    def get_cycles(sid: str, request: Request, before: int | None = None):
        account(request)
        return cycle_rows(find_session(sid), before)

    def download(path: Path, name: str):
        if not path.is_file():
            raise HTTPException(404, "File not available")
        file = path.open("rb")
        size = path.stat().st_size

        def chunks():
            try:
                remaining = size
                while remaining > 0:
                    chunk = file.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk
            finally:
                file.close()
        return StreamingResponse(chunks(), media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/log/serial.csv")
    def common_log(request: Request):
        account(request)
        return download(engine.logs.path / "serial.csv", "serial.csv")

    @app.get("/api/sessions/{sid}/download/{name}")
    def session_download(sid: str, name: str, request: Request):
        account(request)
        s = find_session(sid)
        if name not in ("serial.csv", "capacity.csv", "measurements.csv", "events.csv"):
            raise HTTPException(404)
        return download(s.logs.path / name, name)

    @app.get("/api/sessions/{sid}/zip")
    def session_zip(sid: str, request: Request):
        account(request)
        s = find_session(sid)
        f = zip_session(s)

        def chunks():
            try:
                while data := f.read(65536):
                    yield data
            finally:
                f.close()
        return StreamingResponse(chunks(), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="{s.id}.zip"'})

    return app
