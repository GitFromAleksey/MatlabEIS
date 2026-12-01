import serial
import time
import threading
import sys
import re
from datetime import datetime

# =========================================================================
# НАСТРОЙКИ ПО УМОЛЧАНИЮ (Можно изменить здесь или ввести при запуске)
# =========================================================================
COM_PORT = "COM4"
BAUD_RATE = 230400
LINE_ENDING = "\r\n"

DEFAULT_TOTAL_CYCLES = 10          # Общее количество циклов
DEFAULT_RELAX_SEC = 10            # Пауза релаксации между разрядом и зарядом (сек)
DEFAULT_EIS_INTERVAL = 5           # Проводить EIS каждые N циклов (0 = отключить EIS)
DEFAULT_EIS_RELAX_SEC = 10       # Пауза релаксации при 50% SoC перед замером EIS (сек)

# Таймауты безопасности (в секундах)
TIMEOUT_CALIB = 600.0              # Макс. ожидание CalibStop (10 мин)
TIMEOUT_EIS = 1800.0               # Макс. ожидание BatMeasureStop (30 мин)
TIMEOUT_PHASE = 3600.0 * 8         # Макс. время одной фазы заряда/разряда (8 часов)

# =========================================================================
# ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ И СИНХРОНИЗАЦИЯ ПОТОКОВ
# =========================================================================
stop_reading = False
state_lock = threading.Lock()

# Текущее состояние телеметрии контроллера
telemetry = {
    "mode": "UNKNOWN",
    "volt": 0.0,
    "cur": 0.0,
    "power": 0.0,
    "last_update": 0.0
}

recent_messages = []

# Регулярное выражение для парсинга телеметрии:
# WorkMode: WM_RELAX, bat_volt: 3.982, bat_cur: 0.001, power: 0.003, hi_volt: 4.200, lo_volt: 3.200, min_chrg_cur: 0.005
TELEMETRY_PATTERN = re.compile(
    r"WorkMode:\s*(\w+),\s*bat_volt:\s*([-+]?[\d.]+),\s*bat_cur:\s*([-+]?[\d.]+),\s*power:\s*([-+]?[\d.]+)"
)


def log_message(log_file_obj, text, print_to_console=True):
    """Форматирует сообщение с меткой времени, выводит в консоль и пишет в файл."""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    formatted = f"[{timestamp}] {text}"
    if print_to_console:
        print(formatted)
    if log_file_obj and not log_file_obj.closed:
        log_file_obj.write(formatted + "\n")
        log_file_obj.flush()


def serial_reader(ser, log_file_obj):
    """Фоновый поток чтения данных из COM-порта и обновления телеметрии."""
    global stop_reading
    while not stop_reading:
        try:
            if ser.in_waiting > 0:
                raw_line = ser.readline()
                line = raw_line.decode("ascii", errors="replace").strip("\r\n")
                if not line:
                    continue

                # Записываем сырой ответ контроллера в консоль и лог
                log_message(log_file_obj, f"RX: {line}")

                with state_lock:
                    recent_messages.append(line)
                    if len(recent_messages) > 100:
                        recent_messages.pop(0)

                    # Проверяем, является ли строка пакетом телеметрии
                    match = TELEMETRY_PATTERN.search(line)
                    if match:
                        telemetry["mode"] = match.group(1)
                        telemetry["volt"] = float(match.group(2))
                        telemetry["cur"] = float(match.group(3))
                        telemetry["power"] = float(match.group(4))
                        telemetry["last_update"] = time.time()
            else:
                time.sleep(0.01)
        except serial.SerialException as e:
            log_message(log_file_obj, f"[КРИТИЧЕСКАЯ ОШИБКА UART] Потеряна связь: {e}")
            stop_reading = True
            break
        except Exception as e:
            log_message(log_file_obj, f"[ОШИБКА ПАРСИНГА] {e}")


