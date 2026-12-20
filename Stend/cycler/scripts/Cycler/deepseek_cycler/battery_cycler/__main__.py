from __future__ import annotations
import argparse
import threading
import time

from .cli import run_cli
from .config import Config
from .controller import Controller
from .dispatcher import Dispatcher
from .session_manager import SessionManager
from .transport import SerialTransport
from .web import run_web


def main() -> None:
    ap = argparse.ArgumentParser(prog="battery_cycler")
    ap.add_argument("--config", required=True, help="Path to JSON config")
    args = ap.parse_args()

    config = Config.load(args.config)

    print(f"[init] opening {config.port} @ {config.baudrate}")
    transport = SerialTransport(config.port, config.baudrate)
    controller = Controller(transport)
    mgr = SessionManager(config, controller)
    dispatcher = Dispatcher(transport, mgr)

    # Wait for controller readiness (simple delay; MCU prints "MCU CLI Ready")
    print("[init] waiting for controller...")
    time.sleep(3.0)

    # logon 1 ONCE; logon 0 is never sent (per design)
    print("[init] logon 1")
    controller.logon(1)
    time.sleep(0.5)

    dispatcher.start()
    print("[init] dispatcher started")

    # Web in background
    web_thread = threading.Thread(
        target=run_web, args=(config, mgr), name="web", daemon=True,
    )
    web_thread.start()
    print(f"[init] web: http://{config.web_host}:{config.web_port}/")

    try:
        run_cli(mgr)
    finally:
        print("[shutdown] stopping sessions")
        mgr.shutdown()
        dispatcher.stop()
        transport.close()
        print("[shutdown] done")


if __name__ == "__main__":
    main()