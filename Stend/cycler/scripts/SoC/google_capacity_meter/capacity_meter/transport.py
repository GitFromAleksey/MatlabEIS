import queue
import threading
import time
from typing import Callable, Dict, List, Optional

import serial

from .config import COMMAND_DELAY_S, SERIAL_READ_TIMEOUT
from .logger import CsvLogger
from .protocol import (
    InfoLine,
    ParsedPacket,
    SetCurAck,
    StateChangeEvent,
    StreamSample,
    extract_batnum_hint,
    parse_line,
    strip_prompt,
)

PacketCallback = Callable[[ParsedPacket], None]


class SerialTransport:
    """Потокобезопасный транспорт поверх pyserial с фоновым чтением и разбором."""

    def __init__(self, port: str, baudrate: int, logger: CsvLogger) -> None:
        self._port = port
        self._baudrate = baudrate
        self._logger = logger

        self._ser: Optional[serial.Serial] = None
        self._write_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None

        self._subscribers: List[PacketCallback] = []
        self._sub_lock = threading.Lock()

        # Буфер сбора многострочного ответа на команду info
        self._info_lock = threading.Lock()
        self._collecting_info = False
        self._info_lines: Dict[str, str] = {}
        self._info_done_queue: "queue.Queue[Dict[str, str]]" = queue.Queue()

    def open(self) -> None:
        self._ser = serial.Serial(
            port=self._port,
            baudrate=self._baudrate,
            timeout=SERIAL_READ_TIMEOUT,
        )
        self._stop_event.clear()
        self._reader_thread = threading.Thread(
            target=self._read_loop, name="SerialReader", daemon=True
        )
        self._reader_thread.start()

    def close(self) -> None:
        self._stop_event.set()
        if self._reader_thread and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=1.0)
        with self._write_lock:
            if self._ser and self._ser.is_open:
                try:
                    self._ser.close()
                except Exception:
                    pass

    def subscribe(self, callback: PacketCallback) -> None:
        with self._sub_lock:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: PacketCallback) -> None:
        with self._sub_lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def send_command(self, cmd: str, batnum: Optional[int] = None) -> None:
        with self._write_lock:
            if not self._ser or not self._ser.is_open:
                raise RuntimeError("Последовательный порт не открыт")
            payload = (cmd.strip() + "\n").encode("utf-8")
            self._ser.write(payload)
            self._ser.flush()
            self._logger.log_serial("TX", cmd.strip(), batnum=batnum)
            time.sleep(COMMAND_DELAY_S)

    def request_info(self, batnum: int, timeout: float = 2.0) -> Dict[str, str]:
        """Отправляет info <batnum> и собирает многострочный ответ до приглашения '>'."""
        with self._info_lock:
            while not self._info_done_queue.empty():
                try:
                    self._info_done_queue.get_nowait()
                except queue.Empty:
                    break
            self._info_lines = {}
            self._collecting_info = True

        try:
            self.send_command(f"info {batnum}", batnum=batnum)
            return self._info_done_queue.get(timeout=timeout)
        except queue.Empty:
            with self._info_lock:
                return dict(self._info_lines)
        finally:
            with self._info_lock:
                self._collecting_info = False

    def _read_loop(self) -> None:
        assert self._ser is not None
        while not self._stop_event.is_set():
            try:
                raw_bytes = self._ser.readline()
            except Exception:
                if self._stop_event.is_set():
                    break
                time.sleep(0.05)
                continue

            if not raw_bytes:
                continue

            now = time.monotonic()
            raw_str = raw_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
            if not raw_str:
                continue

            bat_hint = extract_batnum_hint(raw_str)
            self._logger.log_serial("RX", raw_str, batnum=bat_hint)

            # Проверка завершения многострочного ответа info по приглашению ">"
            stripped = raw_str.strip()
            with self._info_lock:
                if self._collecting_info and stripped == ">":
                    if self._info_lines:
                        self._info_done_queue.put(dict(self._info_lines))
                        self._info_lines = {}
                        self._collecting_info = False
                    continue

            packet = parse_line(raw_str, timestamp=now)
            if packet is None:
                continue

            if isinstance(packet, InfoLine):
                with self._info_lock:
                    if self._collecting_info:
                        self._info_lines[packet.key] = packet.value
                continue

            if isinstance(packet, (StreamSample, StateChangeEvent, SetCurAck)):
                with self._sub_lock:
                    subs = list(self._subscribers)
                for cb in subs:
                    try:
                        cb(packet)
                    except Exception:
                        pass
