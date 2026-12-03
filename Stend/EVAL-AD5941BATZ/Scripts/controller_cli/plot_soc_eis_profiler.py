import re
import glob
import os
import sys
from datetime import datetime
import numpy as np
import matplotlib.pyplot as plt
from scipy.optimize import lsq_linear

# =========================================================================
# НАСТРОЙКИ
# =========================================================================
# Укажите точное имя вашего файла лога.
# Если оставить None, скрипт автоматически найдет самый свежий файл soc_eis_profile_*.txt
LOG_FILE = None

# Параметр регуляризации Тихонова (лямбда) для расчета DRT
DRT_REG_PARAM = 0.02

# =========================================================================
# РЕГУЛЯРНЫЕ ВЫРАЖЕНИЯ ДЛЯ ПАРСИНГА ЛОГА
# =========================================================================
# Метка времени в начале строки: [2026-12-03 00:45:36.393]
TIME_PATTERN = re.compile(r"^\[(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})\]")

# Пакет телеметрии: WorkMode: WM_DISCHARGE, bat_volt: 3.893, bat_cur: 0.967, power: 3.815
TELEMETRY_PATTERN = re.compile(
    r"WorkMode:\s*(\w+),\s*bat_volt:\s*([-+]?[\d.]+),\s*bat_cur:\s*([-+]?[\d.]+),\s*power:\s*([-+]?[\d.]+)"
)

# Начало блока замера EIS: ******************** ЗАМЕР EIS ПРИ 100% SoC ********************
EIS_HEADER_PATTERN = re.compile(r"ЗАМЕР EIS ПРИ\s+(\d+)%\s+SoC")

# Завершение блока EIS
EIS_END_PATTERN = re.compile(r"EIS ПРИ\s+\d+%\s+SoC\s+УСПЕШНО ЗАВЕРШЕН")

# Строка результатов EIS: Freq: 1.000000 (real, image) = ,22.974966 , -3.945431 ,mOhm
EIS_DATA_PATTERN = re.compile(
    r"Freq:\s*([\d.]+)\s*\(real,\s*image\)\s*=\s*,\s*([-+]?[\d.]+)\s*,\s*([-+]?[\d.]+)"
)

# Итог измеренной емкости: ИЗМЕРЕНА ПОЛНАЯ ЕМКОСТЬ (100% SoC): 2.6646 Ач
FULL_CAP_PATTERN = re.compile(r"ИЗМЕРЕНА ПОЛНАЯ ЕМКОСТЬ \(100% SoC\):\s*([\d.]+)\s*Ач")


def find_log_file(specified_file):
    if specified_file and os.path.exists(specified_file):
        return specified_file
    files = sorted(glob.glob("soc_eis_profile_*.txt"), reverse=True)
    if files:
        return files[0]
    return None