def send_ascii_command(ser, log_file_obj, cmd):
    """Отправляет команду контроллеру в строгой кодировке ASCII."""
    with state_lock:
        recent_messages.clear()
    payload = (cmd + LINE_ENDING).encode("ascii")
    log_message(log_file_obj, f">>> TX (ASCII): {cmd}")
    ser.write(payload)
    ser.flush()


def wait_for_marker(log_file_obj, marker, timeout_sec):
    """Ожидает появления конкретной строки (например, CalibStop) от контроллера."""
    start_t = time.time()
    while (time.time() - start_t) < timeout_sec:
        if stop_reading:
            return False
        with state_lock:
            for msg in recent_messages:
                if marker in msg:
                    return True
        time.sleep(0.05)
    log_message(log_file_obj, f"[ТАЙМАУТ] Не дождались маркера '{marker}' за {timeout_sec} сек!")
    return False


def wait_for_mode_entry(log_file_obj, expected_mode, timeout_sec=30.0):
    """Ждет, пока контроллер подтвердит вход в нужный режим (защита от старых 5-сек пакетов)."""
    start_t = time.time()
    while (time.time() - start_t) < timeout_sec:
        if stop_reading:
            return False
        with state_lock:
            if telemetry["mode"] == expected_mode and (time.time() - telemetry["last_update"]) < 6.0:
                return True
        time.sleep(0.1)
    log_message(log_file_obj, f"[ПРЕДУПРЕЖДЕНИЕ] Контроллер не подтвердил переход в {expected_mode} за {timeout_sec} с.")
    return False


def run_controlled_phase(ser, log_file_obj, phase_type, target_ah=None):
    """
    Выполняет фазу заряда или разряда с интегрированием емкости (Ач) и энергии (Вт*ч).
    phase_type: 'DISCHARGE' или 'CHARGE'
    target_ah: если задано (например, 0.5 * C_charge), остановит разряд командой eison при достижении порога.
    Возвращает кортеж: (capacity_ah, energy_wh, stopped_by_target)
    """
    cmd = "load" if phase_type == "DISCHARGE" else "charge"
    active_mode = "WM_DISCHARGE" if phase_type == "DISCHARGE" else "WM_CHARGE"

    send_ascii_command(ser, log_file_obj, cmd)

    # 1. Ждем фактического перехода в рабочий режим, игнорируя старый пакет WM_RELAX
    if not wait_for_mode_entry(log_file_obj, active_mode, timeout_sec=25.0):
        log_message(log_file_obj, f"[ОШИБКА] Не удалось запустить фазу {phase_type}!")
        return 0.0, 0.0, False

    log_message(log_file_obj, f"--- Фаза {phase_type} активна. Начат подсчет емкости и энергии ---")

    capacity_ah = 0.0
    energy_wh = 0.0
    last_calc_time = time.time()
    with state_lock:
        last_processed_packet_time = telemetry["last_update"]
    phase_start_time = time.time()
    stopped_by_target = False

    while not stop_reading:
        if (time.time() - phase_start_time) > TIMEOUT_PHASE:
            log_message(log_file_obj, f"[ТАЙМАУТ ФАЗЫ] Превышено максимальное время {TIMEOUT_PHASE} сек!")
            break

        with state_lock:
            curr_mode = telemetry["mode"]
            curr_volt = telemetry["volt"]
            curr_cur = abs(telemetry["cur"])  # Берем модуль тока (при заряде он отрицательный)
            pkt_time = telemetry["last_update"]
            msgs_copy = list(recent_messages)

        # Проверяем сообщения контроллера о самостоятельном завершении по порогу
        auto_off_detected = any(
            m in msg for msg in msgs_copy
            for m in ("Charge off", "DisCharge off")
        )

        # Интегрируем при поступлении каждого нового пакета телеметрии
        if pkt_time > last_processed_packet_time:
            now = time.time()
            dt_hours = (now - last_calc_time) / 3600.0
            last_calc_time = now
            last_processed_packet_time = pkt_time

            # Добавляем приращение только если контроллер еще был в рабочем режиме
            if curr_mode == active_mode:
                capacity_ah += curr_cur * dt_hours
                energy_wh += curr_volt * curr_cur * dt_hours

                # Проверка достижения целевой емкости (например, для 50% SoC)
                if target_ah is not None and capacity_ah >= target_ah:
                    log_message(
                        log_file_obj,
                        f"--- Достигнут целевой заряд {capacity_ah:.4f} Ач (цель: {target_ah:.4f} Ач). Остановка командой eison ---"
                    )
                    send_ascii_command(ser, log_file_obj, "eison")
                    stopped_by_target = True
                    # Ждем перехода в режим WM_EIS_ON или WM_RELAX
                    time.sleep(1.0)
                    break

        # Проверяем, не перешел ли контроллер сам в режим релаксации
        if curr_mode == "WM_RELAX" or auto_off_detected:
            # Досчитываем последний небольшой интервал до момента отключения
            dt_hours = (time.time() - last_calc_time) / 3600.0
            if 0 < dt_hours < (10.0 / 3600.0):
                capacity_ah += curr_cur * dt_hours
                energy_wh += curr_volt * curr_cur * dt_hours

            log_message(log_file_obj, f"--- Фаза {phase_type} завершена контроллером (режим: {curr_mode}) ---")
            break

        time.sleep(0.1)

    return capacity_ah, energy_wh, stopped_by_target


