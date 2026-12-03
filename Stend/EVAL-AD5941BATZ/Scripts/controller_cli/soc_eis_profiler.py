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

DEFAULT_RELAX_SEC = 600            # Пауза релаксации после начального разряда (сек)
DEFAULT_EIS_RELAX_SEC = 1800       # Пауза релаксации перед каждым замером EIS (сек)

# Точки SoC для проведения EIS (от 100% до 10% с шагом 10%)
SOC_POINTS = [100, 90, 80, 70, 60, 50, 40, 30, 20, 10]
STORAGE_TARGET_SOC = 50            # Целевой уровень заряда в конце теста (%)

# Таймауты безопасности (в секундах)
TIMEOUT_CALIB = 600.0              # Макс. ожидание CalibStop (10 мин)
TIMEOUT_EIS = 1800.0               # Макс. ожидание BatMeasureStop (30 мин)
TIMEOUT_PHASE = 3600.0 * 8         # Макс. время одной фазы заряда/разряда (8 часов)

# =========================================================================
# ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ И СИНХРОНИЗАЦИЯ ПОТОКОВ
# =========================================================================
stop_reading = False
state_lock = threading.Lock()

telemetry = {
    "mode": "UNKNOWN",
    "volt": 0.0,
    "cur": 0.0,
    "power": 0.0,
    "last_update": 0.0
}

