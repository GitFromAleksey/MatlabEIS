from typing import Dict

from .transport import SerialTransport


class BatteryController:
    """Высокоуровневые команды управления Arduino-контроллером."""

    MODE_NONE = -1
    MODE_CHARGE = 1
    MODE_DISCHARGE = 11

    def __init__(self, transport: SerialTransport) -> None:
        self._transport = transport

    def status(self) -> None:
        self._transport.send_command("status")

    def logon(self, enable: bool) -> None:
        val = 1 if enable else 0
        self._transport.send_command(f"logon {val}")

    def conn(self, batnum: int, connect: bool) -> None:
        val = 1 if connect else 0
        self._transport.send_command(f"conn {batnum} {val}", batnum=batnum)

    def setcur(self, batnum: int, current_mA: int) -> None:
        clamped = max(0, min(3000, int(current_mA)))
        self._transport.send_command(f"setcur {batnum} {clamped}", batnum=batnum)

    def setmode(self, batnum: int, mode: int) -> None:
        if mode not in (self.MODE_NONE, self.MODE_CHARGE, self.MODE_DISCHARGE):
            raise ValueError(f"Недопустимый режим: {mode}")
        self._transport.send_command(f"setmode {batnum} {mode}", batnum=batnum)

    def info(self, batnum: int) -> Dict[str, str]:
        return self._transport.request_info(batnum)
