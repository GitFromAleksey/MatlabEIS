import time


class Controller:
    def __init__(self, transport, wait_after=0.015):
        self.transport = transport
        self.wait_after = wait_after

    def send_command(self, line: str):
        self.transport.write_line(line)
        time.sleep(self.wait_after)

    def setmode(self, batnum: int, mode: int):
        self.send_command(f"setmode {batnum} {mode}")

    def setcur(self, batnum: int, mA: float):
        mA = int(round(mA))
        self.send_command(f"setcur {batnum} {mA}")

    def logon(self, on: bool):
        self.send_command(f"logon {1 if on else 0}")

    def info(self, batnum: int):
        self.send_command(f"info {batnum}")

    def status(self):
        self.send_command("status")