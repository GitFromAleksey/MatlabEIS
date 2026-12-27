from __future__ import annotations

from collections import deque
import csv
from datetime import datetime
import json
from pathlib import Path
import threading
from typing import Any

SERIAL_HEADER = "timestamp;direction;batnum;raw".split(";")
CAPACITY_HEADER = ("timestamp;batnum;cycle;kind;charge_current_mA;discharge_current_mA;"
                   "capacity_charge_mAh;capacity_discharge_mAh;efficiency_pct;energy_charge_Wh;"
                   "energy_discharge_Wh;energy_efficiency_pct;duration_s;note").split(";")
POINT_HEADER = ("timestamp;elapsed_s;batnum;cycle;phase;batt_state;voltage_V;current_A;"
                "pwm;net_capacity_mAh;net_energy_Wh").split(";")
EVENT_HEADER = "timestamp;elapsed_s;batnum;cycle;phase;event;detail".split(";")


def timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def unique_dir(root: Path, base: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    index = 0
    while True:
        out = root / (base if not index else f"{base}_{index}")
        try:
            out.mkdir()
            return out
        except FileExistsError:
            index += 1


def write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
        f.flush()


class CSVLog:
    def __init__(self, path: Path, fields: list[str]):
        self.path, self.fields = path, fields
        self.lock = threading.RLock()
        self.closed = False
        self.f = path.open("a", encoding="utf-8", newline="")
        self.writer = csv.DictWriter(self.f, fieldnames=fields, delimiter=";", extrasaction="ignore")
        if path.stat().st_size == 0:
            self.writer.writeheader()
            self.f.flush()

    def write(self, row: dict) -> None:
        with self.lock:
            if self.closed:
                raise OSError(f"Log closed: {self.path.name}")
            self.writer.writerow({key: "" if value is None else value for key, value in row.items()})
            self.f.flush()

    def close(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                self.f.close()


def format_capacity(row: dict) -> dict:
    out = row.copy()
    for k, v in row.items():
        if v is None:
            out[k] = ""
        elif k.endswith("_mAh") or k.endswith("_mA") or k.endswith("_pct") or k == "duration_s":
            out[k] = f"{v:.3f}"
        elif k.endswith("_Wh"):
            out[k] = f"{v:.6f}"
    return out


class SessionLogs:
    def __init__(self, root: Path, n: int, config: dict, started: str):
        self.path = unique_dir(root, f"bat_{n}_run_{datetime.now():%H-%M-%S}")
        self.id = self.path.name
        write_json(self.path / "session_config.json",
                   {"session_id": self.id, "started": started, **config})
        self.serial = CSVLog(self.path / "serial.csv", SERIAL_HEADER)
        self.capacity = CSVLog(self.path / "capacity.csv", CAPACITY_HEADER)
        self.points = CSVLog(self.path / "measurements.csv", POINT_HEADER)
        self.events = CSVLog(self.path / "events.csv", EVENT_HEADER)

    def close(self):
        for log in (self.serial, self.capacity, self.points, self.events):
            try:
                log.close()
            except OSError:
                pass


class RunLogs:
    def __init__(self, root: Path, sanitized: dict):
        self.path = unique_dir(root, f"app_{datetime.now():%Y-%m-%d_%H-%M-%S}")
        self.serial = CSVLog(self.path / "serial.csv", SERIAL_HEADER)
        self.app = (self.path / "app.log").open("a", encoding="utf-8")
        write_json(self.path / "config_snapshot.json", sanitized)
        self.lock = threading.RLock()
        self.raw_ring = deque(maxlen=2000)
        self.serial_filtered = {n: deque(maxlen=200) for n in range(3)}
        self.history = deque(maxlen=200)
        self.seq = 0

    def message(self, level: str, message: str):
        line = f"{timestamp()} [{level}] {message}"
        with self.lock:
            try:
                self.app.write(line + "\n")
                self.app.flush()
            except OSError:
                pass
        print(line, flush=True)

    def raw(self, direction: str, raw: str, n: int | None, ts: str) -> dict:
        with self.lock:
            self.seq += 1
            row = dict(timestamp=ts, direction=direction, batnum=n, raw=raw.rstrip("\r\n"), seq=self.seq)
            self.raw_ring.append(row)
            if n is not None:
                self.serial_filtered[n].append(row)
            self.serial.write(row)
            return row

    def tag(self, row: dict, n: int):
        with self.lock:
            if row["batnum"] is None:
                row["batnum"] = n  # UI metadata only; raw common CSV already written.
                self.serial_filtered[n].append(row)

    def recent_raw(self) -> dict:
        with self.lock:
            return {"all": [dict(x) for x in list(self.raw_ring)[-200:]],
                    **{str(n): [dict(x) for x in sorted(v, key=lambda r: r["seq"])[-200:]]
                       for n, v in self.serial_filtered.items()}}

    def result(self, logs: SessionLogs, row: dict):
        logs.capacity.write(format_capacity(row))
        with self.lock:
            self.history.appendleft({**row, "session_id": logs.id})

    def recent_history(self):
        with self.lock:
            return list(sorted(self.history, key=lambda r: r["timestamp"], reverse=True))

    def close(self):
        self.serial.close()
        with self.lock:
            self.app.close()