def parse_log(filepath):
    telem_times = []
    telem_modes = []
    telem_volts = []
    telem_curs = []
    telem_powers = []

    eis_datasets = {}  # {soc_int: {"freq": [], "real": [], "imag": []}}
    current_eis_soc = None
    full_capacity_ah = None
    cal_charge_start_idx = None
    cal_charge_end_idx = None

    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line_clean = line.strip()
            if not line_clean:
                continue

            # 1. Ищем полную измеренную емкость
            cap_match = FULL_CAP_PATTERN.search(line_clean)
            if cap_match:
                full_capacity_ah = float(cap_match.group(1))

            # 2. Отслеживаем маркеры калибровочного заряда для точной привязки 0% -> 100% SoC
            if "ЭТАП 2: Полный заряд" in line_clean:
                cal_charge_start_idx = len(telem_times)
            elif "ИЗМЕРЕНА ПОЛНАЯ ЕМКОСТЬ" in line_clean:
                cal_charge_end_idx = len(telem_times)

            # 3. Проверяем заголовок блока EIS
            header_match = EIS_HEADER_PATTERN.search(line_clean)
            if header_match:
                current_eis_soc = int(header_match.group(1))
                eis_datasets[current_eis_soc] = {"freq": [], "real": [], "imag": []}
                continue

            if EIS_END_PATTERN.search(line_clean):
                current_eis_soc = None
                continue

            # 4. Если мы внутри блока EIS, парсим частоты
            if current_eis_soc is not None:
                eis_match = EIS_DATA_PATTERN.search(line_clean)
                if eis_match:
                    freq = float(eis_match.group(1))
                    real = float(eis_match.group(2))
                    imag = float(eis_match.group(3))
                    if abs(real) < 1e6 and abs(imag) < 1e6:
                        eis_datasets[current_eis_soc]["freq"].append(freq)
                        eis_datasets[current_eis_soc]["real"].append(real)
                        eis_datasets[current_eis_soc]["imag"].append(imag)

            # 5. Парсим телеметрию
            t_match = TIME_PATTERN.search(line_clean)
            tel_match = TELEMETRY_PATTERN.search(line_clean)
            if t_match and tel_match:
                dt_obj = datetime.strptime(t_match.group(1), "%Y-%m-%d %H:%M:%S.%f")
                mode = tel_match.group(1)
                volt = float(tel_match.group(2))
                cur = float(tel_match.group(3))
                power = float(tel_match.group(4))

                telem_times.append(dt_obj)
                telem_modes.append(mode)
                telem_volts.append(volt)
                telem_curs.append(cur)
                telem_powers.append(power)

    # Конвертация телеметрии в numpy и расчет SoC
    telem_data = None
    if telem_times:
        t0 = telem_times[0]
        hours = np.array([(t - t0).total_seconds() / 3600.0 for t in telem_times])
        volts = np.array(telem_volts)
        curs = np.array(telem_curs)
        powers = np.array(telem_powers)

        # Кулонометрическое восстановление заряда Q (Ач)
        # В логе разряд > 0, заряд < 0. Поэтому dQ_stored = -I * dt
        q_ah = np.zeros(len(hours))
        for i in range(1, len(hours)):
            dt = hours[i] - hours[i - 1]
            # Защита от больших разрывов во время сканирования EIS (когда ток = 0)
            if dt < 0.05 and telem_modes[i] in ("WM_CHARGE", "WM_DISCHARGE"):
                q_ah[i] = q_ah[i - 1] - curs[i] * dt
            else:
                q_ah[i] = q_ah[i - 1]

        # Привязываем ноль емкости к окончанию предварительного разряда (началу Этапа 2)
        if cal_charge_start_idx is not None and cal_charge_start_idx < len(q_ah):
            q_ah = q_ah - q_ah[cal_charge_start_idx]

        # Если полная емкость не распарсилась из заголовка, берем пик после калибровочного заряда
        if full_capacity_ah is None or full_capacity_ah <= 0:
            if cal_charge_end_idx is not None and cal_charge_end_idx > 0:
                full_capacity_ah = q_ah[cal_charge_end_idx - 1]
            else:
                full_capacity_ah = max(np.max(q_ah), 1.0)

        soc = np.clip((q_ah / full_capacity_ah) * 100.0, 0.0, 105.0)

        telem_data = {
            "hours": hours,
            "modes": telem_modes,
            "volts": volts,
            "curs": curs,
            "powers": powers,
            "soc": soc,
            "full_cap": full_capacity_ah
        }

    # Фильтруем пустые наборы EIS и сортируем по возрастанию частоты
    valid_eis = {}
    for soc_val, d in eis_datasets.items():
        if len(d["freq"]) > 0:
            f_arr = np.array(d["freq"])
            r_arr = np.array(d["real"])
            i_arr = np.array(d["imag"])
            idx = np.argsort(f_arr)
            valid_eis[soc_val] = {
                "freq": f_arr[idx],
                "real": r_arr[idx],
                "imag": i_arr[idx]
            }

    return telem_data, valid_eis


