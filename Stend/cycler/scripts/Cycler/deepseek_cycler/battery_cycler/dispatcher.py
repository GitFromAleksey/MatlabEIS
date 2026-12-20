from __future__ import annotations
import threading
from .protocol import (
    parse_setcur_reply, parse_state_change, parse_stream_line, strip_prompt,
)
from .session_manager import SessionManager
from .transport import SerialTransport


class Dispatcher:
    def __init__(self, transport: SerialTransport, mgr: SessionManager):
        self._t = transport
        self._mgr = mgr
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="dispatcher", daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            line = self._t.readline()
            if not line:
                continue
            stripped = strip_prompt(line)
            if not stripped:
                continue

            # setcur reply
            bn = parse_setcur_reply(stripped)
            if bn is not None:
                self._mgr.log_rx(None if bn == -1 else bn, line)
                continue

            # state change
            chg = parse_state_change(stripped)
            if chg:
                self._mgr.log_rx(chg.batnum, line)
                self._mgr.on_state_change(chg)
                continue

            # stream record
            rec = parse_stream_line(stripped)
            if rec:
                self._mgr.log_rx(rec.batnum, line)
                self._mgr.on_stream_record(rec)
                continue

            # unknown line
            self._mgr.log_rx(None, line)