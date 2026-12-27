from __future__ import annotations

import csv
import math
from pathlib import Path
from tempfile import SpooledTemporaryFile
import zipfile

FIELDS = ("voltage_V", "current_A", "net_energy_Wh", "net_capacity_mAh")


def rows(path):
    # A writer flushes whole CSV rows. A read racing a partial final row
    # skips incomplete rows rather than inventing values.
    with Path(path).open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter=";"):
            if None not in row and None not in row.values():
                yield row


def num(value):
    if value is None or value == "":
        return None
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def point_row(row, index):
    t = num(row.get("elapsed_s"))
    if t is None:
        return None
    return {"elapsed_s": t, "timestamp": row.get("timestamp", ""),
            "seq": index, **{key: num(row.get(key)) for key in FIELDS}}


class Bucket:
    def __init__(self):
        self.first = None
        self.last = None
        self.min = None
        self.max = None

    def add(self, x, y):
        if y is None:
            return
        p = (x, y)
        if self.first is None:
            self.first = p
        self.last = p
        if self.min is None or y < self.min[1]:
            self.min = p
        if self.max is None or y > self.max[1]:
            self.max = p

    def emit(self):
        return sorted({v for v in (self.first, self.min, self.max, self.last) if v is not None})


def plot(session, start: float | None, end: float | None, window: float | None, cached=None):
    # Read the stable session identity and current elapsed time under the
    # service lock before calling here. File reading stays off the lock.
    duration = session.elapsed()
    hi = max(0., min(duration, end)) if end is not None else duration
    lo = max(0., start) if start is not None else max(0., hi-window) if window else 0.
    lo = min(lo, hi)
    span = max(0.001, hi-lo)
    # Max 500 buckets × 4 representatives = 2000 per chart.
    buckets = {field: [Bucket() for _ in range(500)] for field in FIELDS}
    latest_seq = 0
    path = session.logs.path / "measurements.csv"
    points = cached if cached is not None else (point_row(row, index) for index, row in enumerate(rows(path), 1))
    for p in points:
        if p is None:
            continue
        t = p["elapsed_s"]
        latest_seq = p["seq"]
        if t < lo or t > hi+0.001:
            continue
        i = min(499, int(max(0., t-lo)/span*500))
        for field in FIELDS:
            buckets[field][i].add(t, p[field])
    series = {}
    for field, bs in buckets.items():
        series[field] = [{"x": x, "y": y} for b in bs for x, y in b.emit()]
    # Preserve boundary markers and relaxation spans even if point data
    # have been downsampled. For dense timelines, cap display annotations.
    markers, relax = [], []
    open_relax = None
    event_seq = 0
    for event_seq, event in enumerate(rows(session.logs.path / "events.csv"), 1):
        t = num(event.get("elapsed_s"))
        if t is None:
            continue
        kind = event.get("event")
        if kind == "relaxation_start":
            open_relax = (t, event.get("phase"))
        elif kind in ("relaxation_end", "session_end") and open_relax:
            a, phase = open_relax
            if t >= lo and a <= hi:
                relax.append({"from": max(a, lo), "to": min(t, hi), "phase": phase})
            open_relax = None
        if lo <= t <= hi and kind in ("phase_requested", "phase_confirmed", "phase_complete", "cycle_complete", "state_transition"):
            markers.append({"x": t, "event": kind, "phase": event.get("phase"), "cycle": event.get("cycle"), "detail": event.get("detail")})
        # Deterministic reduction for extremely long, dense records.
        if len(markers) > 2000:
            markers = markers[::2]
        if len(relax) > 1000:
            relax = relax[::2]
    if open_relax and open_relax[0] <= hi:
        relax.append({"from": max(open_relax[0], lo), "to": hi, "phase": open_relax[1], "open": True})
    return {"session_id": session.id, "start": lo, "end": hi, "duration": duration,
            "series": series, "markers": markers, "relaxations": relax, "point_seq": latest_seq, "event_seq": event_seq}


def cycle_rows(session, before: int | None = None, limit=200):
    from collections import deque
    data = deque(maxlen=limit)
    initial = None
    total = 0
    for row in rows(session.logs.path / "capacity.csv"):
        if row["kind"] == "initial_charge":
            initial = row
        if row["kind"] == "cycle_summary":
            total += 1
            if before is None or int(row["cycle"]) < before:
                data.append(row)
    return {"initial": initial, "total": total, "cycles": list(reversed(data))}


def zip_session(session):
    temp = SpooledTemporaryFile(max_size=4*1024*1024, mode="w+b")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        # Explicit allowlist: config.json and its credential-bearing backup
        # are never reachable from a download route.
        for name in ("serial.csv", "capacity.csv", "measurements.csv", "events.csv", "session_config.json"):
            path = session.logs.path / name
            if path.is_file():
                archive.write(path, arcname=f"{session.id}/{name}")
    temp.seek(0)
    return temp
