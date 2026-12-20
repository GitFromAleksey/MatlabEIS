from __future__ import annotations
import threading
import time
from typing import Optional
from .config import BatteryConfig
from .controller import Controller
from .logger import SessionLogger
from .protocol import StreamRecord, StateChange
from .state import BatteryState, ChartPoint, Phase, PointBuffer, SessionStatus


class SessionStopped(Exception):
    pass


class SessionError(Exception):
    pass


class BatterySession:
    def __init__(
        self,
        batnum: int,
        cfg: BatteryConfig,
        controller: Controller,
        state: BatteryState,
        buffer: PointBuffer,
        logger: SessionLogger,
    ):
        self.batnum = batnum
        self.cfg = cfg
        self.ctrl = controller
        self.state = state
        self.buffer = buffer
        self.logger = logger

        self._cond = threading.Condition()
        self._phase_target: Optional[str] = None
        self._phase_complete = False
        self._stopped = False

        self._integrating = False
        self._current_capacity = 0.0
        self._last_integrate_ts: Optional[float] = None

        self._current_cycle = 0
        self._session_start = 0.0
        self.status = SessionStatus.IDLE
        self.phase = Phase.IDLE
        self._thread: Optional[threading.Thread] = None

    # ---------- TX helpers (log the command as TX) ----------
    def _tx(self, line: str) -> None:
        self.logger.log_serial("TX", self.batnum, line)
        self.ctrl.send(line)

    def _setcur(self, mA: int) -> None:
        self._tx(f"setcur {self.batnum} {int(mA)}")

    def _setmode(self, mode: int) -> None:
        self._tx(f"setmode {self.batnum} {int(mode)}")

    # ---------- Notifications from dispatcher ----------
    def notify_state_change(self, change: StateChange) -> None:
        with self._cond:
            if self._phase_target and change.to_state == self._phase_target:
                self._phase_complete = True
                self._cond.notify_all()

    def on_stream_record(self, rec: StreamRecord) -> None:
        # Chart point
        self.buffer.add(ChartPoint(
            timestamp=time.time(),
            voltage=rec.voltage,
            current=rec.current,
            pwm=rec.pwm,
            state=rec.state,
            capacity_mAh=self._current_capacity if self._integrating else None,
        ))
        # Integrate only in PRE_DIS/DISCHARGE while integrating flag set
        if self._integrating and rec.state in ("PRE_DIS", "DISCHARGE"):
            now = time.time()
            if self._last_integrate_ts is not None:
                dt = now - self._last_integrate_ts
                if 0 < dt < 10:
                    self._current_capacity += abs(rec.current) * 1000.0 * dt / 3600.0
            self._last_integrate_ts = now

    def request_stop(self) -> None:
        with self._cond:
            self._stopped = True
            self._cond.notify_all()

    # ---------- Wait primitives ----------
    def _arm(self, target: str) -> None:
        with self._cond:
            self._phase_target = target
            self._phase_complete = False

    def _wait_phase(self, timeout_s: float) -> Optional[bool]:
        """True ok, False timeout, None stopped."""
        with self._cond:
            deadline = time.time() + timeout_s
            while not self._phase_complete and not self._stopped:
                remaining = deadline - time.time()
                if remaining <= 0:
                    self._phase_target = None
                    return False
                self._cond.wait(timeout=min(remaining, 0.5))
            self._phase_target = None
            if self._stopped:
                return None
            return True

    def _relax_wait(self, seconds: float) -> Optional[bool]:
        with self._cond:
            deadline = time.time() + seconds
            while not self._stopped:
                remaining = deadline - time.time()
                if remaining <= 0:
                    return True
                self._cond.wait(timeout=min(remaining, 0.5))
            return None

    # ---------- Integration ----------
    def _start_integration(self) -> None:
        self._current_capacity = 0.0
        self._last_integrate_ts = None
        self._integrating = True

    def _stop_integration(self) -> float:
        self._integrating = False
        return self._current_capacity

    # ---------- Phase actions ----------
    def _relax_after(self, seconds: float) -> None:
        self.phase = Phase.RELAX
        r = self._relax_wait(seconds)
        if r is None:
            raise SessionStopped()

    def _do_charge(self, current_mA: int) -> None:
        self.phase = Phase.CHARGE
        self._arm("CHARGE_RELAX")
        self._setcur(current_mA)
        self._setmode(1)
        r = self._wait_phase(self.cfg_num_charge_timeout())
        if r is None:
            raise SessionStopped()
        if r is False:
            raise SessionError("timeout_charge")
        self._relax_after(self.cfg_relax_charge())

    def _do_discharge(self, current_mA: int) -> float:
        self.phase = Phase.DISCHARGE
        self._start_integration()
        self._arm("DIS_RELAX")
        self._setcur(current_mA)
        self._setmode(11)
        r = self._wait_phase(self.cfg_num_discharge_timeout())
        if r is None:
            self._stop_integration()
            raise SessionStopped()
        if r is False:
            self._stop_integration()
            raise SessionError("timeout_discharge")
        cap = self._stop_integration()
        self._relax_after(self.cfg_relax_discharge())
        return cap

    # Config shortcuts (set externally by session manager)
    cfg_num_charge_timeout = lambda self: 14400.0
    cfg_num_discharge_timeout = lambda self: 14400.0
    cfg_relax_charge = lambda self: 300.0
    cfg_relax_discharge = lambda self: 300.0

    def configure_timings(self, timeout_charge_s: float, timeout_discharge_s: float,
                          relax_after_charge_s: float, relax_after_discharge_s: float) -> None:
        self.cfg_num_charge_timeout = lambda: timeout_charge_s
        self.cfg_num_discharge_timeout = lambda: timeout_discharge_s
        self.cfg_relax_charge = lambda: relax_after_charge_s
        self.cfg_relax_discharge = lambda: relax_after_discharge_s

    # ---------- Logging ----------
    def _log_capacity(self, cycle: int, kind: str,
                      charge_mA: Optional[int], discharge_mA: Optional[int],
                      control_mA: Optional[int], capacity_mAh: Optional[float],
                      note: str = "") -> None:
        dur = time.time() - self._session_start
        self.logger.log_capacity(
            batnum=self.batnum, cycle=cycle, kind=kind,
            charge_mA=charge_mA, discharge_mA=discharge_mA,
            control_mA=control_mA, capacity_mAh=capacity_mAh,
            duration_s=dur, note=note,
        )

    # ---------- Sequences ----------
    def _run_control_first(self) -> None:
        self._current_cycle = 1
        # 1) pre-charge
        self._do_charge(self.cfg.normal_current_mA)
        # 2) control discharge (low)
        cap = self._do_discharge(self.cfg.control_current_mA)
        # 3) top-up charge
        self._do_charge(self.cfg.normal_current_mA)
        self._log_capacity(
            cycle=1, kind="control_first",
            charge_mA=self.cfg.normal_current_mA,
            discharge_mA=self.cfg.control_current_mA,
            control_mA=self.cfg.control_current_mA,
            capacity_mAh=cap,
        )

    def _run_normal_cycle(self, k: int) -> None:
        self._current_cycle = k
        cap = self._do_discharge(self.cfg.normal_current_mA)
        self._do_charge(self.cfg.normal_current_mA)
        self._log_capacity(
            cycle=k, kind="cycle_discharge",
            charge_mA=self.cfg.normal_current_mA,
            discharge_mA=self.cfg.normal_current_mA,
            control_mA=None,
            capacity_mAh=cap,
        )

    def _run_control_after_n(self, k: int) -> None:
        # right after cycle k's charge + relaxation
        cap = self._do_discharge(self.cfg.control_current_mA)
        self._do_charge(self.cfg.normal_current_mA)
        self._log_capacity(
            cycle=k, kind="control_after_N",
            charge_mA=self.cfg.normal_current_mA,
            discharge_mA=self.cfg.control_current_mA,
            control_mA=self.cfg.control_current_mA,
            capacity_mAh=cap,
        )

    def _finish_session(self, error_reason: Optional[str] = None) -> None:
        # send setmode -1
        try:
            self._setmode(-1)
        except Exception:
            pass
        # arm INIT and wait briefly
        self._arm("INIT")
        with self._cond:
            deadline = time.time() + 10.0
            while not self._phase_complete:
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                self._cond.wait(timeout=min(remaining, 0.5))
        if error_reason:
            self.status = SessionStatus.ERROR
        elif self._stopped:
            self.status = SessionStatus.STOPPED
        else:
            self.status = SessionStatus.IDLE
        self.phase = Phase.IDLE

    # ---------- Main run ----------
    def _run(self) -> None:
        try:
            self._run_control_first()
            if self.cfg.control_every_n == 1:
                self._run_control_after_n(1)
            for k in range(2, self.cfg.num_cycles + 1):
                self._run_normal_cycle(k)
                if k == self.cfg.control_every_n:
                    self._run_control_after_n(k)
            self._finish_session()
        except SessionStopped:
            self._log_capacity(
                cycle=self._current_cycle, kind="stopped",
                charge_mA=None, discharge_mA=None,
                control_mA=None, capacity_mAh=None,
                note="reason=user",
            )
            self._finish_session()
        except SessionError as e:
            self._log_capacity(
                cycle=self._current_cycle, kind="error",
                charge_mA=None, discharge_mA=None,
                control_mA=None, capacity_mAh=None,
                note=f"reason={e}",
            )
            self._finish_session(error_reason=str(e))
        except Exception as e:
            self._log_capacity(
                cycle=self._current_cycle, kind="error",
                charge_mA=None, discharge_mA=None,
                control_mA=None, capacity_mAh=None,
                note=f"reason=unexpected:{type(e).__name__}",
            )
            self._finish_session(error_reason=str(e))

    def start(self) -> None:
        self._session_start = time.time()
        self.status = SessionStatus.RUNNING
        self.phase = Phase.IDLE
        self._thread = threading.Thread(
            target=self._run, name=f"session-{self.batnum}", daemon=True,
        )
        self._thread.start()

    def is_running(self) -> bool:
        return self.status == SessionStatus.RUNNING