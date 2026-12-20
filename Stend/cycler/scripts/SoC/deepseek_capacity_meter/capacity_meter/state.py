import os
import time
import threading
from enum import Enum

from capacity_meter.protocol import extract_batnum_from_line


class Phase(Enum):
    IDLE = "idle"
    CHARGE = "charge"
    RELAX_AFTER_CHARGE = "relax_after_charge"
    DISCHARGE = "discharge"
    RELAX_AFTER_DISCHARGE = "relax_after_discharge"
    SOC50 = "soc50"
    CLOSING = "closing"


class Event:
    __slots__ = ("type", "data")

    def __init__(self, type, **data):
        self.type = type
        self.data = data


class SharedState:
    def __init__(self, config, controller, transport):
        self.config = config
        self.controller = controller
        self.transport = transport
        self.lock = threading.RLock()
        self.sessions = {}   # batnum -> MeterSession (active)
        self.loggers = {}    # batnum -> SessionLogger (active)
        self.telemetry = {}  # batnum -> latest telemetry dict
        self.event_log = []  # recent events
        self.history = []    # capacity rows from this program run
        self.startup_time = time.time()
        self._disconnected = False

    # ---------- session lifecycle ----------

    def start_session(self, batnum):
        from capacity_meter.meter import MeterSession
        from capacity_meter.logger import SessionLogger
        with self.lock:
            if batnum in self.sessions:
                return None, f"bat {batnum} already running"
            if batnum not in self.config.batteries:
                return None, f"bat {batnum} not configured"
            try:
                logger = SessionLogger(self.config.logs_dir)
            except Exception as e:
                return None, f"cannot create log dir: {e}"
            session = MeterSession(
                batnum, self.config, self.controller, self, logger
            )
            self.sessions[batnum] = session
            self.loggers[batnum] = logger
        session.start()
        self.add_event(f"bat {batnum}: session started ({os.path.basename(logger.dir)})")
        return session, None

    def stop_session(self, batnum):
        with self.lock:
            session = self.sessions.get(batnum)
        if session is None:
            return f"bat {batnum} not running"
        session.request_stop()
        return None

    def stop_all(self):
        with self.lock:
            sessions = list(self.sessions.values())
        for s in sessions:
            s.request_stop()

    def _on_session_end(self, session):
        with self.lock:
            batnum = session.batnum
            if self.sessions.get(batnum) is session:
                del self.sessions[batnum]
            self.loggers.pop(batnum, None)
        self.add_event(f"bat {batnum}: session closed (kind={session.kind})")

    # ---------- events / history ----------

    def add_event(self, message, level="info"):
        entry = {"timestamp": time.time(), "level": level, "message": message}
        with self.lock:
            self.event_log.append(entry)
            if len(self.event_log) > 500:
                self.event_log = self.event_log[-500:]
        print(f"[{level.upper()}] {message}", flush=True)

    def add_history_row(self, run_dir, row):
        with self.lock:
            r = dict(row)
            r["_run_dir"] = os.path.basename(run_dir)
            self.history.append(r)
            if len(self.history) > 1000:
                self.history = self.history[-1000:]

    # ---------- RX/TX logging ----------

    def log_rx(self, batnum, raw):
        with self.lock:
            if batnum is not None:
                logger = self.loggers.get(batnum)
                if logger:
                    logger.log_serial("RX", batnum, raw)
            else:
                for logger in list(self.loggers.values()):
                    logger.log_serial("RX", None, raw)

    # ---------- dispatcher callbacks ----------

    def dispatch_stream(self, data, raw):
        batnum = data["batnum"]
        with self.lock:
            self.telemetry[batnum] = {
                "state": data["state"],
                "voltage": data["voltage_V"],
                "current": data["current_A"],
                "pwm": data["pwm"],
                "timestamp": time.time(),
            }
            session = self.sessions.get(batnum)
            logger = self.loggers.get(batnum)
        if logger:
            logger.log_serial("RX", batnum, raw)
        if session:
            session.post_event(Event("stream", **data))

    def dispatch_changestate(self, data, raw):
        batnum = data["batnum"]
        with self.lock:
            session = self.sessions.get(batnum)
            logger = self.loggers.get(batnum)
        if logger:
            logger.log_serial("RX", batnum, raw)
        if session:
            session.post_event(Event("changestate", **data))

    def on_serial_disconnect(self, reason):
        self._disconnected = True
        with self.lock:
            sessions = list(self.sessions.values())
        self.add_event(f"Serial disconnect: {reason}", level="error")
        for s in sessions:
            s.mark_disconnected()

    # ---------- snapshots for web / cli ----------

    def get_snapshot(self):
        with self.lock:
            last_measure = {}
            for row in self.history:
                if row.get("kind") == "measure":
                    try:
                        bn = int(row.get("batnum", ""))
                        last_measure[bn] = float(row.get("capacity_mAh", 0))
                    except (ValueError, TypeError):
                        pass

            bats = {}
            for batnum in (0, 1, 2):
                tel = self.telemetry.get(batnum, {})
                session = self.sessions.get(batnum)
                if session:
                    bats[batnum] = {
                        "active": True,
                        "phase": session.phase.value,
                        "state": tel.get("state"),
                        "voltage": tel.get("voltage"),
                        "current": tel.get("current"),
                        "pwm": tel.get("pwm"),
                        "integrated_mAh": session.integrated_mAh,
                        "duration_s": session.duration(),
                        "kind": session.kind,
                        "error_reason": session.error_reason,
                        "last_measure_mAh": last_measure.get(batnum),
                    }
                else:
                    bats[batnum] = {
                        "active": False,
                        "phase": "idle",
                        "state": tel.get("state"),
                        "voltage": tel.get("voltage"),
                        "current": tel.get("current"),
                        "pwm": tel.get("pwm"),
                        "integrated_mAh": None,
                        "duration_s": None,
                        "kind": None,
                        "error_reason": None,
                        "last_measure_mAh": last_measure.get(batnum),
                    }
            return {
                "uptime_s": time.time() - self.startup_time,
                "batteries": bats,
                "events": self.event_log[-50:],
            }

    def get_history(self, limit=200):
        with self.lock:
            rows = list(self.history)
        rows.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
        return rows[:limit]