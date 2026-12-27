from __future__ import annotations

import json
import shlex
import threading

from .controller import CommandError

HELP = """Commands:
  help                 Show this list
  start <0|1|2|all>    Start measurement session(s)
  stop <0|1|2|all>     Stop active session(s)
  estop                Emergency Stop all hardware channels
  retry stop <0|1|2>   Retry unconfirmed stop
  status               Show connection and channel state
  quit                 Attempt confirmed shutdown
  force exit           Explicitly exit if shutdown stops remain unconfirmed
"""


def cli(engine):
    print(HELP, flush=True)
    while not engine.exit_event.is_set():
        try:
            words = shlex.split(input("cycler> ").strip())
        except EOFError:
            return
        except (ValueError, OSError) as exc:
            print(exc, flush=True)
            continue
        if not words:
            continue
        cmd, rest = words[0].lower(), words[1:]
        try:
            if cmd == "help" and not rest:
                print(HELP)
                continue
            if cmd in ("start", "stop") and len(rest) == 1:
                target = rest[0].lower()
                fn = getattr(engine, cmd+"_all") if target == "all" else getattr(engine, cmd)
                result = fn() if target == "all" else fn(int(target))
            elif cmd == "retry" and len(rest) == 2 and rest[0].lower() == "stop":
                result = engine.retry_stop(int(rest[1]))
            elif cmd == "estop" and not rest:
                result = engine.emergency()
            elif cmd == "status" and not rest:
                snap = engine.snapshot()
                print(f"{snap['status']} | {snap['port']} @ {snap['baudrate']}")
                for c in snap["channels"]:
                    s = c["session"]
                    print(f"Battery {c['batnum']}: {c['state']} | {s['status'] if s else 'idle'}"
                          f" | {s['phase'] if s else '-'} | {c['voltage']} V, {c['current']} A"
                          f" | {'STOP_UNCONFIRMED' if c['unconfirmed'] else 'stop confirmed/active'}")
                continue
            elif cmd == "quit" and not rest:
                result = engine.request_shutdown()
            elif cmd == "force" and rest == ["exit"]:
                print("WARNING: Arduino may continue to charge or discharge. Type FORCE EXIT to confirm:")
                if input().strip() != "FORCE EXIT":
                    print("Cancelled")
                    continue
                result = engine.force_exit()
            else:
                print("Unknown command or arguments. Type help.")
                continue
            print(json.dumps(result, ensure_ascii=False), flush=True)
        except (CommandError, ValueError, OSError) as exc:
            print(f"Error: {exc}", flush=True)


def start_cli(engine):
    threading.Thread(target=cli, args=(engine,), name="interactive-cli", daemon=True).start()
