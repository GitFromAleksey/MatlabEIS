from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
import threading
import time

from .logger import RunLogs, SessionLogs, timestamp

POINT_BUFFER = 3600


@dataclass
class PhaseResult:
    capacity: float
    energy: float
    integrated_s: float

    @property
    def current(self) -> float | None:
        return self.capacity * 3600 / self.integrated_s if self.integrated_s > 0 else None


@dataclass
class Integrator:
    q: float = 0.0
    e: float = 0.0
    duration: float = 0.0
    anchor: tuple[float, float, float] | None = None

    def accept(self, t: float, current: float, voltage: float) -> tuple[float, float]:
        old = self.anchor
        self.anchor = (t, abs(current), voltage)
        if old is None:
            return 0.0, 0.0
        dt = t - old[0]
        if dt <= 0:
            return 0.0, 0.0
        dq = (old[1] + abs(current)) * 0.5 * 1000 * dt / 3600
        de = (old[1]*old[2] + abs(current)*voltage) * 0.5 * dt / 3600
        if not (math.isfinite(dq) and math.isfinite(de) and math.isfinite(self.q+dq) and math.isfinite(self.e+de)):
            raise ValueError("Nonfinite integration")
        self.q += dq
        self.e += de
        self.duration += dt
        return dq, de

    def result(self):
        return PhaseResult(self.q, self.e, self.duration)


