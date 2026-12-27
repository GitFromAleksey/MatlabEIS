from __future__ import annotations

from dataclasses import dataclass, field
import math
import re

STATES = {"NONE", "INIT", "CHARGE", "PRE_DIS", "CHARGE_RELAX", "DIS_RELAX"}
ACTIVE = {"CHARGE", "PRE_DIS"}
_BATT = re.compile(r"BattNum:\s*([0-2])\s*;")
_LOWER = re.compile(r"\bbat_num\s*:\s*([0-2])\b")
_COMMAND = re.compile(r"\b(?:setmode|setcur|setchem|info)\s+([0-2])\b")
_CUR = re.compile(r"bat_num\s*:\s*([0-2])\s*;\s*bat_current\s*:\s*([^;\s]+?)\s*A(?:\s|;|$)")


@dataclass
class Record:
    kind: str
    batnum: int | None = None
    values: dict = field(default_factory=dict)


def identify(raw: str) -> int | None:
    for pattern in (_BATT, _LOWER, _COMMAND):
        match = pattern.search(raw)
        if match:
            return int(match.group(1))
    return None


def finite(s: str) -> float:
    v = float(s)
    if not math.isfinite(v):
        raise ValueError("nonfinite")
    return v


def parse_line(raw: str) -> Record:
    b = _BATT.search(raw)
    if b:
        n = int(b.group(1))
        fields = {}
        for field in raw[b.start():].split(";"):
            if ":" in field:
                key, value = field.split(":", 1)
                fields[key.strip()] = value.strip()
        try:
            if "ChangeState" in fields:
                source, target = fields["ChangeState"].split("->", 1)
                if not source.strip() or not target.strip():
                    raise ValueError
                return Record("state", n, {"source": source.strip(), "state": target.strip()})
            return Record("telemetry", n, {
                "current": finite(fields["Current"]), "voltage": finite(fields["Voltage"]),
                "pwm": int(fields["pwm"]), "state": fields["BattState"],
            })
        except (KeyError, ValueError, OverflowError):
            return Record("raw", n)
    match = _CUR.search(raw)
    if match:
        try:
            return Record("current_ack", int(match[1]), {"current": finite(match[2])})
        except ValueError:
            return Record("raw", int(match[1]))
    return Record("raw", identify(raw))


def parse_dump(lines: list[str]) -> Record:
    content = "\n".join(lines)
    body = content[content.find("{")+1:content.rfind("}")]
    values = {}
    for field in re.split(r",|\n", body):
        if ":" not in field:
            continue
        key, value = field.split(":", 1)
        key, value = key.strip(), value.strip()
        if key in ("bat_num", "pwm", "pwm_max", "routine_millis", "relax_mesure", "cycles_before_mesure"):
            try:
                values[key] = int(value)
            except ValueError:
                continue
        elif key in ("voltage", "current", "max_lim_voltage", "min_lim_voltage",
                     "cycle_max_voltage", "cycle_min_voltage", "cycle_charge_current", "cycle_discharge_current"):
            try:
                values[key] = finite(value)
            except ValueError:
                continue
        else:
            values[key] = value
    n = values.get("bat_num")
    return Record("info", n if n in (0, 1, 2) else None, values)


class Framer:
    """Incremental CR/LF framing; readiness also recognizes an unterminated prompt."""
    def __init__(self):
        self.buf = bytearray()
        self.last_delim = False

    def feed(self, data: bytes) -> list[str]:
        result = []
        for byte in data:
            if byte in (10, 13):
                if self.buf or not self.last_delim:
                    result.append(self.buf.decode("utf-8", "replace"))
                self.buf.clear()
                self.last_delim = True
            else:
                self.buf.append(byte)
                self.last_delim = False
                if len(self.buf) >= 65536:  # bounded malformed-line recovery
                    result.append(self.buf.decode("utf-8", "replace"))
                    self.buf.clear()
        return result

    def ready(self) -> bool:
        return bytes(self.buf).lstrip().startswith(b">") or b"MCU CLI Ready" in self.buf

    def drain(self) -> str | None:
        if not self.buf:
            return None
        raw = self.buf.decode("utf-8", "replace")
        self.buf.clear()
        return raw
