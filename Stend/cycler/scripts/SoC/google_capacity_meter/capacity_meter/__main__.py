#### `capacity_meter/__main__.py`
import argparse
import sys
import time

from .config import load_config
from .controller import BatteryController
from .logger import CsvLogger
from .meter import MeasurementManager
from .transport import SerialTransport


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m capacity_meter",
        description="Измерение ёмкости батарей (0, 1, 2) через Arduino-контроллер.",
    )
    parser.add_argument(
        "--config",
        required=True,
        help="Путь к JSON-файлу конфигурации",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cfg = load_config(args.config)

    logger = CsvLogger(cfg.csv_tx_rx, cfg.csv_capacity)
    transport = SerialTransport(cfg.port, cfg.baudrate, logger)
    controller = BatteryController(transport)
    manager = MeasurementManager(cfg.batteries, controller, transport, logger)

    try:
        logger.info(f"Открытие порта {cfg.port} ({cfg.baudrate} бод)...")
        transport.open()

        # Небольшая пауза для пропуска стартового дампа контроллера (он пишется в RX-лог)
        time.sleep(0.5)

        logger.info("Включение телеметрии (logon 1)...")
        controller.logon(True)

        print(
            "\nДоступные команды:\n"
            "  start <0|1|2>  — запустить цикл заряд -> разряд для батареи\n"
            "  status         — показать текущее состояние всех батарей\n"
            "  quit           — завершить работу\n",
            flush=True,
        )

        while True:
            try:
                raw_cmd = input("> ").strip()
            except EOFError:
                break

            if not raw_cmd:
                continue

            parts = raw_cmd.split()
            cmd = parts[0].lower()

            if cmd == "start":
                if len(parts) != 2 or not parts[1].isdigit():
                    print("Использование: start <batnum>", flush=True)
                    continue
                manager.start_battery(int(parts[1]))

            elif cmd == "status":
                manager.print_status()

            elif cmd in ("quit", "exit"):
                logger.info("Завершение работы по команде пользователя...")
                break

            else:
                print(f"Неизвестная команда: {cmd}", flush=True)

    except KeyboardInterrupt:
        print("", flush=True)
        logger.info("Получен сигнал Ctrl+C. Остановка измерений...")

    finally:
        logger.info("Выполнение финальной очистки (setmode -1, conn 0, logon 0)...")
        manager.shutdown()
        transport.close()
        logger.close()
        logger.info("Порт закрыт, буферы CSV сохранены.")

    return 0


if __name__ == "__main__":
    sys.exit(main())