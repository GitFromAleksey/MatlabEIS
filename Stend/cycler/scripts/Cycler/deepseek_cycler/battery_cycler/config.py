from __future__ import annotations
import json
from dataclasses import dataclass, field
from typing import List


@dataclass
class BatteryConfig:
    batnum: int
    normal_current_mA: int = 1000
    control_current_mA: int = 100
    num_cycles: int = 10
    control_every_n: int = 5


@dataclass
class Config:
    port: str = "/dev/ttyACM0"
    baudrate: int = 115200
    web_host: str = "0.0.0.0"
    web_port: int = 8000
    logs_dir: str = "logs"
    relax_after_charge_s: float = 300.0
    relax_after_discharge_s: float = 300.0
    timeout_charge_s: float = 14400.0
    timeout_discharge_s: float = 14400.0
    batteries: List[BatteryConfig] = field(default_factory=list)

    @classmethod
    def load(cls, path: str) -> "Config":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        bats = [BatteryConfig(**b) for b in data.get("batteries", [])]
        return cls(
            port=data.get("port", "/dev/ttyACM0"),
            baudrate=int(data.get("baudrate", 115200)),
            web_host=data.get("web_host", "0.0.0.0"),
            web_port=int(data.get("web_port", 8000)),
            logs_dir=data.get("logs_dir", "logs"),
            relax_after_charge_s=float(data.get("relax_after_charge_s", 300)),
            relax_after_discharge_s=float(data.get("relax_after_discharge_s", 300)),
            timeout_charge_s=float(data.get("timeout_charge_s", 14400)),
            timeout_discharge_s=float(data.get("timeout_discharge_s", 14400)),
            batteries=bats,
        )

    def get_battery(self, batnum: int) -> BatteryConfig:
        for b in self.batteries:
            if b.batnum == batnum:
                return b
        raise ValueError(f"Unknown battery: {batnum}")

    def battery_nums(self) -> List[int]:
        return [b.batnum for b in self.batteries]