def run_eis_sequence(ser, log_file_obj, relax_before_eis_sec):
    """Выполняет полный протокол замера EIS на 50% SoC: релаксация -> calib -> eison -> bateis -> eisoff."""
    log_message(log_file_obj, f"=== ПОДГОТОВКА К EIS (50% SoC): Релаксация {relax_before_eis_sec} сек ===")
    time.sleep(relax_before_eis_sec)

    # 1. Калибровка перед EIS
    send_ascii_command(ser, log_file_obj, "calib")
    log_message(log_file_obj, "--- Ожидание завершения калибровки (CalibStop) ---")
    if not wait_for_marker(log_file_obj, "CalibStop", TIMEOUT_CALIB):
        log_message(log_file_obj, "[ОШИБКА] Калибровка не завершилась вовремя! Пропуск EIS.")
        send_ascii_command(ser, log_file_obj, "eisoff")
        return False

    time.sleep(1.0)

    # 2. Включение режима EIS и запуск сканирования батареи
    send_ascii_command(ser, log_file_obj, "eison")
    time.sleep(1.0)

    send_ascii_command(ser, log_file_obj, "bateis")
    log_message(log_file_obj, "--- Идет сканирование импеданса (ожидание BatMeasureStop) ---")
    if not wait_for_marker(log_file_obj, "BatMeasureStop", TIMEOUT_EIS):
        log_message(log_file_obj, "[ОШИБКА] Замер EIS не завершился вовремя!")
        send_ascii_command(ser, log_file_obj, "eisoff")
        return False

    time.sleep(1.0)

    # 3. Выключение режима EIS и возврат в стандартный режим
    send_ascii_command(ser, log_file_obj, "eisoff")
    log_message(log_file_obj, "=== ЗАМЕР EIS УСПЕШНО ЗАВЕРШЕН ===")
    time.sleep(2.0)
    return True


