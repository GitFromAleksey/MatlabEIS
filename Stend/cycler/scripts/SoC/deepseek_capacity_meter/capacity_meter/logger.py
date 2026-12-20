import os
import csv
import datetime
import threading


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(
        timespec="milliseconds"
    )


def make_run_dir(logs_dir):
    os.makedirs(logs_dir, exist_ok=True)
    base = "run_" + datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    for i in range(1000):
        d = os.path.join(logs_dir, base if i == 0 else f"{base}_{i}")
        try:
            os.makedirs(d, exist_ok=False)
            return d
        except FileExistsError:
            continue
    raise RuntimeError("cannot create unique run dir")


class SessionLogger:
    def __init__(self, logs_dir):
        self.dir = make_run_dir(logs_dir)
        self.serial_path = os.path.join(self.dir, "serial.csv")
        self.capacity_path = os.path.join(self.dir, "capacity.csv")
        self._lock = threading.Lock()

        self._serial_file = open(self.serial_path, "w", newline="", encoding="utf-8")
        self._serial_writer = csv.writer(self._serial_file, delimiter=";")
        self._serial_writer.writerow(["timestamp", "direction", "batnum", "raw"])
        self._serial_file.flush()

        self._cap_file = open(self.capacity_path, "w", newline="", encoding="utf-8")
        self._cap_writer = csv.writer(self._cap_file, delimiter=";")
        self._cap_writer.writerow([
            "timestamp", "batnum", "kind", "charge_current_mA",
            "discharge_current_mA", "soc50_charge_current_mA",
            "capacity_mAh", "duration_s", "note",
        ])
        self._cap_file.flush()
        self._closed = False

    def log_serial(self, direction, batnum, raw):
        with self._lock:
            if self._closed:
                return
            try:
                self._serial_writer.writerow([
                    now_iso(), direction, "" if batnum is None else batnum, raw
                ])
                self._serial_file.flush()
            except Exception:
                pass

    def log_capacity(self, batnum, kind, charge_mA, discharge_mA, soc50_mA,
                     capacity_mAh, duration_s, note=""):
        with self._lock:
            if self._closed:
                return None
            ts = now_iso()
            try:
                self._cap_writer.writerow([
                    ts, batnum, kind,
                    charge_mA, discharge_mA, soc50_mA,
                    f"{capacity_mAh:.6f}", f"{duration_s:.3f}", note,
                ])
                self._cap_file.flush()
            except Exception:
                return None
            return {
                "timestamp": ts,
                "batnum": str(batnum),
                "kind": kind,
                "charge_current_mA": str(charge_mA),
                "discharge_current_mA": str(discharge_mA),
                "soc50_charge_current_mA": str(soc50_mA),
                "capacity_mAh": f"{capacity_mAh:.6f}",
                "duration_s": f"{duration_s:.3f}",
                "note": note,
            }

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._serial_file.close()
            except Exception:
                pass
            try:
                self._cap_file.close()
            except Exception:
                pass