import queue
import threading
import time
from typing import Dict, Optional, Set

from .config import BatteryConfig
from .controller import BatteryController
from .logger import CsvLogger
from .protocol import ParsedPacket, StateChangeEvent, StreamSample
from .transport import SerialTransport

CHARGE_ACTIVE_STATES: Set[str] = {"CHARGE"}
DISCHARGE_ACTIVE_STATES: Set[str] = {"PRE_DIS", "DISCHARGE"}

# Переходы, являющиеся ожидаемым эхом наших собственных команд setmode
COMMAND_ECHO_TRANSITIONS = {
    ("INIT", "CHARGE"),
    ("NONE", "CHARGE"),
    ("CHARGE", "PRE_DIS"),
    ("INIT", "PRE_DIS"),
    ("NONE", "PRE_DIS"),
    ("PRE_DIS", "NONE"),
    ("DISCHARGE", "NONE"),
    ("CHARGE", "NONE"),
    ("NONE", "INIT"),
}


class BatteryMeterWorker:
    """Управление циклом «заряд -> разряд -> кулонометрия» для одной батареи."""

    def __init__(
        self,
        cfg: BatteryConfig,
        controller: BatteryController,
        transport: SerialTransport,
        logger: CsvLogger,
    ) -> None:
        self._cfg = cfg
        self._ctrl = controller
        self._transport = transport
        self._logger = logger

        self._events: "queue.Queue[ParsedPacket]" = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._status_lock = threading.Lock()
        self._phase: str = "IDLE"
        self._last_state: str = "UNKNOWN"
        self._last_voltage: float = 0.0
        self._last_current: float = 0.0
        self._capacity_mah: float = 0.0
        self._completed: bool = False

    @property
    def batnum(self) -> int:
        return self._cfg.batnum

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def is_completed(self) -> bool:
        with self._status_lock:
            return self._completed

    def get_status_summary(self) -> str:
        with self._status_lock:
            return (
                f"Bat {self.batnum}: phase={self._phase}, state={self._last_state}, "
                f"U={self._last_voltage:.2f}V, I={self._last_current:.2f}A, "
                f"Q={self._capacity_mah:.2f}mAh"
            )

    def start(self) -> bool:
        if self.is_running():
            self._logger.info(f"[Bat {self.batnum}] Измерение уже выполняется.")
            return False
        if self.is_completed():
            self._logger.info(
                f"[Bat {self.batnum}] Измерение уже завершено в этом сеансе (циклирование отключено)."
            )
            return False

        self._stop_event.clear()
        while not self._events.empty():
            try:
                self._events.get_nowait()
            except queue.Empty:
                break

        self._transport.subscribe(self._on_packet)
        self._thread = threading.Thread(
            target=self._run, name=f"BatteryWorker-{self.batnum}", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _on_packet(self, packet: ParsedPacket) -> None:
        if isinstance(packet, (StreamSample, StateChangeEvent)):
            if packet.batnum == self.batnum:
                self._events.put(packet)

    def _set_phase(self, phase: str) -> None:
        with self._status_lock:
            self._phase = phase

    def _is_natural_phase_end(
        self,
        ev: StateChangeEvent,
        active_states: Set[str],
        last_cmd_ts: float,
    ) -> bool:
        # Целевое состояние всё ещё внутри активного набора — фаза продолжается
        if ev.to_state in active_states:
            return False

        # Игнорируем известные эхо-переходы от наших команд setmode
        if (ev.from_state, ev.to_state) in COMMAND_ECHO_TRANSITIONS:
            return False

        # Защитная проверка на неизвестные имена состояний:
        # считаем завершением переход из активного набора спустя > 1 с после команды
        if (ev.timestamp - last_cmd_ts) <= 1.0:
            return False

        return True

    def _run(self) -> None:
        n = self.batnum
        try:
            # --- ФАЗА 1: ПОЛНЫЙ ЗАРЯД ---
            self._set_phase("CHARGING")
            self._logger.info(
                f"[Bat {n}] Старт заряда: ток {self._cfg.charge_current_mA} мА"
            )
            self._ctrl.setcur(n, self._cfg.charge_current_mA)
            self._ctrl.setmode(n, BatteryController.MODE_CHARGE)
            last_cmd_ts = time.monotonic()

            while not self._stop_event.is_set():
                try:
                    pkt = self._events.get(timeout=0.5)
                except queue.Empty:
                    continue

                if isinstance(pkt, StreamSample):
                    with self._status_lock:
                        self._last_state = pkt.batt_state
                        self._last_voltage = pkt.voltage_v
                        self._last_current = pkt.current_a

                elif isinstance(pkt, StateChangeEvent):
                    with self._status_lock:
                        self._last_state = pkt.to_state
                    self._logger.info(
                        f"[Bat {n}] ChangeState (заряд): {pkt.from_state} -> {pkt.to_state}"
                    )
                    if self._is_natural_phase_end(pkt, CHARGE_ACTIVE_STATES, last_cmd_ts):
                        self._logger.info(f"[Bat {n}] Заряд завершён ({pkt.to_state}).")
                        break

            if self._stop_event.is_set():
                return

            # --- ФАЗА 2: РАЗРЯД И КУЛОНОМЕТРИЯ ---
            self._set_phase("DISCHARGING")
            with self._status_lock:
                self._capacity_mah = 0.0

            self._logger.info(
                f"[Bat {n}] Старт разряда: ток {self._cfg.discharge_current_mA} мА"
            )
            self._ctrl.setcur(n, self._cfg.discharge_current_mA)
            self._ctrl.setmode(n, BatteryController.MODE_DISCHARGE)
            last_cmd_ts = time.monotonic()
            prev_sample_ts: Optional[float] = None

            while not self._stop_event.is_set():
                try:
                    pkt = self._events.get(timeout=0.5)
                except queue.Empty:
                    continue

                if isinstance(pkt, StreamSample):
                    if prev_sample_ts is not None:
                        dt_s = pkt.timestamp - prev_sample_ts
                        if dt_s > 0 and pkt.batt_state in DISCHARGE_ACTIVE_STATES:
                            delta_mah = abs(pkt.current_a) * 1000.0 * dt_s / 3600.0
                            with self._status_lock:
                                self._capacity_mah += delta_mah

                    prev_sample_ts = pkt.timestamp
                    with self._status_lock:
                        self._last_state = pkt.batt_state
                        self._last_voltage = pkt.voltage_v
                        self._last_current = pkt.current_a

                elif isinstance(pkt, StateChangeEvent):
                    with self._status_lock:
                        self._last_state = pkt.to_state
                    self._logger.info(
                        f"[Bat {n}] ChangeState (разряд): {pkt.from_state} -> {pkt.to_state}"
                    )
                    if self._is_natural_phase_end(pkt, DISCHARGE_ACTIVE_STATES, last_cmd_ts):
                        self._logger.info(f"[Bat {n}] Разряд завершён ({pkt.to_state}).")
                        break

            if self._stop_event.is_set():
                return

            # --- ФАЗА 3: ЗАПИСЬ РЕЗУЛЬТАТА ---
            with self._status_lock:
                final_cap = self._capacity_mah
                self._completed = True

            self._logger.log_capacity(
                batnum=n,
                charge_current_mA=self._cfg.charge_current_mA,
                discharge_current_mA=self._cfg.discharge_current_mA,
                capacity_mAh=final_cap,
            )
            self._logger.info(
                f"[Bat {n}] Измерение завершено! Измеренная ёмкость: {final_cap:.2f} мА·ч"
            )
            self._set_phase("DONE")

        finally:
            self._transport.unsubscribe(self._on_packet)
            if not self._stop_event.is_set():
                try:
                    self._ctrl.setmode(n, BatteryController.MODE_NONE)
                except Exception:
                    pass
                self._set_phase("DONE" if self.is_completed() else "STOPPED")


class MeasurementManager:
    """Координатор независимых измерений для набора батарей."""

    def __init__(
        self,
        batteries: Dict[int, BatteryConfig],
        controller: BatteryController,
        transport: SerialTransport,
        logger: CsvLogger,
    ) -> None:
        self._workers: Dict[int, BatteryMeterWorker] = {
            batnum: BatteryMeterWorker(cfg, controller, transport, logger)
            for batnum, cfg in batteries.items()
        }
        self._ctrl = controller
        self._logger = logger

    def start_battery(self, batnum: int) -> None:
        worker = self._workers.get(batnum)
        if not worker:
            self._logger.info(f"Батарея {batnum} не настроена в конфигурации.")
            return
        worker.start()

    def print_status(self) -> None:
        for batnum in sorted(self._workers):
            print("  " + self._workers[batnum].get_status_summary(), flush=True)

    def shutdown(self) -> None:
        """Безопасная остановка всех потоков и перевод контроллера в исходное состояние."""
        for worker in self._workers.values():
            worker.stop()

        for batnum in sorted(self._workers):
            try:
                self._ctrl.setmode(batnum, BatteryController.MODE_NONE)
            except Exception:
                pass
            try:
                self._ctrl.conn(batnum, False)
            except Exception:
                pass
            try:
                self._ctrl.logon(False)
            except Exception:
                pass