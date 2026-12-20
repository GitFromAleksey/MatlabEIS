import csv
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat()


class CsvLogger:
    def __init__(self, tx_rx_path: Path, capacity_path: Path) -> None:
        self._tx_rx_path = tx_rx_path
        self._capacity_path = capacity_path
        self._lock = threading.Lock()

        self._tx_rx_path.parent.mkdir(parents=True, exist_ok=True)
        self._capacity_path.parent.mkdir(parents=True, exist_ok=True)

        tx_rx_exists = self._tx_rx_path.exists() and self._tx_rx_path.stat().st_size > 0
        cap_exists = self._capacity_path.exists() and self._capacity_path.stat().st_size > 0

        self._tx_rx_file = self._tx_rx_path.open("a", newline="", encoding="utf-8")
        self._cap_file = self._capacity_path.open("a", newline="", encoding="utf-8")

        self._tx_rx_writer = csv.writer(self._tx_rx_file, delimiter=";")
        self._cap_writer = csv.writer(self._cap_file, delimiter=";")

        if not tx_rx_exists:
            self._tx_rx_writer.writerow(["timestamp", "direction", "batnum", "raw"])
            self._tx_rx_file.flush()

        if not cap_exists:
            self._cap_writer.writerow(
                [
                    "timestamp",
                    "batnum",
                    "charge_current_mA",
                    "discharge_current_mA",
                    "capacity_mAh",
                ]
            )
            self._cap_file.flush()

    def log_serial(self, direction: str, raw: str, batnum: Optional[int] = None) -> None:
        bat_str = "" if batnum is None else str(batnum)
        with self._lock:
            self._tx_rx_writer.writerow([_now_iso(), direction, bat_str, raw])
            self._tx_rx_file.flush()

    def log_capacity(
        self,
        batnum: int,
        charge_current_mA: int,
        discharge_current_mA: int,
        capacity_mAh: float,
    ) -> None:
        with self._lock:
            self._cap_writer.writerow(
                [
                    _now_iso(),
                    batnum,
                    charge_current_mA,
                    discharge_current_mA,
                    f"{capacity_mAh:.3f}",
                ]
            )
            self._cap_file.flush()

    def info(self, message: str) -> None:
        print(f"[{_now_iso()}] {message}", flush=True)

    def close(self) -> None:
        with self._lock:
            try:
                self._tx_rx_file.flush()
                self._tx_rx_file.close()
            except Exception:
                pass
            try:
                self._cap_file.flush()
                self._cap_file.close()
            except Exception:
                pass
