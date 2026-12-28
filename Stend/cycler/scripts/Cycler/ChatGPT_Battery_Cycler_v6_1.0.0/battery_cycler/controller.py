from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
import time
from typing import Any

import serial

from .config import CHEMISTRIES, ConfigStore, sanitized
from .logger import RunLogs, timestamp
from .protocol import ACTIVE, STATES, Record, parse_dump, parse_line
from .state import Channel, Session
from .transport import SerialConnection

ACK_SECONDS = 2.0
COMMAND_GAP = 0.1
STALE_SECONDS = 10.0


@dataclass
class Pending:
    n: int
    kind: str
    expected: str | None = None
    sent: float = 0.0
    expires: float = 0.0
    done: bool = False
    value: Any = None


class CommandError(RuntimeError):
    pass


class Engine:
    """Shared serial controller/session service. cv protects all mutable channel state."""

    def __init__(self, config: ConfigStore):
        self.config = config
        self.applied = config.applied
        root = Path(self.applied["logs_dir"])
        if not root.is_absolute():
            root = config.path.parent / root
        self.logs = RunLogs(root, sanitized(self.applied))
        self.cv = threading.Condition(threading.RLock())
        self.channels = [Channel(n) for n in range(3)]
        self.sessions: dict[str, Session] = {}
        self.link: SerialConnection | None = None
        self.pending: dict[int, Pending] = {}
        self.dump_lock = threading.Lock()
        self.dump_request: Pending | None = None
        self.dump_lines: list[str] = []
        self.dump_rows: list[tuple[dict, bool]] = []
        self.dump_session: Session | None = None
        self.dump_owner: int | None = None
        self.logon_time: float | None = None
        self.status = "CONNECTING"
        self.fault: str | None = None
        self.global_log_error = False
        self.estop = False
        self.shutdown_requested = False
        self.exit_event = threading.Event()
        self.urgent_writes = 0
        self.supervisor: threading.Thread | None = None
        self.watchdog: threading.Thread | None = None

    def message(self, message, level="INFO"):
        self.logs.message(level, message)

    def start_background(self):
        self.supervisor = threading.Thread(target=self._supervise, name="connection-supervisor", daemon=True)
        self.watchdog = threading.Thread(target=self._watchdog, name="stream-watchdog", daemon=True)
        self.supervisor.start()
        self.watchdog.start()

    @staticmethod
    def _channel_number(n: int):
        if isinstance(n, bool) or not isinstance(n, int) or n not in (0, 1, 2):
            raise CommandError("Battery ID must be 0, 1 or 2")

    def _normal_ok(self, c: Channel, epoch: int, link: SerialConnection | None):
        return (link is not None and self.link is link and not link.failed.is_set()
                and not link.closed.is_set() and self.fault is None
                and not self.shutdown_requested and not self.estop
                and not self.global_log_error and not c.stopping and c.epoch == epoch)

    def _stop_ok(self, c: Channel, epoch: int, link: SerialConnection | None):
        return (link is not None and self.link is link and not link.failed.is_set()
                and not link.closed.is_set() and c.stopping and c.epoch == epoch)

    def _flush_dump(self, matched: int | None = None):
        # cv held; only the known owner's session rows are deferred.
        rows, s = self.dump_rows, self.dump_session
        self.dump_rows = []
        self.dump_lines = []
        self.dump_owner = None
        self.dump_session = None
        if matched is not None:
            for row, is_fragment in rows:
                if is_fragment:
                    self.logs.tag(row, matched)
        if s is not None and not s.closed:
            for row, fragment in rows:
                if not fragment or matched == s.n:
                    self._session_raw(s, row)

    def _session_raw(self, s: Session, row: dict):
        if s.closed or s.log_error:
            return
        try:
            s.logs.serial.write(row)
        except (OSError, ValueError) as exc:
            self._session_log_failed(s, str(exc))

    def _session_log_failed(self, s: Session, detail: str):
        if not s.log_error:
            s.log_error = True
            self.message(f"Battery {s.n}: logging failure: {detail}", "ERROR")
            self._schedule_stop(self.channels[s.n], "error", "logging_failure")

    def _global_log_failed(self, exc):
        if self.global_log_error:
            return
        self.global_log_error = True
        self.message(f"Mandatory common log failed; disabling starts: {exc}", "ERROR")
        for c in self.channels:
            if c.session is not None and not c.session.closed:
                self._schedule_stop(c, "error", "logging_failure")

    def _raw(self, direction, raw, n, ts, fragment=False):
        # cv held. Write common CSV first. An unattributable fragment stays
        # empty in common CSV; the parsed dump later enriches UI attribution.
        try:
            row = self.logs.raw(direction, raw, n, ts)
        except (OSError, ValueError) as exc:
            self._global_log_failed(exc)
            return
        if fragment:
            if len(self.dump_rows) < 4096:
                self.dump_rows.append((row, True))
            return
        if n is None:
            return
        c = self.channels[n]
        s = c.session
        if s is not None and not s.closed:
            if self.dump_lines and self.dump_session is s:
                if len(self.dump_rows) < 4096:
                    self.dump_rows.append((row, False))
                else:
                    self._flush_dump()
                    self._session_raw(s, row)
            else:
                self._session_raw(s, row)

    def _on_read(self, link, raw: str, t: float):
        ts = timestamp()
        with self.cv:
            if self.link is not link:
                return
            r = parse_line(raw)
            # A stream record, state event, setcur response or pure echo must
            # never be swallowed by a multi-line dump parser.
            is_echo = ("{" not in raw and r.kind == "raw" and
                       raw.strip().lstrip(">").strip().startswith(("setmode ", "setcur ", "setchem ", "info ", "logon ")))
            if r.kind == "raw" and not is_echo and "{" in raw:
                if self.dump_lines:
                    self._flush_dump()
                req = self.dump_request
                self.dump_owner = req.n if req is not None and not req.done else None
                self.dump_session = self.channels[self.dump_owner].session if self.dump_owner is not None else None
                self.dump_lines = [raw[raw.index("{"):]]
                self._raw("RX", raw, r.batnum, ts, fragment=True)
                if "}" in raw:
                    self._complete_dump(t)
                return
            if self.dump_lines and r.kind == "raw" and not is_echo and raw.strip() and raw.strip() != ">" and not raw.strip().startswith("---"):
                if len(self.dump_lines) >= 256:
                    self._flush_dump()
                else:
                    self.dump_lines.append(raw)
                    self._raw("RX", raw, r.batnum, ts, fragment=True)
                    if "}" in raw:
                        self._complete_dump(t)
                    return
            self._raw("RX", raw, r.batnum, ts)
            if r.kind in ("telemetry", "state"):
                self._on_state(r, t, ts)
            elif r.kind == "current_ack":
                p = self.pending.get(r.batnum)
                if p and p.kind == "current" and p.sent <= t <= p.expires:
                    p.done, p.value = True, r.values
            self.cv.notify_all()

    def _complete_dump(self, t: float):
        info = parse_dump(self.dump_lines)
        p = self.dump_request
        matched = (p is not None and self.pending.get(p.n) is p and p.sent <= t <= p.expires and
                   info.batnum == p.n and isinstance(info.values.get("bat_type"), str))
        self._flush_dump(info.batnum if matched else None)
        if matched:
            self.channels[p.n].info = info.values.copy()
            p.done, p.value = True, info.values.copy()
        self.cv.notify_all()

    def _on_state(self, r: Record, t: float, ts: str):
        c = self.channels[r.batnum]
        state = r.values["state"]
        old = c.state
        c.state = state
        tele = r.kind == "telemetry"
        if tele:
            c.current, c.voltage, c.pwm = r.values["current"], r.values["voltage"], r.values["pwm"]
            c.last_data, c.last_timestamp = t, ts
        if state not in STATES and state != old:
            self.message(f"Battery {c.n}: unknown controller state {state!r}", "WARNING")
        p = self.pending.get(c.n)
        s = c.session
        try:
            if s is not None and not s.closed and old != state and not s.log_error:
                s.event("state_transition", f"{r.values.get('source', old)}->{state}", t, ts)
            if p and p.sent <= t <= p.expires and not p.done:
                if p.kind == "stop" and state == "INIT" and (tele or r.values.get("source") == "NONE"):
                    p.done, p.value = True, True
                elif p.kind == "active" and state == p.expected and s and not s.cancelled and s.armed:
                    s.confirmed = True
                    s.status = "running"
                    if not s.log_error:
                        s.event("phase_confirmed", state, t, ts)
                    p.done, p.value = True, True
            if s and not s.closed:
                if not s.cancelled and not s.log_error and self.fault is None:
                    if s.deadline is not None and t >= s.deadline:
                        self._schedule_stop(c, "error", "phase_timeout")
                    elif s.phase in ("charge_relax", "discharge_relax"):
                        if state in ACTIVE:
                            self._schedule_stop(c, "error", "unexpected_active_state")
                    elif s.expected:
                        if state in ACTIVE and state != s.expected:
                            self._schedule_stop(c, "error", "unexpected_active_state")
                        elif state == s.expected and s.armed and s.confirmed:
                            if tele:
                                s.accept_active(t, c.current, c.voltage)
                        elif state == ("CHARGE_RELAX" if s.expected == "CHARGE" else "DIS_RELAX") and s.confirmed:
                            s.complete_phase(t, ts)
                            self.message(f"Battery {c.n}: {s.last_phase['kind']} completed, cycle {s.cycle}")
                        else:
                            # Known non-active or unknown state means do not bridge an interval.
                            s.integrator.anchor = None
                    elif state in ACTIVE:
                        self._schedule_stop(c, "error", "unexpected_active_state")
                if tele and not s.log_error and not s.closed:
                    s.point(t, ts, state, c.voltage, c.current, c.pwm)
            elif c.initialized and not c.stopping and state in ACTIVE and not c.unconfirmed:
                c.unconfirmed = True
                c.error = "Unexpected hardware activation; Retry Stop required"
                self.message(f"Battery {c.n}: unexpected active hardware with no session; stop not confirmed", "WARNING")
        except (OSError, ValueError, RuntimeError) as exc:
            if s and not s.closed:
                self._session_log_failed(s, str(exc))
        self.cv.notify_all()

    def _physical_failure(self, link, detail):
        with self.cv:
            if self.link is link:
                self.fault = "serial_disconnect"
                self.status = "DISCONNECTED"
                self.message(f"Serial connection lost: {detail}; hardware may still be active", "ERROR")
                for channel in self.channels:
                    if channel.session and not channel.session.closed:
                        self._cancel_session(channel.session, "error", "serial_disconnect")
                self.cv.notify_all()

    def _write_request(self, link, c, epoch, command, p, stopping, phase_deadline=None) -> bool:
        # Never hold a state lock during pacing or acknowledgement waits.
        # A bounded serial write is linearized with cancellation so that no
        # normal command can be emitted after its cancellation is accepted.
        if link is None:
            return False
        with self.cv:
            if stopping:
                self.urgent_writes += 1
        try:
            while True:
                with self.cv:
                    ok = self._stop_ok(c, epoch, link) if stopping else self._normal_ok(c, epoch, link)
                    if not ok or (phase_deadline is not None and time.monotonic() >= phase_deadline):
                        return False
                    if not stopping and self.urgent_writes:
                        self.cv.wait(0.02)
                        continue
                if not link.write_lock.acquire(timeout=0.05):
                    continue
                try:
                    gap = COMMAND_GAP - (time.monotonic()-link.last_write)
                    if gap > 0:
                        time.sleep(gap)
                    with self.cv:
                        ok = self._stop_ok(c, epoch, link) if stopping else self._normal_ok(c, epoch, link)
                        if not ok or (phase_deadline is not None and time.monotonic() >= phase_deadline):
                            return False
                        if not stopping and self.urgent_writes:
                            continue
                        self.pending[c.n] = p
                        if p.kind == "info":
                            self.dump_request = p
                        if p.kind == "active" and c.session:
                            c.session.armed = True
                        self._raw("TX", command, c.n, timestamp())
                        if not stopping and not self._normal_ok(c, epoch, link):
                            return False
                        try:
                            p.sent = time.monotonic()
                            p.expires = min(p.sent + ACK_SECONDS, phase_deadline) if phase_deadline is not None else p.sent + ACK_SECONDS
                            link.write(command)
                        except (OSError, serial.SerialException) as exc:
                            link.failed.set()
                            self._physical_failure(link, str(exc))
                            return False
                        return True
                finally:
                    link.write_lock.release()
        finally:
            if stopping:
                with self.cv:
                    self.urgent_writes -= 1
                    self.cv.notify_all()

    def _query(self, c, link, epoch, command, kind, attempts, expected=None, deadline=None):
        stopping = kind == "stop"
        for attempt in range(attempts):
            p = Pending(c.n, kind, expected)
            try:
                if not self._write_request(link, c, epoch, command, p, stopping, deadline):
                    return None
                with self.cv:
                    end = p.expires
                    while not p.done:
                        valid = self._stop_ok(c, epoch, link) if stopping else self._normal_ok(c, epoch, link)
                        remaining = end-time.monotonic()
                        if not valid or remaining <= 0:
                            break
                        self.cv.wait(remaining)
                    if p.done:
                        return p.value
                    if not (self._stop_ok(c, epoch, link) if stopping else self._normal_ok(c, epoch, link)):
                        return None
                    if deadline is not None and time.monotonic() >= deadline:
                        return None
                self.message(f"Battery {c.n}: {command} acknowledgement missing ({attempt+1}/{attempts})", "WARNING")
            finally:
                with self.cv:
                    if self.pending.get(c.n) is p:
                        self.pending.pop(c.n, None)
                    if self.dump_request is p:
                        self._flush_dump()
                        self.dump_request = None
                    self.cv.notify_all()
        return None

    def _info(self, c, link, epoch, chemistry=None):
        while not self.dump_lock.acquire(timeout=0.1):
            with self.cv:
                if not self._normal_ok(c, epoch, link):
                    return None
        try:
            cmd = f"info {c.n}" if chemistry is None else f"setchem {c.n} {CHEMISTRIES[chemistry]}"
            return self._query(c, link, epoch, cmd, "info", 1)
        finally:
            self.dump_lock.release()

    def _logon(self, link):
        with link.write_lock, self.cv:
            if self.link is not link or self.shutdown_requested or link.failed.is_set():
                return False
            try:
                self._raw("TX", "logon 1", None, timestamp())
                link.write("logon 1")
                self.logon_time = time.monotonic()
                # Any stored pre-logon samples predate the data stream.
                for c in self.channels:
                    c.last_data = None
                return True
            except (OSError, serial.SerialException) as exc:
                link.failed.set()
                self._physical_failure(link, str(exc))
                return False

    def _watchdog(self):
        while not self.exit_event.wait(0.2):
            with self.cv:
                if (self.link and self.logon_time is not None and self.fault is None and not self.shutdown_requested
                    and all(time.monotonic()-(c.last_data if c.last_data is not None else self.logon_time) >= STALE_SECONDS
                            for c in self.channels)):
                    self.fault = "stream_timeout"
                    self.status = "DISCONNECTED"
                    self.message("All three telemetry streams absent for 10 seconds; attempting stop and reconnect", "ERROR")
                    for c in self.channels:
                        self._schedule_stop(c, "error", "stream_timeout")
                    self.cv.notify_all()

    def _wait_for_stops(self, link):
        with self.cv:
            while any(c.stopping for c in self.channels) and self.link is link and not link.failed.is_set() and not self.exit_event.is_set():
                self.cv.wait(0.2)

    def _initialize(self, link):
        deadline = time.monotonic() + float(self.applied["serial_ready_delay_s"])
        while not link.ready.is_set():
            if link.failed.is_set() or self.exit_event.is_set() or self.shutdown_requested:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            link.ready.wait(min(remaining, 0.1))
        if not self._logon(link):
            return
        # Stop all hardware, concurrently (global wire pacing still applies).
        with self.cv:
            for c in self.channels:
                self._schedule_stop(c, "stopped", "initialization")
        self._wait_for_stops(link)
        for c in self.channels:
            with self.cv:
                if self.link is not link or self.fault or self.shutdown_requested:
                    return
                if c.unconfirmed:
                    continue
                epoch = c.epoch
            chem = self.config.battery(c.n)["chemistry"]
            with c.normal_lock:
                response = self._info(c, link, epoch, chem)
            with self.cv:
                if self.link is not link or self.fault or self.shutdown_requested:
                    return
                if response is None or response.get("bat_type") != chem:
                    self.message(f"Battery {c.n}: initialization chemistry response missing/mismatched ({chem}); session start will verify again", "WARNING")
                if not c.unconfirmed and not c.stopping:
                    c.initialized = True
        self._wait_for_stops(link)
        with self.cv:
            if self.fault or self.shutdown_requested:
                return
            for c in self.channels:
                if not c.unconfirmed and not c.stopping:
                    c.initialized = True
            self.status = "DEGRADED" if any(c.unconfirmed for c in self.channels) else "READY"
            self.message(f"port: {self.applied['port']} @ {self.applied['baudrate']} ({self.status.lower()})")
            self.cv.notify_all()

    def _disconnect(self, link, reason):
        # Stream-timeout stops have already been initiated by watchdog.
        if reason == "stream_timeout" and not link.failed.is_set():
            self._wait_for_stops(link)
        link.close()
        with self.cv:
            if self.link is not link:
                return
            self._flush_dump()
            self.dump_request = None
            self.pending.clear()
            self.link = None
            self.logon_time = None
            self.status = "DISCONNECTED"
            for c in self.channels:
                c.epoch += 1
                c.initialized = False
                c.unconfirmed = True
                c.stopping = False
                c.state = "UNKNOWN"
                c.error = "Stop unconfirmed; hardware may continue operating"
                s = c.session
                if s and not s.closed:
                    self._cancel_session(s, "error", reason)
                    s.finish("error", reason, "stop_unconfirmed=true")
            self.estop = False
            self.cv.notify_all()

    def _supervise(self):
        while not self.exit_event.is_set():
            with self.cv:
                if self.shutdown_requested:
                    self.cv.wait(0.2)
                    continue
                self.status = "RECONNECTING" if self.fault or self.status == "DISCONNECTED" else "CONNECTING"
                self.fault = None
            try:
                link = SerialConnection(self.applied["port"], self.applied["baudrate"], self._on_read, self._physical_failure)
            except (OSError, serial.SerialException, ValueError) as exc:
                with self.cv:
                    self.status = "DISCONNECTED"
                    self.fault = "serial_disconnect"
                self.message(f"Cannot open {self.applied['port']}: {exc}", "WARNING")
                self.exit_event.wait(float(self.applied["reconnect_interval_s"]))
                continue
            with self.cv:
                if self.shutdown_requested or self.exit_event.is_set():
                    link.close()
                    continue
                self.link = link
                self.status = "INITIALIZING"
                self.pending.clear()
                self.logon_time = None
                for c in self.channels:
                    c.initialized = False
                    c.unconfirmed = True
                    c.stopping = False
                    c.error = ""
                    c.state = "UNKNOWN"
                    c.info = {}
                    c.last_data = c.last_timestamp = None
                    c.current = c.voltage = c.pwm = None
            link.start()
            try:
                self._initialize(link)
                with self.cv:
                    while self.fault is None and not self.exit_event.is_set():
                        self.cv.wait(0.2)
                    reason = self.fault
                if reason:
                    self._disconnect(link, reason)
                else:
                    link.close()
            except Exception as exc:
                self.message(f"Connection supervisor failure: {exc}", "ERROR")
                self._disconnect(link, "serial_disconnect")
            if self.shutdown_requested:
                continue
            self.exit_event.wait(float(self.applied["reconnect_interval_s"]))

    def _cancel_session(self, s, kind, reason, note=""):
        if not s.cancelled:
            s.stop_phase, s.stop_cycle = s.phase, s.cycle
            s.cancelled = True
            s.status = "stopping"
            s.stop_kind, s.stop_reason, s.stop_note = kind, reason, note
            s.integrator.anchor = None
            if s.relax_deadline is not None and not s.log_error:
                try:
                    s.event("relaxation_end", "cancelled")
                except OSError:
                    s.log_error = True
            s.relax_deadline = None
            if not s.log_error:
                try:
                    s.event("stop_requested", reason)
                except OSError:
                    s.log_error = True
        elif kind == "error" and s.stop_kind != "error":
            s.stop_kind, s.stop_reason, s.stop_note = kind, reason, note

    def _schedule_stop(self, c, kind, reason, note=""):
        # Caller holds cv; cancellation is visible before a stop command is queued.
        if c.session and not c.session.closed:
            self._cancel_session(c.session, kind, reason, note)
        if c.stopping:
            return
        c.stopping = True
        c.epoch += 1
        epoch = c.epoch
        p = self.pending.pop(c.n, None)
        if p is not None and self.dump_request is p:
            self._flush_dump()
            self.dump_request = None
        link = self.link
        self.cv.notify_all()
        t = threading.Thread(target=self._stop_worker, args=(c, epoch, link),
                             name=f"stop-{c.n}", daemon=True)
        c.stop_thread = t
        t.start()

    def _stop_worker(self, c, epoch, link):
        try:
            confirmed = bool(self._query(c, link, epoch, f"setmode {c.n} -1", "stop", 4))
        except Exception as exc:
            self.message(f"Battery {c.n}: stop transaction failed: {exc}", "ERROR")
            confirmed = False
        with self.cv:
            if c.epoch != epoch or not c.stopping:
                return
            if confirmed and c.state != "INIT":
                confirmed = False
            c.stopping = False
            c.unconfirmed = not confirmed
            if confirmed:
                c.error = ""
                if self.status in ("READY", "DEGRADED"):
                    c.initialized = True
            else:
                c.error = "STOP_UNCONFIRMED — Arduino may still be operating"
                self.message(f"Battery {c.n}: {c.error}", "ERROR")
            s = c.session
            if s and not s.closed:
                if self.dump_session is s:
                    self._flush_dump()
                kind, reason, note = s.stop_kind, s.stop_reason, s.stop_note
                if not confirmed:
                    link_reason = self.fault if self.fault in ("serial_disconnect", "stream_timeout") else None
                    note = ";".join(filter(None, (note, f"original_reason={reason}", "stop_unconfirmed=true")))
                    kind, reason = "error", link_reason or "stop_unconfirmed"
                s.finish(kind or "stopped", reason or "user_stop", note)
            if self.estop and not any(ch.stopping for ch in self.channels):
                self.estop = False
            if self.status in ("READY", "DEGRADED"):
                self.status = "DEGRADED" if any(ch.unconfirmed for ch in self.channels) else "READY"
            self._maybe_shutdown()
            self.cv.notify_all()

    def _available(self, c):
        return (self.status in ("READY", "DEGRADED") and self.link is not None
                and not self.fault and c.initialized and not c.unconfirmed and not c.stopping
                and c.state in ("INIT", "CHARGE_RELAX", "DIS_RELAX")
                and not (c.session and not c.session.closed)
                and not self.shutdown_requested and not self.estop and not self.global_log_error)

    def start(self, n):
        self._channel_number(n)
        with self.cv:
            c = self.channels[n]
            if c.session and not c.session.closed:
                raise CommandError(f"bat {n} already running")
            if not self._available(c):
                raise CommandError(f"Battery {n} is not ready; confirm stop and connection first")
            try:
                s = Session(self.logs, n, self.config.battery(n))
            except (OSError, ValueError) as exc:
                raise CommandError(f"Cannot create session logs: {exc}") from exc
            # History remains on disk, not unbounded in-memory sample arrays.
            if c.session:
                c.session.points.clear()
                c.session.events.clear()
            c.session = s
            self.sessions[s.id] = s
            c.epoch += 1
            epoch = c.epoch
            link = self.link
            self.message(f"Battery {n}: started session {s.id}")
            threading.Thread(target=self._cycle, args=(c, s, link, epoch), name=f"cycle-{n}", daemon=True).start()
            return {"message": f"Battery {n} starting", "session_id": s.id}

    def start_all(self):
        outcomes = []
        for n in range(3):
            try:
                outcomes.append({"battery": n, **self.start(n)})
            except CommandError as exc:
                outcomes.append({"battery": n, "error": str(exc)})
        return {"outcomes": outcomes}

    def _valid_session(self, c, s, link, epoch):
        return self._normal_ok(c, epoch, link) and c.session is s and not s.cancelled and not s.closed

    def _fail_phase(self, c, s, reason, note=""):
        with self.cv:
            if not s.closed and not s.cancelled:
                if s.deadline is not None and time.monotonic() >= s.deadline:
                    reason = "phase_timeout"
                self._schedule_stop(c, "error", reason, note)

    def _phase(self, c, s, link, epoch, phase, k) -> bool:
        with self.cv:
            if not self._valid_session(c, s, link, epoch):
                return False
            s.begin_phase(phase, k)
            deadline = s.deadline
        with c.normal_lock:
            with self.cv:
                if not self._valid_session(c, s, link, epoch):
                    return False
                current = s.setpoint
            if self._query(c, link, epoch, f"setcur {c.n} {current}", "current", 3, deadline=deadline) is None:
                self._fail_phase(c, s, "current_ack_timeout")
                return False
            mode = 11 if phase == "discharge" else 1
            expected = "PRE_DIS" if mode == 11 else "CHARGE"
            if self._query(c, link, epoch, f"setmode {c.n} {mode}", "active", 3, expected, deadline) is None:
                self._fail_phase(c, s, "phase_start_timeout")
                return False
        with self.cv:
            while self._valid_session(c, s, link, epoch) and not s.phase_done:
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    self._schedule_stop(c, "error", "phase_timeout")
                    return False
                self.cv.wait(remaining)
            if not self._valid_session(c, s, link, epoch):
                return False
            while self._valid_session(c, s, link, epoch) and s.relax_deadline is not None:
                remaining = s.relax_deadline-time.monotonic()
                if remaining <= 0:
                    s.event("relaxation_end")
                    s.relax_deadline = None
                    # Stay in the relaxation phase until next phase procedure,
                    # allowing unexpected activation to remain detectable.
                    return True
                self.cv.wait(remaining)
            return False

    def _cycle(self, c, s, link, epoch):
        try:
            with c.normal_lock:
                chem = s.params["chemistry"]
                response = self._info(c, link, epoch, chem)
            if response is None:
                self._fail_phase(c, s, "chemistry_timeout")
                return
            if response.get("bat_type") != chem:
                self._fail_phase(c, s, "chemistry_mismatch", f"expected={chem};got={response.get('bat_type')}")
                return
            if not self._phase(c, s, link, epoch, "initial_charge", 0):
                return
            k, total = 1, s.params["num_cycles"]
            while total == 0 or k <= total:
                if not self._phase(c, s, link, epoch, "discharge", k):
                    return
                if not self._phase(c, s, link, epoch, "charge", k):
                    return
                k += 1
            with self.cv:
                if self._valid_session(c, s, link, epoch):
                    self._schedule_stop(c, "completed", "normal_completion")
        except Exception as exc:
            self.message(f"Battery {c.n}: session operation failed: {exc}", "ERROR")
            self._fail_phase(c, s, "internal_or_logging_failure")

    def stop(self, n):
        self._channel_number(n)
        with self.cv:
            c = self.channels[n]
            if c.session is None or c.session.closed:
                raise CommandError(f"Battery {n} has no active session (use Retry Stop if unconfirmed)")
            self._schedule_stop(c, "stopped", "user_stop")
            return {"message": f"Battery {n}: stop requested"}

    def stop_all(self):
        with self.cv:
            for c in self.channels:
                if c.session and not c.session.closed:
                    self._schedule_stop(c, "stopped", "user_stop")
            return {"message": "Stop requested for all active sessions"}

    def emergency(self):
        with self.cv:
            self.estop = True
            for c in self.channels:
                self._schedule_stop(c, "stopped", "emergency_stop")
            self.message("Emergency Stop requested for ALL three channels", "WARNING")
            return {"message": "Emergency Stop requested; check each channel's confirmation"}

    def retry_stop(self, n):
        self._channel_number(n)
        with self.cv:
            c = self.channels[n]
            if not c.unconfirmed or c.stopping:
                raise CommandError("Channel is not awaiting a stop retry")
            self._schedule_stop(c, "stopped", "retry_stop")
            return {"message": f"Battery {n}: retrying stop"}

    def update_battery(self, n, changes):
        self._channel_number(n)
        c = self.channels[n]
        # Serialize configuration writes with phase/current commands. The
        # session is rechecked under cv in case it finished during lock wait.
        with c.normal_lock:
            proposed = self.config.preview_battery(n, changes)
            with self.cv:
                s, link, epoch = c.session, self.link, c.epoch
                live = s is not None and not s.closed
                change_current = live and "normal_current_mA" in changes and proposed["normal_current_mA"] != s.setpoint
                if change_current and not self._valid_session(c, s, link, epoch):
                    raise CommandError("Cannot apply current while channel is stopping or disconnected")
                if not change_current:
                    # Includes retrying config persistence for a previously
                    # acknowledged setpoint. Other params only affect next run.
                    return {"config": self.config.save_battery(n, changes), "message": "Settings saved"}
            value = proposed["normal_current_mA"]
            if self._query(c, link, epoch, f"setcur {n} {value}", "current", 3) is None:
                self._fail_phase(c, s, "current_ack_timeout")
                raise CommandError("Live current was not confirmed; stop requested")
            with self.cv:
                s.setpoint = value
                try:
                    saved = self.config.save_battery(n, changes)
                except (OSError, ValueError) as exc:
                    raise CommandError(f"Hardware accepted current {value} mA but config save failed: {exc}; retry saving") from exc
                return {"config": saved, "message": "Live current acknowledged and settings saved"}

    def diagnostic(self, n):
        self._channel_number(n)
        c = self.channels[n]
        with c.normal_lock:
            with self.cv:
                if not c.initialized or c.unconfirmed:
                    raise CommandError("Channel not initialized")
                link, epoch = self.link, c.epoch
            reply = self._info(c, link, epoch)
            if reply is None:
                self.message(f"Battery {n}: diagnostic info timed out", "WARNING")
                raise CommandError("Diagnostic info timed out")
            return reply

    def request_shutdown(self):
        with self.cv:
            if not self.shutdown_requested:
                self.shutdown_requested = True
                self.status = "SHUTTING_DOWN"
                self.message("Shutdown requested; confirming stops on all hardware")
                for c in self.channels:
                    self._schedule_stop(c, "stopped", "shutdown")
            self._maybe_shutdown()
            return {"message": "Shutdown pending stop confirmations"}

    def _maybe_shutdown(self):
        if self.shutdown_requested and not any(c.stopping for c in self.channels):
            if not any(c.unconfirmed for c in self.channels):
                self.exit_event.set()
            else:
                self.message("Shutdown stops unconfirmed; Retry Stop or explicitly Force Exit. Arduino may continue operating.", "WARNING")

    def force_exit(self):
        with self.cv:
            if not self.shutdown_requested:
                raise CommandError("No shutdown pending")
            self.message("Force Exit: hardware stop may be unconfirmed", "WARNING")
            for c in self.channels:
                c.epoch += 1
                c.stopping = False
                if c.session and not c.session.closed:
                    if self.dump_session is c.session:
                        self._flush_dump()
                    self._cancel_session(c.session, "error", "stop_unconfirmed")
                    c.session.finish("error", "stop_unconfirmed", "force_exit=true")
            self.pending.clear()
            self.exit_event.set()
            self.cv.notify_all()
            return {"message": "Force exit accepted"}

    def snapshot(self):
        now = time.monotonic()
        with self.cv:
            channels = []
            config = self.config.public()
            for c in self.channels:
                age = now-c.last_data if c.last_data is not None else None
                baseline = self.logon_time
                stale = age >= STALE_SECONDS if age is not None else baseline is not None and now-baseline >= STALE_SECONDS
                channels.append(dict(batnum=c.n, state=c.state, voltage=c.voltage, current=c.current, pwm=c.pwm,
                    last_timestamp=c.last_timestamp, age=age, stale=stale, info=c.info.copy(),
                    ready=self._available(c), unconfirmed=c.unconfirmed, stopping=c.stopping, error=c.error,
                    defaults=config["batteries"][c.n], session=c.session.view(now) if c.session else None,
                    sessions=[dict(id=s.id, started=s.started, status=s.status, closed=s.closed)
                              for s in reversed(list(self.sessions.values())) if s.n == c.n]))
            return dict(status=self.status, port=self.applied["port"], baudrate=self.applied["baudrate"],
                        web_port=self.applied["web_port"], log_dir=self.logs.path.name,
                        estop=self.estop, shutdown=self.shutdown_requested, fault=self.fault,
                        global_log_error=self.global_log_error, channels=channels,
                        serial=self.logs.recent_raw(), history=self.logs.recent_history())

    def close(self):
        self.exit_event.set()
        with self.cv:
            link = self.link
            self.cv.notify_all()
        if link:
            link.close()
        with self.cv:
            self.link = None
            self.cv.notify_all()
        if self.supervisor and self.supervisor.is_alive():
            self.supervisor.join(timeout=2)
        if self.watchdog and self.watchdog.is_alive():
            self.watchdog.join(timeout=1)
        self.logs.close()
