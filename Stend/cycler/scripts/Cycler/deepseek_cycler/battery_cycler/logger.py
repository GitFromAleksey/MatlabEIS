from __future__ import annotations
import csv
import os
import threading
from datetime import datetime, timezone
from typing import Optional


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


class SessionLogger:
    def __init__(self, logs_dir: str, run_name: str):
        self.run_dir = os.path.join(logs_dir, run_name)
        os.makedirs(self.run_dir, exist_ok=True)
        self.serial_path = os.path.join(self.run_dir, "serial.csv")
        self.capacity_path = os.path.join(self.run_dir, "capacity.csv")
        self._lock = threading.Lock()
        self._sf = open(self.serial_path, "w", newline="", encoding="utf-8")
        self._cf = open(self.capacity_path, "w", newline="", encoding="utf-8")
        self._sw = csv.writer(self._sf, delimiter=";")
        self._cw = csv.writer(self._cf, delimiter=";")
        self._sw.writerow(["timestamp", "direction", "batnum", "raw"])
        self._cw.writerow([
            "timestamp", "batnum", "cycle", "kind",
            "charge_current_mA", "discharge_current_mA", "control_current_mA",
            "capacity_mAh", "duration_s", "note",
        ])
        self._sf.flush()
        self._cf.flush()

    def log_serial(self, direction: str, batnum: Optional[int], raw: str) -> None:
        with self._lock:
            self._sw.writerow([
                _now(), direction,
                "" if batnum is None else batnum,
                raw,
            ])
            self._sf.flush()

    def log_capacity(
        self, batnum: int, cycle: int, kind: str,
        charge_mA: Optional[int], discharge_mA: Optional[int],
        control_mA: Optional[int], capacity_mAh: Optional[float],
        duration_s: float, note: str = "",
    ) -> None:
        with self._lock:
            self._cw.writerow([
                _now(), batnum, cycle, kind,
                "" if charge_mA is None else charge_mA,
                "" if discharge_mA is None else discharge_mA,
                "" if control_mA is None else control_mA,
                "" if capacity_mAh is None else f"{capacity_mAh:.3f}",
                f"{duration_s:.1f}",
                note,
            ])
            self._cf.flush()

    def close(self) -> None:
        with self._lock:
            try:
                self._sf.close()
                self._cf.close()
            except Exception:
                pass