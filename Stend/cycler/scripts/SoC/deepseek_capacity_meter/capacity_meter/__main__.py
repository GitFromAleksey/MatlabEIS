import argparse
import sys
import threading
import time

import uvicorn

from capacity_meter.config import load_config
from capacity_meter.transport import SerialTransport
from capacity_meter.controller import Controller
from capacity_meter.state import SharedState
from capacity_meter.dispatcher import Dispatcher
from capacity_meter.web import create_app
from capacity_meter.cli import CLI


def wait_for_ready(transport, timeout=10.0):
    """Wait for 'MCU CLI Ready' or '>' prompt; consume startup dump."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            line = transport.readline()
        except IOError:
            return False
        if line is None:
            continue
        print(f"startup: {line}", flush=True)
        if "MCU CLI Ready" in line:
            return True
        if line.strip().startswith(">"):
            return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    config = load_config(args.config)

    transport = SerialTransport(config.port, config.baudrate)
    try:
        transport.open()
    except Exception as e:
        print(f"Failed to open port {config.port}: {e}", flush=True)
        return 1
    print(f"Opened {config.port} @ {config.baudrate}", flush=True)

    controller = Controller(transport)
    shared = SharedState(config, controller, transport)
    dispatcher = Dispatcher(transport, controller, shared)

    ready = wait_for_ready(transport, timeout=10.0)
    if not ready:
        print("Warning: controller ready signal not seen, proceeding anyway",
              flush=True)

    dispatcher.start()

    try:
        controller.logon(1)
        print("logon 1 sent", flush=True)
    except Exception as e:
        print(f"Failed to send logon 1: {e}", flush=True)
        dispatcher.stop()
        transport.close()
        return 1

    # Web server in background thread
    app = create_app(shared)
    uvicorn_config = uvicorn.Config(
        app,
        host=config.web_host,
        port=config.web_port,
        log_level="warning",
    )
    server = uvicorn.Server(uvicorn_config)
    web_thread = threading.Thread(target=server.run, daemon=True)
    web_thread.start()
    time.sleep(0.5)
    print(f"Web UI: http://{config.web_host}:{config.web_port}", flush=True)

    # CLI
    cli = CLI(shared)
    cli.start()

    # Wait for quit / Ctrl+C
    try:
        while cli.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nCtrl+C received, shutting down...", flush=True)

    # Graceful shutdown
    shared.stop_all()
    time.sleep(1.5)  # let sessions send setmode -1

    with shared.lock:
        sessions = list(shared.sessions.values())
    for s in sessions:
        s.join(timeout=3.0)

    dispatcher.stop()
    server.should_exit = True
    time.sleep(0.3)
    transport.close()
    print("Done.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())