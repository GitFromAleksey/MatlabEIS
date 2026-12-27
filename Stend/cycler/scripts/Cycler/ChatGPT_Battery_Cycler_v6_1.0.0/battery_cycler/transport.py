from __future__ import annotations

import os
import threading
import time

import serial

from .protocol import Framer


class SerialConnection:
    """Owns one physical port, one reader and a bounded, serialized writer."""
    def __init__(self, port: str, baudrate: int, on_read, on_failure):
        kwargs = {"exclusive": True} if os.name == "posix" else {}
        self.port = serial.Serial(port=port, baudrate=baudrate, timeout=0.1, write_timeout=0.5, **kwargs)
        self.on_read, self.on_failure = on_read, on_failure
        self.ready = threading.Event()
        self.closed = threading.Event()
        self.failed = threading.Event()
        self.write_lock = threading.Lock()
        self.close_lock = threading.Lock()
        self.last_write = -float("inf")
        self.framer = Framer()
        self.thread = threading.Thread(target=self._read, name="serial-reader", daemon=True)

    def start(self):
        self.thread.start()

    def _read(self):
        try:
            while not self.closed.is_set():
                data = self.port.read(max(1, min(self.port.in_waiting, 8192)))
                if not data:
                    continue
                for raw in self.framer.feed(data):
                    if raw.strip().startswith(">") or "MCU CLI Ready" in raw:
                        self.ready.set()
                    self.on_read(self, raw, time.monotonic())
                if self.framer.ready():
                    self.ready.set()
        except Exception as exc:
            # Parser/callback failures must not silently kill the sole reader.
            if not self.closed.is_set():
                self.failed.set()
                self.on_failure(self, str(exc))
        finally:
            raw = self.framer.drain()
            if raw is not None:
                self.on_read(self, raw, time.monotonic())

    def write(self, command: str):
        # Caller owns write_lock and has checked command generation under Engine.cv.
        self.last_write = time.monotonic()
        payload = (command + "\n").encode("ascii")
        try:
            count = self.port.write(payload)
        finally:
            self.last_write = time.monotonic()
        if count != len(payload):
            raise serial.SerialTimeoutException("Incomplete serial write")

    def close(self):
        with self.close_lock:
            if self.closed.is_set():
                return
            self.closed.set()
            try:
                self.port.close()
            except OSError:
                pass
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(timeout=1.5)