def get_user_parameters():
    """Позволяет задать параметры в консоли или использовать константы по умолчанию."""
    print("=" * 60)
    print("НАСТРОЙКА ПАРАМЕТРОВ ЦИКЛИРОВАНИЯ БАТАРЕИ")
    print("(Нажмите Enter, чтобы оставить значение по умолчанию)")
    print("=" * 60)

    def ask_int(prompt, default_val):
        val = input(f"{prompt} [{default_val}]: ").strip()
        return int(val) if val else default_val

    def ask_float(prompt, default_val):
        val = input(f"{prompt} [{default_val}]: ").strip()
        return float(val) if val else default_val

    port_in = input(f"COM-порт контроллера [{COM_PORT}]: ").strip()
    port = port_in if port_in else COM_PORT
    cycles = ask_int("Количество полных циклов", DEFAULT_TOTAL_CYCLES)
    relax_sec = ask_float("Пауза релаксации между разрядом и зарядом (сек)", DEFAULT_RELAX_SEC)
    eis_interval = ask_int("Проводить EIS каждые N циклов (0 - без EIS)", DEFAULT_EIS_INTERVAL)
    eis_relax_sec = DEFAULT_EIS_RELAX_SEC

    if eis_interval > 0:
        eis_relax_sec = ask_float("Пауза релаксации при 50% SoC перед EIS (сек)", DEFAULT_EIS_RELAX_SEC)

    return port, cycles, relax_sec, eis_interval, eis_relax_sec


