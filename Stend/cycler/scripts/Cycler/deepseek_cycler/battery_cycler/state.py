from __future__ import annotations
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import List, Optional
from .protocol import StreamRecord


@dataclass
class ChartPoint:
    timestamp: float
    voltage: float
    current: float
    pwm: int
    state: str
    capacity_mAh: Optional[float] = None


class PointBuffer:
    def __init__(self, maxlen: int = 200000):
        self._lock = threading.Lock()
        self._points: deque = deque(maxlen=maxlen)

    def add(self, p: ChartPoint) -> None:
        with self._lock:
            self._points.append(p)

    def snapshot(self) -> List[ChartPoint]:
        with self._lock:
            return list(self._points)

    def snapshot_since(self, ts: float) -> List[ChartPoint]:
        with self._lock:
            return [p for p in self._points if p.timestamp >= ts]


class SessionStatus:
    IDLE = "idle"
    RUNNING = "running"
    STOPPED = "stopped"
    ERROR = "error"


class Phase:
    IDLE = "idle"
    CHARGE = "charge"
    RELAX = "relax"
    DISCHARGE = "discharge"
    END = "end"


@dataclass
class BatteryState:
    batnum: int
    last_record: Optional[StreamRecord] = None
    last_state: Optional[str] = None
    last_timestamp: float = 0.0

    def update(self, rec: StreamRecord) -> None:
        self.last_record = rec
        self.last_state = rec.state
        self.last_timestamp = time.time()