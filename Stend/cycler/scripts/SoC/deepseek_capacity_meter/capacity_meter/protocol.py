def strip_prompt(line: str) -> str:
    s = line.lstrip()
    if s.startswith(">"):
        s = s[1:].lstrip()
    return s


def parse_stream_line(line: str):
    """Parse 'BattNum:0;Current:0.99;Voltage:3.49;pwm:29;BattState:CHARGE;'"""
    s = strip_prompt(line)
    if not s.startswith("BattNum:"):
        return None
    if "ChangeState:" in s:
        return None
    if ";" not in s:
        return None
    parts = s.split(";")
    d = {}
    for p in parts:
        if ":" in p:
            k, v = p.split(":", 1)
            d[k.strip()] = v.strip()
    try:
        return {
            "batnum": int(d["BattNum"]),
            "current_A": float(d["Current"]),
            "voltage_V": float(d["Voltage"]),
            "pwm": int(float(d["pwm"])),
            "state": d["BattState"],
        }
    except (KeyError, ValueError):
        return None


def parse_changestate(line: str):
    """Parse 'BattNum:0;ChangeState:CHARGE->CHARGE_RELAX;'"""
    s = strip_prompt(line)
    if "ChangeState:" not in s:
        return None
    if ";" not in s:
        return None
    parts = s.split(";")
    batnum = None
    cs = None
    for p in parts:
        if p.startswith("BattNum:"):
            try:
                batnum = int(p.split(":", 1)[1].strip())
            except ValueError:
                return None
        elif p.startswith("ChangeState:"):
            cs = p.split(":", 1)[1].strip()
    if batnum is None or cs is None:
        return None
    if "->" not in cs:
        return None
    old, new = cs.split("->", 1)
    return {"batnum": batnum, "old": old.strip(), "new": new.strip()}


def parse_setcur_reply(line: str):
    """Parse 'bat_num:0, bat_conn:1.00mA'."""
    s = strip_prompt(line)
    if not s.startswith("bat_num:"):
        return None
    try:
        left, right = s.split(",", 1)
        batnum = int(left.split(":", 1)[1].strip())
        return {"batnum": batnum, "raw": s}
    except (ValueError, IndexError):
        return None


def parse_info_line(line: str):
    """Parse 'key:\t\tvalue'."""
    s = line.strip()
    if ":" not in s:
        return None
    k, v = s.split(":", 1)
    return k.strip(), v.strip()


def extract_batnum_from_line(line: str):
    """Return batnum if the line clearly belongs to a battery, else None."""
    s = strip_prompt(line)
    if s.startswith("BattNum:"):
        if ";" in s:
            first = s.split(";", 1)[0]
            try:
                return int(first.split(":", 1)[1].strip())
            except (ValueError, IndexError):
                return None
    if s.startswith("bat_num:"):
        rest = s.split(":", 1)[1]
        rest = rest.split(",")[0].strip()
        try:
            return int(rest)
        except ValueError:
            return None
    return None