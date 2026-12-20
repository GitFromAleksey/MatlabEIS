import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

DEFAULT_BAUDRATE = 115200
SERIAL_READ_TIMEOUT = 0.1
COMMAND_DELAY_S = 0.02  # >= 10 мс после отправки команды


@dataclass(frozen=True)
class BatteryConfig:
    batnum: int
    charge_current_mA: int
    discharge_current_mA: int


@dataclass(frozen=True)
class AppConfig:
    port: str
    baudrate: int
    batteries: Dict[int, BatteryConfig]
    csv_tx_rx: Path
    csv_capacity: Path


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    batteries: Dict[int, BatteryConfig] = {}
    for item in raw.get("batteries", []):
        bat = BatteryConfig(
            batnum=int(item["batnum"]),
            charge_current_mA=int(item["charge_current_mA"]),
            discharge_current_mA=int(item["discharge_current_mA"]),
        )
        batteries[bat.batnum] = bat

    return AppConfig(
        port=str(raw["port"]),
        baudrate=int(raw.get("baudrate", DEFAULT_BAUDRATE)),
        batteries=batteries,
        csv_tx_rx=Path(raw.get("csv_tx_rx", "logs/serial.csv")),
        csv_capacity=Path(raw.get("csv_capacity", "logs/capacity.csv")),
    )