def main():
    global stop_reading
    port, total_cycles, relax_sec, eis_interval, eis_relax_sec = get_user_parameters()
    log_filename = f"cycling_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"

    try:
        ser = serial.Serial(
            port=port,
            baudrate=BAUD_RATE,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=0.5
        )
        ser.reset_input_buffer()
        ser.reset_output_buffer()
    except serial.SerialException as e:
        print(f"[ОШИБКА] Не удалось открыть порт {port}: {e}")
        sys.exit(1)

    with open(log_filename, "w", encoding="utf-8") as log_file:
        log_message(log_file, "=" * 65)
        log_message(log_file, f"СТАРТ ПРОГРАММЫ ЦИКЛИРОВАНИЯ | Порт: {port} | Скорость: {BAUD_RATE}")
        log_message(
            log_file,
            f"Параметры: Циклов={total_cycles}, Релаксация={relax_sec}с, "
            f"EIS каждые {eis_interval} циклов (релаксация перед EIS={eis_relax_sec}с)"
        )
        log_message(log_file, "=" * 65)

        reader_thread = threading.Thread(target=serial_reader, args=(ser, log_file), daemon=True)
        reader_thread.start()
        time.sleep(1.5)  # Ждем первый пакет телеметрии

        last_full_charge_ah = None  # Фактическая зарядная емкость предыдущего полного цикла

        try:
            for cycle in range(1, total_cycles + 1):
                log_message(log_file, f"\n{'#' * 25} НАЧАЛО ЦИКЛА {cycle} ИЗ {total_cycles} {'#' * 25}")

                # Проверяем, запланирован ли EIS в этом цикле
                # Условие: интервал задан, цикл кратен N, и у нас есть измеренная емкость с прошлого цикла
                need_eis_this_cycle = (
                    eis_interval > 0
                    and (cycle % eis_interval == 0)
                    and (last_full_charge_ah is not None)
                )

                if eis_interval > 0 and (cycle % eis_interval == 0) and last_full_charge_ah is None:
                    log_message(log_file, "[ИНФО] EIS пропущен в 1-м цикле, так как еще нет данных о полной зарядной емкости.")

                # ---------------------------------------------------------
                # ЭТАП 1: РАЗРЯД (Полный или разделенный на 2 части для EIS)
                # ---------------------------------------------------------
                if need_eis_this_cycle:
                    target_half_ah = 0.5 * last_full_charge_ah
                    log_message(
                        log_file,
                        f"[ЦИКЛ {cycle}] Запланирован EIS при 50% SoC. "
                        f"Целевой полуразряд: {target_half_ah:.4f} Ач (от {last_full_charge_ah:.4f} Ач)"
                    )

                    # Часть 1А: Разряд до 50% SoC
                    d_ah_1, d_wh_1, stopped_50 = run_controlled_phase(
                        ser, log_file, "DISCHARGE", target_ah=target_half_ah
                    )

                    if stopped_50:
                        # Проводим замер EIS на отметке 50% SoC
                        run_eis_sequence(ser, log_file, eis_relax_sec)
                    else:
                        log_message(log_file, "[ПРЕДУПРЕЖДЕНИЕ] Батарея разрядилась до отсечки раньше достижения 50% расчетной емкости!")

                    # Часть 1Б: Доразряд оставшейся емкости до нижнего порога напряжения
                    log_message(log_file, f"[ЦИКЛ {cycle}] Продолжение разряда до нижнего порога напряжения...")
                    d_ah_2, d_wh_2, _ = run_controlled_phase(ser, log_file, "DISCHARGE", target_ah=None)

                    total_dis_ah = d_ah_1 + d_ah_2
                    total_dis_wh = d_wh_1 + d_wh_2
                else:
                    # Обычный полный разряд
                    total_dis_ah, total_dis_wh, _ = run_controlled_phase(ser, log_file, "DISCHARGE", target_ah=None)

                log_message(log_file, f">>> ИТОГ РАЗРЯДА [Цикл {cycle}]: Емкость = {total_dis_ah:.4f} Ач | Энергия = {total_dis_wh:.4f} Вт*ч")

                # ---------------------------------------------------------
                # ЭТАП 2: РЕЛАКСАЦИЯ ПОСЛЕ РАЗРЯДА
                # ---------------------------------------------------------
                log_message(log_file, f"[ЦИКЛ {cycle}] Релаксация после разряда: {relax_sec} сек...")
                time.sleep(relax_sec)

                # ---------------------------------------------------------
                # ЭТАП 3: ПОЛНЫЙ ЗАРЯД
                # ---------------------------------------------------------
                total_chg_ah, total_chg_wh, _ = run_controlled_phase(ser, log_file, "CHARGE", target_ah=None)
                last_full_charge_ah = total_chg_ah  # Запоминаем емкость для следующего цикла
                log_message(log_file, f">>> ИТОГ ЗАРЯДА [Цикл {cycle}]: Емкость = {total_chg_ah:.4f} Ач | Энергия = {total_chg_wh:.4f} Вт*ч")

                # ---------------------------------------------------------
                # СВОДКА ЗА ЦИКЛ И РЕЛАКСАЦИЯ ПЕРЕД СЛЕДУЮЩИМ ЦИКЛОМ
                # ---------------------------------------------------------
                coulombic_eff = (total_dis_ah / total_chg_ah * 100.0) if total_chg_ah > 0 else 0.0
                energy_eff = (total_dis_wh / total_chg_wh * 100.0) if total_chg_wh > 0 else 0.0

                log_message(log_file, "-" * 65)
                log_message(log_file, f"СВОДКА ЦИКЛА {cycle}:")
                log_message(log_file, f"  Разряд : {total_dis_ah:.4f} Ач | {total_dis_wh:.4f} Втч")
                log_message(log_file, f"  Заряд  : {total_chg_ah:.4f} Ач | {total_chg_wh:.4f} Втч")
                log_message(log_file, f"  КПД    : Кулоновский = {coulombic_eff:.2f}% | Энергетический = {energy_eff:.2f}%")
                log_message(log_file, "-" * 65)

                if cycle < total_cycles:
                    log_message(log_file, f"[ЦИКЛ {cycle}] Релаксация после заряда перед следующим циклом: {relax_sec} сек...")
                    time.sleep(relax_sec)

            log_message(log_file, "\n" + "=" * 65)
            log_message(log_file, "ВСЕ ЗАПЛАНИРОВАННЫЕ ЦИКЛЫ УСПЕШНО ВЫПОЛНЕНЫ!")
            log_message(log_file, "=" * 65)

        except KeyboardInterrupt:
            log_message(log_file, "\n[ПРЕРВАНО ПОЛЬЗОВАТЕЛЕМ] Аварийная остановка нагрузки командой eison...")
            send_ascii_command(ser, log_file, "eison")
            time.sleep(1.0)
            send_ascii_command(ser, log_file, "eisoff")

        finally:
            stop_reading = True
            reader_thread.join(timeout=1.0)
            ser.close()
            print(f"Порт {port} закрыт. Полный лог сохранен в файл: {log_filename}")


if __name__ == "__main__":
    main()
