from __future__ import annotations
from .session_manager import SessionManager

HELP = """Commands:
  start <batnum>    start a cycling session (0, 1, 2)
  stop <batnum>     stop session for battery N
  stop all          stop all active sessions
  status            show sessions and controller state
  help              show this help
  quit              exit
"""


def run_cli(mgr: SessionManager) -> None:
    print(HELP, end="")
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        cmd = parts[0].lower()
        if cmd == "help":
            print(HELP, end="")
        elif cmd == "start":
            if len(parts) != 2 or not parts[1].isdigit():
                print("usage: start <batnum>")
                continue
            print(mgr.start(int(parts[1])))
        elif cmd == "stop":
            if len(parts) == 2 and parts[1].lower() == "all":
                print(mgr.stop_all())
            elif len(parts) == 2 and parts[1].isdigit():
                print(mgr.stop(int(parts[1])))
            else:
                print("usage: stop <batnum> | stop all")
        elif cmd == "status":
            for row in mgr.status_snapshot():
                print(
                    f"bat {row['batnum']}: status={row['session_status']} "
                    f"phase={row['phase']} cycle={row['cycle']}/{row['num_cycles']} "
                    f"V={row['voltage']} I={row['current']} state={row['state']}"
                )
        elif cmd in ("quit", "exit"):
            return
        else:
            print(f"unknown command: {cmd}. Type 'help'.")