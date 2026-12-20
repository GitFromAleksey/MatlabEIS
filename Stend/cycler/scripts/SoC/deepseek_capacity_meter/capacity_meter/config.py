import json


class BatteryConfig:
    def __init__(self, batnum, charge_current_mA, discharge_current_mA, soc50_charge_current_mA):
        self.batnum = batnum
        self.charge_current_mA = float(charge_current_mA)
        self.discharge_current_mA = float(discharge_current_mA)
        self.soc50_charge_current_mA = float(soc50_charge_current_mA)


class Config:
    pass


def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    cfg = Config()
    cfg.port = data.get("port", "/dev/ttyACM0")
    cfg.baudrate = int(data.get("baudrate", 115200))
    cfg.web_host = data.get("web_host", "0.0.0.0")
    cfg.web_port = int(data.get("web_port", 8000))
    cfg.logs_dir = data.get("logs_dir", "logs")
    cfg.relax_after_charge_s = float(data.get("relax_after_charge_s", 300))
    cfg.relax_after_discharge_s = float(data.get("relax_after_discharge_s", 300))
    cfg.timeout_charge_s = float(data.get("timeout_charge_s", 14400))
    cfg.timeout_discharge_s = float(data.get("timeout_discharge_s", 14400))
    cfg.batteries = {}
    for b in data.get("batteries", []):
        bc = BatteryConfig(
            int(b["batnum"]),
            b["charge_current_mA"],
            b["discharge_current_mA"],
            b["soc50_charge_current_mA"],
        )
        cfg.batteries[bc.batnum] = bc
    return cfg