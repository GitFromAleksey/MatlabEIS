from __future__ import annotations
import time
from .transport import SerialTransport


class Controller:
    """High-level command wrapper. Does not log — sessions log their own TX."""

    def __init__(self, transport: SerialTransport):
        self._t = transport

    def send(self, line: str) -> None:
        self._t.write(line)
        time.sleep(0.01)

    def setcur(self, batnum: int, mA: int) -> None:
        self.send(f"setcur {batnum} {int(mA)}")

    def setmode(self, batnum: int, mode: int) -> None:
        self.send(f"setmode {batnum} {int(mode)}")

    def logon(self, flag: int) -> None:
        self.send(f"logon {int(flag)}")

    def info(self, batnum: int) -> None:
        self.send(f"info {batnum}")

    def status(self) -> None:
        self.send("status")