from __future__ import annotations
import threading
import serial


class SerialTransport:
    """Serial port wrapper. Writes are serialized with a lock."""

    def __init__(self, port: str, baudrate: int, read_timeout: float = 0.1):
        self._ser = serial.Serial(port, baudrate, timeout=read_timeout)
        self._write_lock = threading.Lock()

    def write(self, line: str) -> None:
        with self._write_lock:
            try:
                self._ser.write((line + "\n").encode("ascii", errors="replace"))
                self._ser.flush()
            except Exception:
                pass

    def readline(self) -> str:
        """Return raw line (no CR/LF) or '' on timeout/EOF."""
        try:
            raw = self._ser.readline()
        except Exception:
            return ""
        if not raw:
            return ""
        return raw.decode("ascii", errors="replace").rstrip("\r\n")

    def close(self) -> None:
        try:
            self._ser.close()
        except Exception:
            pass