def calculate_drt(frequencies, imag_parts, reg_param=0.02):
    """Расчет DRT методом регуляризации Тихонова + NNLS по полному диапазону частот."""
    omega = 2 * np.pi * frequencies
    tau_min = 1.0 / max(omega)
    tau_max = 1.0 / min(omega)
    tau_grid = np.logspace(np.log10(tau_min), np.log10(tau_max), 80)

    n_freq = len(frequencies)
    n_tau = len(tau_grid)

    A = np.zeros((n_freq, n_tau))
    for i, w in enumerate(omega):
        for j, t in enumerate(tau_grid):
            A[i, j] = -(w * t) / (1.0 + (w * t) ** 2)

    A_reg = np.vstack([A, reg_param * np.eye(n_tau)])
    b_reg = np.concatenate([imag_parts, np.zeros(n_tau)])

    res = lsq_linear(A_reg, b_reg, bounds=(0, np.inf))
    return tau_grid, res.x


def main():
    filepath = find_log_file(LOG_FILE)
    if not filepath:
        print("[ОШИБКА] Файл лога не найден! Укажите имя файла в переменной LOG_FILE.")
        sys.exit(1)

    print(f"Чтение и анализ лог-файла: {filepath} ...")
    telem, eis_dict = parse_log(filepath)

    if not eis_dict:
        print("[ОШИБКА] В лог-файле не найдены данные измерений EIS.")
        sys.exit(1)

    soc_keys = sorted(eis_dict.keys(), reverse=True)
    print(f"Успешно загружены спектры EIS для {len(soc_keys)} точек SoC: {soc_keys}%")

    # Цветовая палитра от 100% (синий/зеленый) до 10% (красный)
    cmap = plt.get_cmap("turbo")
    colors = {soc: cmap(i / max(1, len(soc_keys) - 1)) for i, soc in enumerate(soc_keys)}

    # =========================================================================
    # ОКНО 1: Телеметрия эксперимента (U, I, P, SoC от времени)
    # =========================================================================
    if telem is not None:
        fig1, (ax1, ax2, ax3, ax4) = plt.subplots(4, 1, figsize=(12, 10), sharex=True)
        fig1.canvas.manager.set_window_title("1. Телеметрия циклирования (U, I, P, SoC)")

        h = telem["hours"]

        ax1.plot(h, telem["volts"], color="tab:blue", lw=1.2)
        ax1.set_ylabel("Напряжение, В", fontsize=10, fontweight="bold")
        ax1.set_title(f"Профиль эксперимента (Емкость 100% = {telem['full_cap']:.4f} Ач)", fontsize=13)
        ax1.grid(True, linestyle=":", alpha=0.7)

        ax2.plot(h, telem["curs"], color="tab:red", lw=1.2)
        ax2.axhline(0, color="black", lw=0.7, ls="--")
        ax2.set_ylabel("Ток, А (+разряд / -заряд)", fontsize=10, fontweight="bold")
        ax2.grid(True, linestyle=":", alpha=0.7)

        ax3.plot(h, telem["powers"], color="tab:purple", lw=1.2)
        ax3.axhline(0, color="black", lw=0.7, ls="--")
        ax3.set_ylabel("Мощность, Вт", fontsize=10, fontweight="bold")
        ax3.grid(True, linestyle=":", alpha=0.7)

        ax4.plot(h, telem["soc"], color="tab:green", lw=1.5)
        ax4.set_ylabel("SoC, %", fontsize=10, fontweight="bold")
        ax4.set_xlabel("Время эксперимента (часы)", fontsize=11)
        ax4.set_ylim(-5, 105)
        ax4.grid(True, linestyle=":", alpha=0.7)

        fig1.tight_layout()

    # =========================================================================
    # ОКНО 2: Семейство годографов Найквиста
    # =========================================================================
    fig2, ax_nyq = plt.subplots(figsize=(10, 8))
    fig2.canvas.manager.set_window_title("2. Семейство годографов Найквиста (SoC 100% -> 10%)")

    for soc in soc_keys:
        data = eis_dict[soc]
        ax_nyq.plot(
            data["real"],
            data["imag"],
            marker="o",
            markersize=3.5,
            lw=1.5,
            color=colors[soc],
            label=f"SoC {soc}%"
        )

    ax_nyq.set_title("Семейство годографов Найквиста при разных уровнях SoC", fontsize=14)
    ax_nyq.set_xlabel("Re(Z), мОм", fontsize=12)
    ax_nyq.set_ylabel("-Im(Z), мОм (Емкостная составляющая сверху)", fontsize=12)
    ax_nyq.invert_yaxis()
    ax_nyq.axhline(0, color="black", lw=0.8, ls="--")
    ax_nyq.axvline(0, color="black", lw=0.8, ls="--")
    ax_nyq.grid(True, linestyle=":", alpha=0.6)
    ax_nyq.axis("equal")
    ax_nyq.legend(title="Уровень заряда", loc="best", fontsize=9)
    fig2.tight_layout()

    # =========================================================================
    # ОКНО 3: Семейство диаграмм Боде (|Z|, Re, Im, Фаза)
    # =========================================================================
    fig3, (b_ax1, b_ax2, b_ax3, b_ax4) = plt.subplots(4, 1, figsize=(11, 12), sharex=True)
    fig3.canvas.manager.set_window_title("3. Семейство диаграмм Боде")

    for soc in soc_keys:
        data = eis_dict[soc]
        freq = data["freq"]
        real = data["real"]
        imag = data["imag"]
        mag = np.sqrt(real ** 2 + imag ** 2)
        phase = np.degrees(np.arctan2(imag, real))
        c = colors[soc]
        lbl = f"SoC {soc}%"

        b_ax1.plot(freq, mag, marker=".", markersize=3, lw=1.2, color=c, label=lbl)
        b_ax2.plot(freq, real, marker=".", markersize=3, lw=1.2, color=c)
        b_ax3.plot(freq, imag, marker=".", markersize=3, lw=1.2, color=c)
        b_ax4.plot(freq, phase, marker=".", markersize=3, lw=1.2, color=c)

    b_ax1.set_title("Семейство расширенных диаграмм Боде (100% -> 10% SoC)", fontsize=14)
    b_ax1.set_ylabel("Модуль |Z|, мОм", fontsize=10)
    b_ax1.grid(True, which="both", ls=":", alpha=0.6)
    b_ax1.legend(loc="upper right", ncol=2, fontsize=8)

    b_ax2.set_ylabel("Re(Z), мОм", fontsize=10)
    b_ax2.grid(True, which="both", ls=":", alpha=0.6)

    b_ax3.set_ylabel("Im(Z), мОм", fontsize=10)
    b_ax3.axhline(0, color="black", lw=0.7, ls="--")
    b_ax3.grid(True, which="both", ls=":", alpha=0.6)

    b_ax4.set_ylabel("Фаза, град", fontsize=10)
    b_ax4.set_xlabel("Частота (Гц, логарифмическая шкала)", fontsize=11)
    b_ax4.axhline(0, color="black", lw=0.7, ls="--")
    b_ax4.set_xscale("log")
    b_ax4.grid(True, which="both", ls=":", alpha=0.6)

    fig3.tight_layout()

    # =========================================================================
    # ОКНО 4: Семейство спектров DRT (Метод Тихонова)
    # =========================================================================
    fig4, ax_drt = plt.subplots(figsize=(11, 7))
    fig4.canvas.manager.set_window_title("4. Семейство спектров DRT (Распределение времен релаксации)")

    for soc in soc_keys:
        data = eis_dict[soc]
        tau_grid, drt_vals = calculate_drt(data["freq"], data["imag"], reg_param=DRT_REG_PARAM)
        ax_drt.plot(
            tau_grid,
            drt_vals,
            lw=1.8,
            color=colors[soc],
            label=f"SoC {soc}%"
        )

    ax_drt.set_xscale("log")
    ax_drt.set_title(f"Спектры DRT по уровням SoC (Регуляризация Тихонова, λ={DRT_REG_PARAM})", fontsize=13)
    ax_drt.set_xlabel("Время релаксации τ (секунды, логарифмическая шкала)", fontsize=11)
    ax_drt.set_ylabel("Интенсивность DRT g(τ), мОм", fontsize=11)
    ax_drt.grid(True, which="both", linestyle=":", alpha=0.6)
    ax_drt.legend(title="Уровень заряда", loc="best", fontsize=9)
    fig4.tight_layout()

    print("Построение графиков завершено. Закройте окна графиков для выхода из программы.")
    plt.show()


if __name__ == "__main__":
    main()
