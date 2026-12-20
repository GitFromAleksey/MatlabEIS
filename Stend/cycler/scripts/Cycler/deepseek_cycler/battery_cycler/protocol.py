from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class StreamRecord:
    batnum: int
    current: float
    voltage: float
    pwm: int
    state: str


@dataclass
class StateChange:
    batnum: int
    from_state: str
    to_state: str
    raw: str


_BN_RE = re.compile(r"BattNum:(\d+)")
_CHANGE_RE = re.compile(r"ChangeState:([A-Z_]+)->([A-Z_]+)")
_SETCUR_BN_RE = re.compile(r"bat_num:(\d+)")


def strip_prompt(line: str) -> str:
    """Strip leading '>' (possibly several) and whitespace."""
    s = line.lstrip()
    while s.startswith(">"):
        s = s[1:].lstrip()
    return s


def parse_stream_line(line: str) -> Optional[StreamRecord]:
    if ";" not in line or "ChangeState:" in line:
        return None
    parts = [p.strip() for p in line.split(";") if p.strip()]
    fields: dict = {}
    for p in parts:
        if ":" in p:
            k, v = p.split(":", 1)
            fields[k.strip()] = v.strip()
    if "BattNum" not in fields or "BattState" not in fields:
        return None
    try:
        return StreamRecord(
            batnum=int(fields["BattNum"]),
            current=float(fields.get("Current", 0.0)),
            voltage=float(fields.get("Voltage", 0.0)),
            pwm=int(fields.get("pwm", 0)),
            state=fields["BattState"],
        )
    except (ValueError, KeyError):
        return None


def parse_state_change(line: str) -> Optional[StateChange]:
    if "ChangeState:" not in line:
        return None
    mbn = _BN_RE.search(line)
    mch = _CHANGE_RE.search(line)
    if not mbn or not mch:
        return None
    try:
        return StateChange(
            batnum=int(mbn.group(1)),
            from_state=mch.group(1),
            to_state=mch.group(2),
            raw=line,
        )
    except ValueError:
        return None


def parse_setcur_reply(line: str) -> Optional[int]:
    """Return batnum if line is a setcur reply, else None."""
    if not line.lower().startswith("bat_num:"):
        return None
    m = _SETCUR_BN_RE.search(line)
    return int(m.group(1)) if m else -1  # -1 = unknown batnum but setcur reply