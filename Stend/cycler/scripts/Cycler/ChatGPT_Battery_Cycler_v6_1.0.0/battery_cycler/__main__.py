from __future__ import annotations

import argparse
from pathlib import Path
import signal
import socket
import sys
import threading
import time

import uvicorn

from . import __version__
from .cli import start_cli
from .config import ConfigStore, ConfigError
from .controller import Engine
from .web import make_app


def bind_socket(host, port):
    errors = []
    for family, socktype, proto, _, addr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE):
        sock = socket.socket(family, socktype, proto)
        try:
            if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(addr)
            sock.listen(128)
            sock.setblocking(False)
            return sock
        except OSError as exc:
            errors.append(str(exc))
            sock.close()
    raise OSError("; ".join(errors) or "Unable to bind Web server")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Three-channel Battery Cycler")
    parser.add_argument("--config", type=Path, default=Path("config.json"))
    parser.add_argument("--no-cli", action="store_true", help="Disable interactive stdin CLI")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    try:
        store = ConfigStore(args.config)
        engine = Engine(store)
    except (ConfigError, OSError, ValueError) as exc:
        print(f"Startup error: {exc}", file=sys.stderr)
        return 1
    host, port = store.applied["web_host"], store.applied["web_port"]
    try:
        sock = bind_socket(host, port)
    except OSError as exc:
        print(f"Web bind failed ({host}:{port}): {exc}; no device command was sent", file=sys.stderr)
        engine.close()
        return 1
    app = make_app(engine)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, workers=1, access_log=False,
                                           log_level="warning", timeout_graceful_shutdown=2))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, name="web-server", daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.05)
    if not server.started:
        print("Web startup failed; no Arduino command sent.", file=sys.stderr)
        sock.close()
        engine.close()
        return 1
    print(f"Battery Cycler {__version__} | Web: http://{host}:{port} | logs: {engine.logs.path}", flush=True)
    if host in ("127.0.0.1", "::1", "localhost") and any(u["password"].startswith("CHANGE_ME_") for u in store.applied["auth"]["users"]):
        print("WARNING: example passwords accepted for loopback setup only.", flush=True)
    def on_signal(signum, _):
        # Avoid running a serial transaction or locking from a signal handler.
        shutdown_signal.set()
    shutdown_signal = threading.Event()
    signal.signal(signal.SIGINT, on_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, on_signal)
    engine.start_background()
    if not args.no_cli:
        start_cli(engine)
    try:
        while not engine.exit_event.wait(0.2):
            if shutdown_signal.is_set():
                shutdown_signal.clear()
                engine.request_shutdown()
            if not thread.is_alive():
                engine.message("Web service unexpectedly failed; requesting confirmed shutdown", "ERROR")
                engine.request_shutdown()
                # No Web fallback: stdin (if enabled) or hardware operator
                # must confirm the situation. Never pretend to have stopped.
                time.sleep(0.5)
    finally:
        engine.close()
        server.should_exit = True
        thread.join(timeout=4)
        sock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
