from dataclasses import dataclass
from typing import Dict, Optional, Tuple, Union


@dataclass(frozen=True)
class StreamSample:
    batnum: int
    current_a: float
    voltage_v: float
    pwm: int
    batt_state: str
    timestamp: float


@dataclass(frozen=True)
class StateChangeEvent:
    batnum: int
    from_state: str
    to_state: str
    timestamp: float


@dataclass(frozen=True)
class SetCurAck:
    batnum: int
    raw_value: str


@dataclass(frozen=True)
class InfoLine:
    key: str
    value: str


ParsedPacket = Union[StreamSample, StateChangeEvent, SetCurAck, InfoLine]


def strip_prompt(line: str) -> str:
    """Снимает ведущие '>' и пробельные символы."""
    return line.lstrip("> \t\r\n").rstrip("\r\n")


def _parse_semicolon_fields(clean_line: str) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    for part in clean_line.split(";"):
        part = part.strip()
        if not part or ":" not in part:
            continue
        k, v = part.split(":", 1)
        fields[k.strip()] = v.strip()
    return fields


def parse_line(raw_line: str, timestamp: float) -> Optional[ParsedPacket]:
    clean = strip_prompt(raw_line)
    if not clean:
        return None

    # 1. Строка потока или уведомление ChangeState
    if clean.startswith("BattNum:") and ";" in clean:
        fields = _parse_semicolon_fields(clean)
        try:
            batnum = int(fields["BattNum"])
        except (KeyError, ValueError):
            return None

        if "ChangeState" in fields:
            change_raw = fields["ChangeState"]
            if "->" in change_raw:
                from_st, to_st = change_raw.split("->", 1)
                return StateChangeEvent(
                    batnum=batnum,
                    from_state=from_st.strip(),
                    to_state=to_st.strip(),
                    timestamp=timestamp,
                )
            return None

        try:
            return StreamSample(
                batnum=batnum,
                current_a=float(fields["Current"]),
                voltage_v=float(fields["Voltage"]),
                pwm=int(fields["pwm"]),
                batt_state=fields["BattState"],
                timestamp=timestamp,
            )
        except (KeyError, ValueError):
            return None

    # 2. Ответ на setcur: bat_num:0, bat_conn:1.00mA
    if clean.startswith("bat_num:"):
        parts = [p.strip() for p in clean.split(",")]
        batnum = None
        conn_val = ""
        for p in parts:
            if p.startswith("bat_num:"):
                try:
                    batnum = int(p.split(":", 1)[1].strip())
                except ValueError:
                    return None
            elif p.startswith("bat_conn:"):
                conn_val = p.split(":", 1)[1].strip()
        if batnum is not None:
            return SetCurAck(batnum=batnum, raw_value=conn_val)
        return None

    # 3. Строка многострочного ответа info: key:<tab><tab>value
    if ":" in clean and ";" not in clean and "," not in clean:
        key, val = clean.split(":", 1)
        key = key.strip()
        val = val.strip()
        if key and val:
            return InfoLine(key=key, value=val)

    return None


def extract_batnum_hint(raw_line: str) -> Optional[int]:
    """Быстрое извлечение номера батареи из сырой строки для CSV-лога."""
    clean = strip_prompt(raw_line)
    if clean.startswith("BattNum:"):
        rest = clean[len("BattNum:") :]
        num_part = rest.split(";", 1)[0].strip()
        if num_part.isdigit():
            return int(num_part)
    elif clean.startswith("bat_num:"):
        rest = clean[len("bat_num:") :]
        num_part = rest.split(",", 1)[0].strip()
        if num_part.isdigit():
            return int(num_part)
    return None