class Session:
    """All mutable fields are owned by Engine.cv's lock."""
    def __init__(self, run: RunLogs, n: int, params: dict):
        self.run, self.n, self.params = run, n, params.copy()
        self.start = time.monotonic()
        self.started = timestamp()
        self.logs = SessionLogs(run.path, n, params, self.started)
        self.id = self.logs.id
        self.setpoint = params["normal_current_mA"]
        self.status = "starting"
        self.phase = "idle"
        self.cycle = 0
        self.expected: str | None = None
        self.armed = False
        self.confirmed = False
        self.phase_done = False
        self.deadline: float | None = None
        self.relax_deadline: float | None = None
        self.cancelled = False
        self.closed = False
        self.finish_when: float | None = None
        self.stop_reason = ""
        self.stop_note = ""
        self.stop_kind = ""
        self.stop_phase = "idle"
        self.stop_cycle = 0
        self.integrator = Integrator()
        self.net_q = self.net_e = 0.0
        self.discharge: PhaseResult | None = None
        self.complete_count = 0
        self.sums = dict(capacity_charge_mAh=0., capacity_discharge_mAh=0.,
                         energy_charge_Wh=0., energy_discharge_Wh=0.,
                         efficiency_pct=0., energy_efficiency_pct=0.)
        self.eff_counts = dict(efficiency_pct=0, energy_efficiency_pct=0)
        self.latest_cycle: dict | None = None
        self.last_phase: dict | None = None
        self.initial: dict | None = None
        self.points = deque(maxlen=POINT_BUFFER)
        self.events = deque(maxlen=1000)
        self.point_seq = 0
        self.event_seq = 0
        self.sign_warn_at = -float("inf")
        self.log_error = False
        try:
            self.event("session_start")
            self.point(self.start, self.started, "", None, None, None)
        except Exception:
            self.logs.close()
            raise

    def elapsed(self, now=None) -> float:
        t = self.finish_when if self.finish_when is not None else (time.monotonic() if now is None else now)
        return max(0., t-self.start)

    def event(self, event: str, detail: str = "", now=None, ts=None):
        t = time.monotonic() if now is None else now
        self.event_seq += 1
        row = dict(timestamp=ts or timestamp(), elapsed_s=round(self.elapsed(t), 3),
                   batnum=self.n, cycle=self.cycle, phase=self.phase, event=event,
                   detail=detail, seq=self.event_seq)
        self.logs.events.write(row)
        self.events.append(row)

    def point(self, t, ts, state, voltage, current, pwm):
        self.point_seq += 1
        row = dict(timestamp=ts, elapsed_s=round(self.elapsed(t), 3), batnum=self.n, cycle=self.cycle,
                   phase=self.phase, batt_state=state, voltage_V=voltage, current_A=current, pwm=pwm,
                   net_capacity_mAh=self.net_q, net_energy_Wh=self.net_e, seq=self.point_seq)
        self.logs.points.write(row)
        self.points.append(row)

    def result(self, kind, now, ts, cycle=None, **fields):
        row = dict(timestamp=ts, batnum=self.n, cycle=self.cycle if cycle is None else cycle,
                   kind=kind, duration_s=self.elapsed(now), **fields)
        self.run.result(self.logs, row)
        return row

    def begin_phase(self, phase: str, k: int):
        self.phase = phase
        self.cycle = k
        self.phase_done = False
        self.expected = "PRE_DIS" if phase == "discharge" else "CHARGE"
        self.armed = self.confirmed = False
        self.integrator = Integrator()
        self.relax_deadline = None
        timeout = "timeout_discharge_s" if phase == "discharge" else "timeout_charge_s"
        self.deadline = time.monotonic() + self.params[timeout]
        self.event("phase_requested", self.expected)

    def accept_active(self, now: float, current: float, voltage: float):
        dq, de = self.integrator.accept(now, current, voltage)
        sign = -1 if self.expected == "PRE_DIS" else 1
        self.net_q += sign * dq
        self.net_e += sign * de
        if current*sign < 0 and now-self.sign_warn_at >= 30:
            self.sign_warn_at = now
            self.run.message("WARNING", f"Battery {self.n}: measured current sign differs from {self.expected}; integration uses phase.")

    def complete_phase(self, now, ts):
        if self.phase_done or self.cancelled or not self.confirmed:
            return
        self.phase_done = True
        self.integrator.anchor = None
        result = self.integrator.result()
        is_dis = self.expected == "PRE_DIS"
        label = "discharge" if is_dis else "charge"
        kind = "initial_charge" if self.phase == "initial_charge" else "cycle_" + label
        self.last_phase = self.result(kind, now, ts,
            **{f"{label}_current_mA": result.current,
               f"capacity_{label}_mAh": result.capacity,
               f"energy_{label}_Wh": result.energy,
               "note": "preparatory_charge" if kind == "initial_charge" else ""})
        self.event("phase_complete", self.expected, now, ts)
        if kind == "initial_charge":
            self.initial = self.last_phase
        elif is_dis:
            self.discharge = result
        else:
            d = self.discharge
            if d is None:
                raise RuntimeError("Measurement charge has no completed paired discharge")
            q, e = result.capacity, result.energy
            ce = d.capacity/q*100 if q != 0 else None
            ee = d.energy/e*100 if e != 0 else None
            note = []
            for name, value in (("CE", ce), ("EE", ee)):
                if value is None:
                    note.append(f"{name}=undefined_zero_charge")
                    self.run.message("WARNING", f"Battery {self.n} cycle {self.cycle}: {name} undefined (zero charge denominator)")
                elif value > 100:
                    note.append(f"{name}=above_100")
                    self.run.message("WARNING", f"Battery {self.n} cycle {self.cycle}: {name} above 100%")
            row = self.result("cycle_summary", now, ts, charge_current_mA=result.current,
                discharge_current_mA=d.current, capacity_charge_mAh=q,
                capacity_discharge_mAh=d.capacity, energy_charge_Wh=e, energy_discharge_Wh=d.energy,
                efficiency_pct=ce, energy_efficiency_pct=ee, note=";".join(note))
            self.latest_cycle = row
            self.complete_count += 1
            for key in self.sums:
                value = row[key]
                if value is not None:
                    self.sums[key] += value
                    if key in self.eff_counts:
                        self.eff_counts[key] += 1
            self.event("cycle_complete", "", now, ts)
            self.discharge = None
        self.phase = "discharge_relax" if is_dis else "charge_relax"
        self.relax_deadline = now + self.params[f"relax_after_{label}_s"]
        self.deadline = None
        self.event("relaxation_start", "", now, ts)

    def averages(self) -> dict:
        out = {}
        for key, value in self.sums.items():
            count = self.eff_counts.get(key, self.complete_count)
            out[key] = value/count if count else None
        return out

    def finish(self, kind, reason, note=""):
        if self.closed:
            return
        now, ts = time.monotonic(), timestamp()
        self.finish_when = now
        self.closed = True
        self.status = "completed" if kind == "completed" else kind
        self.stop_reason = reason
        if kind != "completed":
            try:
                self.result(kind, now, ts, cycle=self.stop_cycle,
                    note=f"reason={reason};phase={self.stop_phase};cycle={self.stop_cycle}" + (f";{note}" if note else ""))
            except OSError as exc:
                self.run.message("ERROR", f"Battery {self.n}: terminal result could not be saved: {exc}")
        if self.complete_count:
            try:
                self.result("session_summary", now, ts, cycle=0, **self.averages(),
                            note=f"cycles={self.complete_count}")
            except OSError as exc:
                self.run.message("ERROR", f"Battery {self.n}: session summary could not be saved: {exc}")
        try:
            self.event("session_end", f"{kind};reason={reason}", now, ts)
        except OSError:
            pass
        self.logs.close()
        self.run.message("INFO" if kind != "error" else "ERROR",
                         f"Battery {self.n}: session {self.id} {self.status} ({reason}); {self.complete_count} measured cycles")

    def view(self, now: float) -> dict:
        return dict(id=self.id, started=self.started, status=self.status, phase=self.phase,
                    cycle=self.cycle, completed_cycles=self.complete_count,
                    params=self.params, setpoint=self.setpoint, elapsed_s=self.elapsed(now),
                    relax_remaining_s=max(0, self.relax_deadline-now) if self.relax_deadline and not self.cancelled else 0,
                    net_capacity_mAh=self.net_q, net_energy_Wh=self.net_e, averages=self.averages(),
                    last_phase=self.last_phase, initial=self.initial, latest_cycle=self.latest_cycle,
                    reason=self.stop_reason, closed=self.closed, point_seq=self.point_seq,
                    event_seq=self.event_seq, recent_points=list(self.points)[-12:],
                    recent_events=list(self.events)[-16:])


@dataclass
class Channel:
    n: int
    state: str = "UNKNOWN"
    voltage: float | None = None
    current: float | None = None
    pwm: int | None = None
    last_data: float | None = None
    last_timestamp: str | None = None
    info: dict = field(default_factory=dict)
    initialized: bool = False
    unconfirmed: bool = True
    stopping: bool = False
    epoch: int = 0
    session: Session | None = None
    normal_lock: threading.Lock = field(default_factory=threading.Lock)
    stop_thread: threading.Thread | None = None
    error: str = ""
