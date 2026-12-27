from __future__ import annotations

import copy
import json
import math
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

CHEMISTRIES = {"LION": 0, "SOD": 1, "NMC": 2, "TI": 3, "FER": 4}
GLOBAL_DEFAULTS = dict(baudrate=115200, serial_ready_delay_s=2,
                       reconnect_interval_s=5, web_host="0.0.0.0",
                       web_port=8000, logs_dir="logs")
GLOBAL_FIELDS = {"port", *GLOBAL_DEFAULTS}
BATTERY_DEFAULTS = dict(chemistry="LION", relax_after_charge_s=300,
                        relax_after_discharge_s=300, timeout_charge_s=14400,
                        timeout_discharge_s=14400)
BATTERY_FIELDS = {*BATTERY_DEFAULTS, "normal_current_mA", "num_cycles"}


class ConfigError(ValueError):
    pass


def integer(x: Any, name: str, minimum: int, maximum: int | None = None) -> int:
    if isinstance(x, bool) or not isinstance(x, int) or x < minimum or (maximum is not None and x > maximum):
        raise ConfigError(f"{name}: expected integer >= {minimum}" + (f" and <= {maximum}" if maximum is not None else ""))
    return x


def number(x: Any, name: str, positive: bool = False) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0 or (positive and x == 0):
        raise ConfigError(f"{name}: expected finite {'positive' if positive else 'nonnegative'} number")
    return x


def string(x: Any, name: str) -> str:
    if not isinstance(x, str) or not x.strip() or '\x00' in x:
        raise ConfigError(f"{name}: expected nonempty string")
    return x


def validate_battery(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ConfigError("Each battery must be an object")
    b = {**BATTERY_DEFAULTS, **raw}
    b["batnum"] = integer(b.get("batnum"), "batnum", 0, 2)
    if not isinstance(b["chemistry"], str) or b["chemistry"] not in CHEMISTRIES:
        raise ConfigError("chemistry: LION, SOD, NMC, TI or FER required")
    b["normal_current_mA"] = integer(b.get("normal_current_mA"), "normal_current_mA", 0, 3000)
    b["num_cycles"] = integer(b.get("num_cycles"), "num_cycles", 0)
    for key in ("relax_after_charge_s", "relax_after_discharge_s", "timeout_charge_s", "timeout_discharge_s"):
        b[key] = number(b[key], key, key.startswith("timeout"))
    return {k: b[k] for k in ("batnum", *sorted(BATTERY_FIELDS))}


def validate(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ConfigError("config.json must contain an object")
    c = {**GLOBAL_DEFAULTS, **raw}
    for key in ("port", "logs_dir", "web_host"):
        c[key] = string(c.get(key), key)
    c["baudrate"] = integer(c["baudrate"], "baudrate", 1)
    c["web_port"] = integer(c["web_port"], "web_port", 1, 65535)
    c["serial_ready_delay_s"] = number(c["serial_ready_delay_s"], "serial_ready_delay_s")
    c["reconnect_interval_s"] = number(c["reconnect_interval_s"], "reconnect_interval_s", True)
    if not isinstance(c.get("batteries"), list) or len(c["batteries"]) != 3:
        raise ConfigError("Exactly three batteries required")
    bs = sorted((validate_battery(b) for b in c["batteries"]), key=lambda b: b["batnum"])
    if [b["batnum"] for b in bs] != [0, 1, 2]:
        raise ConfigError("Battery IDs must be exactly 0, 1 and 2")
    auth = c.get("auth")
    if not isinstance(auth, dict):
        raise ConfigError("auth configuration required")
    hours = number(auth.get("session_hours", 24), "session_hours", True)
    users = auth.get("users")
    if not isinstance(users, list) or len(users) != 2:
        raise ConfigError("Exactly one admin and one viewer account required")
    checked = []
    for u in users:
        if not isinstance(u, dict):
            raise ConfigError("Account must be an object")
        role = u.get("role")
        if role not in ("admin", "viewer"):
            raise ConfigError("Invalid account role")
        checked.append(dict(username=string(u.get("username"), "username"),
                            password=string(u.get("password"), "password"), role=role))
    if len({u["username"] for u in checked}) != 2 or {u["role"] for u in checked} != {"admin", "viewer"}:
        raise ConfigError("Unique admin and viewer required")
    result = {k: c[k] for k in sorted(GLOBAL_FIELDS)}
    result.update(batteries=bs, auth=dict(session_hours=hours, users=checked))
    return result


def check_lan_credentials(config: dict) -> None:
    local = config["web_host"].lower() in ("127.0.0.1", "::1", "localhost")
    default = any(u["password"] in ("CHANGE_ME_ADMIN", "CHANGE_ME_VIEWER")
                  for u in config["auth"]["users"])
    if default and not local:
        raise ConfigError("Replace both example passwords in config.json before enabling LAN access, or use web_host 127.0.0.1 for local setup.")


def sanitized(config: dict) -> dict:
    out = copy.deepcopy(config)
    if "auth" in out:
        for u in out["auth"]["users"]:
            u.pop("password", None)
    return out


def _atomic_bytes(path: Path, data: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(name, 0o600)
        except OSError:
            pass
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class ConfigStore:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.lock = threading.RLock()
        try:
            self.data = validate(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as e:
            raise ConfigError(f"Cannot load config: {e}") from e
        check_lan_credentials(self.data)
        self.applied = copy.deepcopy(self.data)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def battery(self, n: int) -> dict:
        with self.lock:
            return copy.deepcopy(self.data["batteries"][n])

    def public(self) -> dict:
        with self.lock:
            return sanitized(self.data)

    def _save(self, candidate: dict) -> dict:
        validated = validate(candidate)
        check_lan_credentials(validated)
        prev = json.dumps(self.data, indent=2, ensure_ascii=False).encode() + b"\n"
        _atomic_bytes(self.path.with_name(self.path.name + ".bak"), prev)
        _atomic_bytes(self.path, json.dumps(validated, indent=2, ensure_ascii=False).encode() + b"\n")
        self.data = validated
        return copy.deepcopy(validated)

    def preview_battery(self, n: int, changes: dict) -> dict:
        if not isinstance(changes, dict) or set(changes) - BATTERY_FIELDS:
            raise ConfigError("Unknown battery settings")
        with self.lock:
            return validate_battery({**self.data["batteries"][n], **changes})

    def save_battery(self, n: int, changes: dict) -> dict:
        with self.lock:
            new = copy.deepcopy(self.data)
            new["batteries"][n] = self.preview_battery(n, changes)
            return self._save(new)["batteries"][n]

    def save_global(self, changes: dict) -> dict:
        if not isinstance(changes, dict) or set(changes) - GLOBAL_FIELDS:
            raise ConfigError("Unknown global settings")
        with self.lock:
            return sanitized(self._save({**self.data, **changes}))
