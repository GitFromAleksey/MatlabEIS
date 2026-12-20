import time
import queue
import threading

from capacity_meter.state import Phase, Event


class MeterSession(threading.Thread):
    def __init__(self, batnum, config, controller, shared, logger):
        super().__init__(daemon=True)
        self.batnum = batnum
        self.config = config
        self.controller = controller
        self.shared = shared
        self.logger = logger
        self.bconfig = config.batteries[batnum]

        self.queue = queue.Queue()
        self.stop_requested = threading.Event()
        self.serial_disconnected = threading.Event()

        self.phase = Phase.IDLE
        self.started_at = time.time()
        self.ended_at = None
        self.kind = None
        self.error_reason = None

        self.integrated_mAh = 0.0
        self.integration_active = False
        self.integration_states = set()
        self._last_integration_time = None

        self.target_mAh = None

    # ---------- public ----------

    def post_event(self, evt):
        self.queue.put(evt)

    def request_stop(self):
        self.stop_requested.set()

    def mark_disconnected(self):
        self.serial_disconnected.set()

    def duration(self):
        end = self.ended_at if self.ended_at else time.time()
        return end - self.started_at

    # ---------- low-level helpers ----------

    def _wait_event(self, timeout):
        try:
            return self.queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def _log_tx(self, cmd):
        if self.logger:
            self.logger.log_serial("TX", self.batnum, cmd)

    def _send_setcur(self, mA):
        if self.serial_disconnected.is_set():
            return
        cmd = f"setcur {self.batnum} {int(round(mA))}"
        try:
            self.controller.send_command(cmd)
            self._log_tx(cmd)
        except IOError:
            self.serial_disconnected.set()

    def _send_setmode(self, mode):
        if self.serial_disconnected.is_set():
            return
        cmd = f"setmode {self.batnum} {mode}"
        try:
            self.controller.send_command(cmd)
            self._log_tx(cmd)
        except IOError:
            self.serial_disconnected.set()

    def _log_capacity(self, kind, capacity_mAh, note=""):
        if not self.logger:
            return
        row = self.logger.log_capacity(
            batnum=self.batnum,
            kind=kind,
            charge_mA=self.bconfig.charge_current_mA,
            discharge_mA=self.bconfig.discharge_current_mA,
            soc50_mA=self.bconfig.soc50_charge_current_mA,
            capacity_mAh=capacity_mAh,
            duration_s=self.duration(),
            note=note,
        )
        if row is not None:
            self.shared.add_history_row(self.logger.dir, row)

    def _set_phase(self, phase):
        self.phase = phase
        self.shared.add_event(f"bat {self.batnum}: phase -> {phase.value}")

    # ---------- integration ----------

    def _start_integration(self, states):
        self.integrated_mAh = 0.0
        self.integration_active = True
        self.integration_states = set(states)
        self._last_integration_time = time.time()

    def _stop_integration(self):
        self.integration_active = False

    def _integrate_stream(self, sdata):
        now = time.time()
        if not self.integration_active:
            return
        if sdata["state"] not in self.integration_states:
            self._last_integration_time = now
            return
        if self._last_integration_time is None:
            self._last_integration_time = now
            return
        dt = now - self._last_integration_time
        if dt > 0:
            current_mA = abs(sdata["current_A"]) * 1000.0
            self.integrated_mAh += current_mA * dt / 3600.0
        self._last_integration_time = now

    # ---------- waits ----------

    def _wait_for_changestate(self, target_new, timeout):
        """Wait for ChangeState notification whose new == target_new.
        Returns 'ok' | 'stopped' | 'disconnected' | 'timeout'.
        Ignores stream events (still consumed from queue).
        """
        deadline = time.time() + timeout
        while True:
            if self.stop_requested.is_set():
                return "stopped"
            if self.serial_disconnected.is_set():
                return "disconnected"
            remaining = deadline - time.time()
            if remaining <= 0:
                return "timeout"
            evt = self._wait_event(min(0.5, remaining))
            if evt is None:
                continue
            if evt.type == "changestate" and evt.data.get("new") == target_new:
                return "ok"

    def _wait_for_changestate_with_integration(self, target_new, timeout):
        deadline = time.time() + timeout
        while True:
            if self.stop_requested.is_set():
                return "stopped"
            if self.serial_disconnected.is_set():
                return "disconnected"
            remaining = deadline - time.time()
            if remaining <= 0:
                return "timeout"
            evt = self._wait_event(min(0.5, remaining))
            if evt is None:
                continue
            if evt.type == "stream":
                self._integrate_stream(evt.data)
            elif evt.type == "changestate" and evt.data.get("new") == target_new:
                return "ok"

    def _wait_passive(self, duration):
        """Passive wait; consumes events from queue but ignores them."""
        deadline = time.time() + duration
        while True:
            if self.stop_requested.is_set():
                return "stopped"
            if self.serial_disconnected.is_set():
                return "disconnected"
            remaining = deadline - time.time()
            if remaining <= 0:
                return "ok"
            self._wait_event(min(0.5, remaining))

    def _wait_soc50(self, target_mAh, timeout):
        """Wait for target reached or CHARGE_RELAX.
        Returns (result, stop_reason). result in 'ok'|'stopped'|'disconnected'|'timeout'.
        """
        deadline = time.time() + timeout
        while True:
            if self.stop_requested.is_set():
                return "stopped", None
            if self.serial_disconnected.is_set():
                return "disconnected", None
            remaining = deadline - time.time()
            if remaining <= 0:
                return "timeout", None
            evt = self._wait_event(min(0.5, remaining))
            if evt is None:
                continue
            if evt.type == "stream":
                self._integrate_stream(evt.data)
                if self.integrated_mAh >= target_mAh:
                    return "ok", "forced"
            elif evt.type == "changestate":
                if evt.data.get("new") == "CHARGE_RELAX":
                    return "ok", "relax"

    # ---------- closing sequence ----------

    def _close_sequence(self, kind, send_setmode=True):
        self.kind = kind
        self._set_phase(Phase.CLOSING)
        if send_setmode:
            self._send_setmode(-1)
        # Wait for NONE -> INIT.  Ignore stream events.
        self._wait_for_changestate("INIT", self.config.timeout_charge_s)
        self.ended_at = time.time()
        self.phase = Phase.IDLE
        self._stop_integration()

    def _handle_stop(self, phase_name):
        self._log_capacity("stopped", self.integrated_mAh, note=f"phase={phase_name}")
        self._close_sequence(kind="stopped")

    def _handle_error(self, reason, phase_name, send_setmode=True):
        self.kind = "error"
        self.error_reason = reason
        self.shared.add_event(
            f"bat {self.batnum}: error in {phase_name} ({reason})", level="error"
        )
        self._log_capacity("error", self.integrated_mAh, note=f"reason={reason}")
        self._close_sequence(kind="error", send_setmode=send_setmode)

    # ---------- main flow ----------

    def _run_session(self):
        # 1) charge
        self._set_phase(Phase.CHARGE)
        if self.stop_requested.is_set():
            self._handle_stop("charge")
            return
        self._send_setcur(self.bconfig.charge_current_mA)
        self._send_setmode(1)

        result = self._wait_for_changestate(
            "CHARGE_RELAX", self.config.timeout_charge_s
        )
        if result == "stopped":
            self._handle_stop("charge")
            return
        if result == "disconnected":
            self._handle_error("serial_disconnect", "charge", send_setmode=False)
            return
        if result == "timeout":
            self._handle_error("timeout", "charge")
            return

        # 2) relax after charge (passive)
        self._set_phase(Phase.RELAX_AFTER_CHARGE)
        result = self._wait_passive(self.config.relax_after_charge_s)
        if result == "stopped":
            self._handle_stop("relax_after_charge")
            return
        if result == "disconnected":
            self._handle_error("serial_disconnect", "relax_after_charge", send_setmode=False)
            return

        # 3) discharge
        self._set_phase(Phase.DISCHARGE)
        self._send_setcur(self.bconfig.discharge_current_mA)
        self._send_setmode(11)
        self._start_integration({"PRE_DIS", "DISCHARGE"})

        result = self._wait_for_changestate_with_integration(
            "DIS_RELAX", self.config.timeout_discharge_s
        )
        self._stop_integration()

        if result == "stopped":
            self._handle_stop("discharge")
            return
        if result == "disconnected":
            self._handle_error("serial_disconnect", "discharge", send_setmode=False)
            return
        if result == "timeout":
            self._handle_error("timeout", "discharge")
            return

        measured_capacity = self.integrated_mAh
        self.shared.add_event(
            f"bat {self.batnum}: discharge done, capacity={measured_capacity:.3f} mAh"
        )

        # 4) relax after discharge (passive)
        self._set_phase(Phase.RELAX_AFTER_DISCHARGE)
        result = self._wait_passive(self.config.relax_after_discharge_s)
        if result == "stopped":
            self._handle_stop("relax_after_discharge")
            return
        if result == "disconnected":
            self._handle_error("serial_disconnect", "relax_after_discharge", send_setmode=False)
            return

        # write "measure" row
        self._log_capacity("measure", measured_capacity, note="")

        # 5) soc50 charge
        target_mAh = 0.5 * measured_capacity
        self.target_mAh = target_mAh
        self._set_phase(Phase.SOC50)
        self._send_setcur(self.bconfig.soc50_charge_current_mA)
        self._send_setmode(1)
        self._start_integration({"CHARGE"})

        result, stop_reason = self._wait_soc50(
            target_mAh, self.config.timeout_charge_s
        )
        self._stop_integration()

        if result == "stopped":
            self._handle_stop("soc50")
            return
        if result == "disconnected":
            self._handle_error("serial_disconnect", "soc50", send_setmode=False)
            return
        if result == "timeout":
            self._handle_error("timeout", "soc50")
            return

        note = (
            f"current_mA={self.bconfig.soc50_charge_current_mA};"
            f"target_mAh={target_mAh:.3f};stopped={stop_reason}"
        )
        self._log_capacity("soc50_charge", self.integrated_mAh, note=note)

        if stop_reason == "relax":
            self.shared.add_event(
                f"bat {self.batnum}: soc50 ended by CHARGE_RELAX before target",
                level="warning",
            )

        # 6) close
        self._close_sequence(kind="soc50_charge")

    def run(self):
        try:
            self._run_session()
        except Exception as e:
            self.kind = self.kind or "error"
            self.error_reason = "other"
            try:
                self._log_capacity(
                    "error", self.integrated_mAh,
                    note=f"reason=other;detail={e}"
                )
            except Exception:
                pass
            self.shared.add_event(
                f"bat {self.batnum}: unexpected error: {e}", level="error"
            )
        finally:
            self.ended_at = time.time()
            self.phase = Phase.IDLE
            self._stop_integration()
            if self.logger:
                try:
                    self.logger.close()
                except Exception:
                    pass
            self.shared._on_session_end(self)