recent_messages = []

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

                log_message(log_file_obj, f"RX: {line}")

                with state_lock:
                    recent_messages.append(line)
                    if len(recent_messages) > 100:
                        recent_messages.pop(0)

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
    target_ah: если задано, остановит процесс командой eison при достижении целевой емкости.
    Возвращает кортеж: (capacity_ah, energy_wh, stopped_by_target)
    """
    cmd = "load" if phase_type == "DISCHARGE" else "charge"
    active_mode = "WM_DISCHARGE" if phase_type == "DISCHARGE" else "WM_CHARGE"

    send_ascii_command(ser, log_file_obj, cmd)

    if not wait_for_mode_entry(log_file_obj, active_mode, timeout_sec=25.0):
        log_message(log_file_obj, f"[ОШИБКА] Не удалось запустить фазу {phase_type}!")
        return 0.0, 0.0, False

    target_str = f"до {target_ah:.4f} Ач" if target_ah is not None else "до отсечки контроллера"
    log_message(log_file_obj, f"--- Фаза {phase_type} активна ({target_str}) ---")

    capacity_ah = 0.0
    energy_wh = 0.0

    with state_lock:
        last_processed_packet_time = telemetry["last_update"]
        last_calc_time = last_processed_packet_time - 5.0

    phase_start_time = time.time()
    stopped_by_target = False

    while not stop_reading:
        if (time.time() - phase_start_time) > TIMEOUT_PHASE:
            log_message(log_file_obj, f"[ТАЙМАУТ ФАЗЫ] Превышено максимальное время {TIMEOUT_PHASE} сек!")
            break

        with state_lock:
            curr_mode = telemetry["mode"]
            curr_volt = telemetry["volt"]
            curr_cur = abs(telemetry["cur"])  # Модуль тока (при заряде он отрицательный)
            pkt_time = telemetry["last_update"]
            msgs_copy = list(recent_messages)

        auto_off_detected = any(
            m in msg for msg in msgs_copy
            for m in ("Charge off", "DisCharge off")
        )

        if pkt_time > last_processed_packet_time:
            dt_hours = (pkt_time - last_calc_time) / 3600.0
            last_calc_time = pkt_time
            last_processed_packet_time = pkt_time

            if curr_mode == active_mode and 0 < dt_hours < (30.0 / 3600.0):
                capacity_ah += curr_cur * dt_hours
                energy_wh += curr_volt * curr_cur * dt_hours

                if target_ah is not None and capacity_ah >= target_ah:
                    log_message(
                        log_file_obj,
                        f"--- Достигнута цель {capacity_ah:.4f} Ач (уставка: {target_ah:.4f} Ач). Остановка командой eison ---"
                    )
                    send_ascii_command(ser, log_file_obj, "eison")
                    stopped_by_target = True
                    time.sleep(1.5)
                    break

        if curr_mode == "WM_RELAX" or auto_off_detected:
            log_message(log_file_obj, f"--- Фаза {phase_type} завершена контроллером (режим: {curr_mode}) ---")
            break

        time.sleep(0.1)

    return capacity_ah, energy_wh, stopped_by_target


def run_eis_sequence(ser, log_file_obj, soc_percent, relax_before_eis_sec):
    """Выполняет протокол замера EIS для заданной точки SoC: релаксация -> calib -> eison -> bateis -> eisoff."""
    log_message(log_file_obj, f"\n{'*' * 20} ЗАМЕР EIS ПРИ {soc_percent}% SoC {'*' * 20}")
    log_message(log_file_obj, f"--- Релаксация перед EIS ({soc_percent}% SoC): {relax_before_eis_sec} сек ---")
    time.sleep(relax_before_eis_sec)

    # 1. Калибровка
    send_ascii_command(ser, log_file_obj, "calib")
    log_message(log_file_obj, "--- Ожидание завершения калибровки (CalibStop) ---")
    if not wait_for_marker(log_file_obj, "CalibStop", TIMEOUT_CALIB):
        log_message(log_file_obj, f"[ОШИБКА] Калибровка не завершилась вовремя при {soc_percent}% SoC! Пропуск EIS.")
        send_ascii_command(ser, log_file_obj, "eisoff")
        time.sleep(1.0)
        return False

    time.sleep(1.0)

    # 2. Включение режима EIS и запуск сканирования
    send_ascii_command(ser, log_file_obj, "eison")
    time.sleep(1.0)

    send_ascii_command(ser, log_file_obj, "bateis")
    log_message(log_file_obj, f"--- Сканирование импеданса при {soc_percent}% SoC (ожидание BatMeasureStop) ---")
    if not wait_for_marker(log_file_obj, "BatMeasureStop", TIMEOUT_EIS):
        log_message(log_file_obj, f"[ОШИБКА] Замер EIS не завершился вовремя при {soc_percent}% SoC!")
        send_ascii_command(ser, log_file_obj, "eisoff")
        time.sleep(1.0)
        return False

    time.sleep(1.0)

    # 3. Выключение режима EIS
    send_ascii_command(ser, log_file_obj, "eisoff")
    log_message(log_file_obj, f"{'*' * 20} EIS ПРИ {soc_percent}% SoC УСПЕШНО ЗАВЕРШЕН {'*' * 20}\n")
    time.sleep(1.5)
    return True


def get_user_parameters():
    """Позволяет задать параметры в консоли или использовать константы по умолчанию."""
    print("=" * 65)
    print("ПРОФИЛИРОВАНИЕ EIS ПО ТОЧКАМ SoC (100% -> 10%) И ПОСТАНОВКА НА 50%")
    print("(Нажмите Enter, чтобы оставить значение по умолчанию)")
    print("=" * 65)

    def ask_float(prompt, default_val):
        val = input(f"{prompt} [{default_val}]: ").strip()
        return float(val) if val else default_val

    port_in = input(f"COM-порт контроллера [{COM_PORT}]: ").strip()
    port = port_in if port_in else COM_PORT

    relax_sec = ask_float("Пауза релаксации после начального разряда (сек)", DEFAULT_RELAX_SEC)
    eis_relax_sec = ask_float("Пауза релаксации перед каждым замером EIS (сек)", DEFAULT_EIS_RELAX_SEC)

    return port, relax_sec, eis_relax_sec


def main():
    global stop_reading

    port, relax_sec, eis_relax_sec = get_user_parameters()
    log_filename = f"soc_eis_profile_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"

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
        log_message(log_file, "=" * 70)
        log_message(log_file, f"СТАРТ ПРОФИЛИРОВАНИЯ SoC-EIS | Порт: {port} | Скорость: {BAUD_RATE}")
        log_message(log_file, f"Пауза после начального разряда: {relax_sec} с | Пауза перед EIS: {eis_relax_sec} с")
        log_message(log_file, f"Точки замера EIS: {SOC_POINTS} % | Финальный заряд: {STORAGE_TARGET_SOC}%")
        log_message(log_file, "=" * 70)

        reader_thread = threading.Thread(target=serial_reader, args=(ser, log_file), daemon=True)
        reader_thread.start()
        time.sleep(1.5)

        try:
            # =================================================================
            # ШАГ 1: ПРЕДВАРИТЕЛЬНЫЙ ПОЛНЫЙ РАЗРЯД
            # =================================================================
            log_message(log_file, "\n>>> ЭТАП 1: Предварительный разряд батареи до нижнего порога...")
            init_dis_ah, init_dis_wh, _ = run_controlled_phase(ser, log_file, "DISCHARGE", target_ah=None)
            log_message(log_file, f"Итог предварительного разряда: {init_dis_ah:.4f} Ач | {init_dis_wh:.4f} Вт*ч")

            log_message(log_file, f"--- Пауза релаксации перед калибровочным зарядом: {relax_sec} сек ---")
            time.sleep(relax_sec)

            # =================================================================
            # ШАГ 2: ПОЛНЫЙ ЗАРЯД И КУЛОНОМЕТРИЧЕСКОЕ ИЗМЕРЕНИЕ 100% ЕМКОСТИ
            # =================================================================
            log_message(log_file, "\n>>> ЭТАП 2: Полный заряд и измерение фактической 100% емкости...")
            full_cap_ah, full_chg_wh, _ = run_controlled_phase(ser, log_file, "CHARGE", target_ah=None)
            log_message(log_file, f"=== ИЗМЕРЕНА ПОЛНАЯ ЕМКОСТЬ (100% SoC): {full_cap_ah:.4f} Ач | Энергия: {full_chg_wh:.4f} Вт*ч ===")

            if full_cap_ah <= 0.001:
                log_message(log_file, "[КРИТИЧЕСКАЯ ОШИБКА] Измеренная емкость равна нулю. Остановка скрипта.")
                return

            # =================================================================
            # ШАГ 3: ЗАМЕР EIS ПРИ 100% SoC
            # =================================================================
            run_eis_sequence(ser, log_file, soc_percent=100, relax_before_eis_sec=eis_relax_sec)

            # =================================================================
            # ШАГ 4: СТУПЕНЧАТЫЙ РАЗРЯД С ЗАМЕРАМИ EIS НА 90%, 80%, ..., 10% SoC
            # =================================================================
            step_ah = 0.10 * full_cap_ah  # Шаг разряда = 10% от измеренной емкости
            total_stepped_dis_ah = 0.0
            total_stepped_dis_wh = 0.0

            log_message(log_file, f"\n>>> ЭТАП 3: Ступенчатый разряд (шаг 10% = {step_ah:.4f} Ач)")

            for target_soc in SOC_POINTS[1:]:
                log_message(log_file, f"\n--- Разряд до отметки {target_soc}% SoC (снять {step_ah:.4f} Ач) ---")
                d_ah, d_wh, stopped_by_ah = run_controlled_phase(
                    ser, log_file, "DISCHARGE", target_ah=step_ah
                )
                total_stepped_dis_ah += d_ah
                total_stepped_dis_wh += d_wh

                actual_soc_est = max(0.0, (1.0 - total_stepped_dis_ah / full_cap_ah) * 100.0)
                log_message(log_file, f"Снято на ступени: {d_ah:.4f} Ач | Всего снято: {total_stepped_dis_ah:.4f} Ач "
                                      f"(Расчетный SoC: {actual_soc_est:.1f}%)")

                if not stopped_by_ah:
                    log_message(log_file, f"[ПРЕДУПРЕЖДЕНИЕ] Контроллер отключил разряд по нижнему порогу напряжения раньше отметки {target_soc}%!")
                    run_eis_sequence(ser, log_file, soc_percent=int(round(actual_soc_est)), relax_before_eis_sec=eis_relax_sec)
                    break

                # Проводим EIS на достигнутой ступени SoC
                run_eis_sequence(ser, log_file, soc_percent=target_soc, relax_before_eis_sec=eis_relax_sec)

            # =================================================================
            # ШАГ 5: ЗАРЯД ДО 50% SoC И ОСТАНОВКА КОМАНДОЙ EISON
            # =================================================================
            remaining_ah = max(0.0, full_cap_ah - total_stepped_dis_ah)
            target_storage_ah = (STORAGE_TARGET_SOC / 100.0) * full_cap_ah
            charge_needed_ah = max(0.0, target_storage_ah - remaining_ah)

            log_message(log_file, f"\n>>> ЭТАП 4: Заряд до {STORAGE_TARGET_SOC}% SoC для хранения...")
            log_message(log_file, f"Текущий остаток: {remaining_ah:.4f} Ач | Цель (50%): {target_storage_ah:.4f} Ач | "
                                  f"Необходимо зарядить: {charge_needed_ah:.4f} Ач")

            if charge_needed_ah > 0.001:
                chg_50_ah, chg_50_wh, stopped_50 = run_controlled_phase(
                    ser, log_file, "CHARGE", target_ah=charge_needed_ah
                )
                log_message(log_file, f"Залито до хранения: {chg_50_ah:.4f} Ач | {chg_50_wh:.4f} Вт*ч")
                if not stopped_50:
                    send_ascii_command(ser, log_file, "eison")
            else:
                log_message(log_file, "[ИНФО] Текущий заряд уже >= 50%. Перевод в режим eison.")
                send_ascii_command(ser, log_file, "eison")

            time.sleep(1.0)
            log_message(log_file, "\n" + "=" * 70)
            log_message(log_file, "ПРОФИЛИРОВАНИЕ SoC-EIS ЗАВЕРШЕНО! БАТАРЕЯ ЗАРЯЖЕНА НА 50%, АКТИВНА КОМАНДА EISON.")
            log_message(log_file, "=" * 70)

        except KeyboardInterrupt:
            log_message(log_file, "\n[ПРЕРВАНО ПОЛЬЗОВАТЕЛЕМ] Аварийная остановка нагрузки командой eison...")
            send_ascii_command(ser, log_file, "eison")
        finally:
            stop_reading = True
            reader_thread.join(timeout=1.0)
            ser.close()
            print(f"Порт {port} закрыт. Полный лог сохранен в файл: {log_filename}")


if __name__ == "__main__":
    main()
