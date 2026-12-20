import sys
import threading


class CLI:
    def __init__(self, shared):
        self.shared = shared
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def is_alive(self):
        return self._thread is not None and self._thread.is_alive()

    def _run(self):
        print("capacity_meter CLI. Type 'help' for commands.", flush=True)
        while not self._stop.is_set():
            try:
                line = sys.stdin.readline()
            except Exception:
                break
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            self._handle(line)

    def _handle(self, line):
        parts = line.split()
        cmd = parts[0].lower()
        if cmd == "help":
            self._help()
        elif cmd == "start":
            if len(parts) != 2:
                print("usage: start <batnum>", flush=True)
                return
            try:
                batnum = int(parts[1])
            except ValueError:
                print("batnum must be 0, 1 or 2", flush=True)
                return
            session, err = self.shared.start_session(batnum)
            if err:
                print(err, flush=True)
            else:
                print(f"bat {batnum} started", flush=True)
        elif cmd == "stop":
            if len(parts) == 2 and parts[1].lower() == "all":
                self.shared.stop_all()
                print("stop all requested", flush=True)
            elif len(parts) == 2:
                try:
                    batnum = int(parts[1])
                except ValueError:
                    print("batnum must be 0, 1 or 2", flush=True)
                    return
                err = self.shared.stop_session(batnum)
                if err:
                    print(err, flush=True)
                else:
                    print(f"bat {batnum} stop requested", flush=True)
            else:
                print("usage: stop <batnum|all>", flush=True)
        elif cmd == "status":
            self._status()
        elif cmd == "quit":
            print("bye", flush=True)
            self._stop.set()
        else:
            print(f"unknown command: {cmd}. Type 'help'.", flush=True)

    def _status(self):
        snap = self.shared.get_snapshot()
        for bn in (0, 1, 2):
            b = snap["batteries"][bn]
            if b["active"]:
                print(
                    f"bat {bn}: ACTIVE phase={b['phase']} state={b['state']} "
                    f"V={b['voltage']} I={b['current']} pwm={b['pwm']} "
                    f"cap={b['integrated_mAh']:.3f}mAh "
                    f"dur={b['duration_s']:.1f}s",
                    flush=True,
                )
            else:
                print(
                    f"bat {bn}: idle state={b['state']} "
                    f"V={b['voltage']} I={b['current']}",
                    flush=True,
                )

    def _help(self):
        print("Commands:", flush=True)
        print("  help            - show this help", flush=True)
        print("  start <batnum>  - start session for battery (0, 1, 2)", flush=True)
        print("  stop <batnum>   - stop session for battery", flush=True)
        print("  stop all        - stop all active sessions", flush=True)
        print("  status          - show sessions and controller state", flush=True)
        print("  quit            - exit", flush=True)