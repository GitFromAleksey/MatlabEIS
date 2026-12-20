from __future__ import annotations
import os
import threading
import time
from datetime import datetime
from typing import Dict, Optional

from .config import Config
from .controller import Controller
from .cycler import BatterySession
from .logger import SessionLogger
from .protocol import StateChange, StreamRecord
from .state import BatteryState, PointBuffer, SessionStatus


class SessionManager:
    def __init__(self, config: Config, controller: Controller):
        self.config = config
        self.controller = controller
        self._lock = threading.Lock()
        self._run_dir_lock = threading.Lock()
        self.sessions: Dict[int, Optional[BatterySession]] = {}
        self.loggers: Dict[int, Optional[SessionLogger]] = {}
        self.states: Dict[int, BatteryState] = {
            b.batnum: BatteryState(batnum=b.batnum) for b in config.batteries
        }
        self.buffers: Dict[int, PointBuffer] = {
            b.batnum: PointBuffer() for b in config.batteries
        }
        os.makedirs(config.logs_dir, exist_ok=True)

    # ---------- Run directory naming ----------
    def _make_run_name(self) -> str:
        with self._run_dir_lock:
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            base = f"run_{ts}"
            name = base
            idx = 0
            while os.path.exists(os.path.join(self.config.logs_dir, name)):
                idx += 1
                name = f"{base}_{idx}"
            return name

    # ---------- Start / stop ----------
    def start(self, batnum: int) -> str:
        with self._lock:
            existing = self.sessions.get(batnum)
            if existing and existing.status == SessionStatus.RUNNING:
                return f"bat {batnum} already running"
            try:
                bcfg = self.config.get_battery(batnum)
            except ValueError as e:
                return str(e)

            # Fresh buffer for a new session
            self.buffers[batnum] = PointBuffer()

            run_name = self._make_run_name()
            logger = SessionLogger(self.config.logs_dir, run_name)
            sess = BatterySession(
                batnum=batnum, cfg=bcfg, controller=self.controller,
                state=self.states[batnum], buffer=self.buffers[batnum],
                logger=logger,
            )
            sess.configure_timings(
                timeout_charge_s=self.config.timeout_charge_s,
                timeout_discharge_s=self.config.timeout_discharge_s,
                relax_after_charge_s=self.config.relax_after_charge_s,
                relax_after_discharge_s=self.config.relax_after_discharge_s,
            )
            self.sessions[batnum] = sess
            self.loggers[batnum] = logger
            sess.start()
            return f"bat {batnum} started (run={run_name})"

    def stop(self, batnum: int) -> str:
        with self._lock:
            s = self.sessions.get(batnum)
        if s and s.status == SessionStatus.RUNNING:
            s.request_stop()
            return f"bat {batnum} stop requested"
        return f"bat {batnum} not running"

    def stop_all(self) -> str:
        with self._lock:
            running = [
                s for s in self.sessions.values()
                if s and s.status == SessionStatus.RUNNING
            ]
        for s in running:
            s.request_stop()
        return f"stop requested for {len(running)} session(s)"

    # ---------- Dispatcher callbacks ----------
    def log_rx(self, batnum: Optional[int], raw: str) -> None:
        with self._lock:
            if batnum is None:
                targets = [
                    lg for bn, lg in self.loggers.items()
                    if lg is not None and self.sessions.get(bn)
                    and self.sessions[bn].status == SessionStatus.RUNNING
                ]
            else:
                lg = self.loggers.get(batnum)
                s = self.sessions.get(batnum)
                targets = [lg] if (lg and s and s.status == SessionStatus.RUNNING) else []
        for lg in targets:
            lg.log_serial("RX", batnum, raw)

    def on_stream_record(self, rec: StreamRecord) -> None:
        st = self.states.get(rec.batnum)
        if st:
            st.update(rec)
        with self._lock:
            s = self.sessions.get(rec.batnum)
        if s and s.status == SessionStatus.RUNNING:
            s.on_stream_record(rec)

    def on_state_change(self, change: StateChange) -> None:
        with self._lock:
            s = self.sessions.get(change.batnum)
        if s and s.status == SessionStatus.RUNNING:
            s.notify_state_change(change)

    # ---------- Status (for CLI / Web) ----------
    def status_snapshot(self):
        now = time.time()
        out = []
        with self._lock:
            sessions = dict(self.sessions)
        for b in self.config.batteries:
            bn = b.batnum
            st = self.states[bn]
            rec = st.last_record
            sess = sessions.get(bn)
            if sess:
                dur = (now - sess._session_start) if sess.status == SessionStatus.RUNNING else 0.0
                out.append({
                    "batnum": bn,
                    "session_status": sess.status,
                    "phase": sess.phase,
                    "cycle": sess._current_cycle,
                    "num_cycles": b.num_cycles,
                    "duration_s": dur,
                    "state": rec.state if rec else None,
                    "voltage": rec.voltage if rec else None,
                    "current": rec.current if rec else None,
                    "pwm": rec.pwm if rec else None,
                    "capacity_mAh": sess._current_capacity if sess._integrating else None,
                })
            else:
                out.append({
                    "batnum": bn,
                    "session_status": SessionStatus.IDLE,
                    "phase": None,
                    "cycle": 0,
                    "num_cycles": b.num_cycles,
                    "duration_s": 0.0,
                    "state": rec.state if rec else None,
                    "voltage": rec.voltage if rec else None,
                    "current": rec.current if rec else None,
                    "pwm": rec.pwm if rec else None,
                    "capacity_mAh": None,
                })
        return out

    def shutdown(self) -> None:
        self.stop_all()
        with self._lock:
            loggers = list(self.loggers.values())
        time.sleep(1.0)
        for lg in loggers:
            if lg:
                lg.close()