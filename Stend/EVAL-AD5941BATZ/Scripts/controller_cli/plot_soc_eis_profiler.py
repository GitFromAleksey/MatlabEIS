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
# Укажите конкретный файл лога или оставьте None для автоматического выбора самого свежего
LOG_FILE = None

# Включить алгоритм горизонтальной симметрии относительно R0 (точки пересечения с осью X)
APPLY_HORIZONTAL_SYMMETRY = True

# Параметр регуляризации Тихонова для расчета DRT
DRT_REG_PARAM = 0.02


def find_latest_log():
    """Находит самый свежий файл лога профилирования в текущей директории."""
    files = glob.glob("soc_eis_profile_*.txt")
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def parse_profile_log(filepath):
    """Разбирает лог-файл: извлекает телеметрию (U, I, E, SoC) и все замеры EIS по уровням SoC."""
    # Регулярные выражения с точными группами захвата
    ts_pattern = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\]")
    telem_pattern = re.compile(
        r"WorkMode:\s*(\w+),\s*bat_volt:\s*([-+]?[\d.]+),\s*bat_cur:\s*([-+]?[\d.]+),\s*power:\s*([-+]?[\d.]+)"
    )
    eis_header_pattern = re.compile(r"ЗАМЕР EIS ПРИ\s*(\d+)%\s*SoC")
    eis_freq_pattern = re.compile(
        r"Freq:\s*([\d.]+)\s*\(real,\s*image\)\s*=\s*,\s*([-+]?[\d.]+)\s*,\s*([-+]?[\d.]+)"
    )

    t_list, v_list, i_list, mode_list = [], [], [], []
    eis_datasets = {}
    current_soc = None
    start_dt = None

    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            # Извлекаем метку времени
            ts_match = ts_pattern.search(line)
            curr_dt = None
            if ts_match:
                curr_dt = datetime.strptime(ts_match.group(1), "%Y-%m-%d %H:%M:%S.%f")
                if start_dt is None:
                    start_dt = curr_dt

            # Проверяем телеметрию
            telem_match = telem_pattern.search(line)
            if telem_match and curr_dt is not None:
                elapsed_hours = (curr_dt - start_dt).total_seconds() / 3600.0
                t_list.append(elapsed_hours)
                mode_list.append(telem_match.group(1))
                v_list.append(float(telem_match.group(2)))
                i_list.append(float(telem_match.group(3)))
                continue

            # Проверяем начало блока замера EIS для конкретного SoC
            header_match = eis_header_pattern.search(line)
            if header_match:
                current_soc = int(header_match.group(1))
                eis_datasets[current_soc] = {"freq": [], "real": [], "imag": []}
                continue

            # Извлекаем точки частотного сканирования внутри активного блока SoC
            if current_soc is not None:
                freq_match = eis_freq_pattern.search(line)
                if freq_match:
                    freq = float(freq_match.group(1))
                    real = float(freq_match.group(2))
                    imag = float(freq_match.group(3))
                    if abs(real) < 1e6 and abs(imag) < 1e6:
                        eis_datasets[current_soc]["freq"].append(freq)
                        eis_datasets[current_soc]["real"].append(real)
                        eis_datasets[current_soc]["imag"].append(imag)

    # Постобработка телеметрии: расчет энергии (Вт*ч) и SoC (%)
    t_arr = np.array(t_list)
    v_arr = np.array(v_list)
    i_arr = np.array(i_list)

    ah_cum = np.zeros_like(t_arr)
    wh_cum = np.zeros_like(t_arr)

    for idx in range(1, len(t_arr)):
        dt = t_arr[idx] - t_arr[idx - 1]
        if 0 < dt < 0.1:  # защита от разрывов во время долгих пауз EIS
            # При заряде ток в телеметрии отрицательный -> увеличиваем заряд/энергию
            # При разряде ток положительный -> уменьшаем заряд/энергию
            ah_cum[idx] = ah_cum[idx - 1] - i_arr[idx] * dt
            wh_cum[idx] = wh_cum[idx - 1] - v_arr[idx] * i_arr[idx] * dt
        else:
            ah_cum[idx] = ah_cum[idx - 1]
            wh_cum[idx] = wh_cum[idx - 1]

    # Привязываем минимум после предварительного разряда к 0% SoC и 0 Вт*ч
    min_ah = np.min(ah_cum)
    ah_shifted = ah_cum - min_ah
    max_ah = np.max(ah_shifted)
    soc_arr = (ah_shifted / max_ah * 100.0) if max_ah > 0 else np.zeros_like(ah_shifted)

    min_wh = np.min(wh_cum)
    wh_shifted = wh_cum - min_wh

    # Постобработка каждого спектра EIS
    processed_eis = {}
    for soc, data in sorted(eis_datasets.items(), reverse=True):
        if len(data["freq"]) == 0:
            continue
        f_arr = np.array(data["freq"])
        re_arr = np.array(data["real"])
        im_arr = np.array(data["imag"])

        # Сортировка по возрастанию частоты
        sort_idx = np.argsort(f_arr)
        f_arr = f_arr[sort_idx]
        re_arr = re_arr[sort_idx]
        im_arr = im_arr[sort_idx]

        # Алгоритм горизонтальной симметрии относительно точки R0 (Im(Z) ≈ 0)
        if APPLY_HORIZONTAL_SYMMETRY:
            Z = re_arr + 1j * im_arr
            zero_idx = np.argmin(np.abs(im_arr))
            R0 = re_arr[zero_idx]
            Z_sym = R0 - np.conj(Z - R0)
            re_arr = Z_sym.real
            im_arr = Z_sym.imag

        processed_eis[soc] = {
            "freq": f_arr,
            "real": re_arr,
            "imag": im_arr,
            "mag": np.sqrt(re_arr**2 + im_arr**2),
            "phase": np.degrees(np.arctan2(im_arr, re_arr)),
        }

    telemetry_data = {
        "time_h": t_arr,
        "volt": v_arr,
        "cur": i_arr,
        "energy_wh": wh_shifted,
        "soc": soc_arr,
    }
    return telemetry_data, processed_eis


def calculate_drt(frequencies, imag_parts, reg_param=0.02):
    """Вычисляет спектр DRT методом регуляризации Тихонова + NNLS."""
    omega = 2.0 * np.pi * frequencies
    tau_min = 1.0 / np.max(omega)
    tau_max = 1.0 / np.min(omega)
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
    filepath = LOG_FILE if LOG_FILE else find_latest_log()
    if not filepath or not os.path.exists(filepath):
        print("[ОШИБКА] Файл лога не найден! Укажите имя файла в переменной LOG_FILE.")
        sys.exit(1)

    print(f"Чтение и анализ файла: {filepath}...")
    telem, eis_dict = parse_profile_log(filepath)

    if not eis_dict:
        print("[ОШИБКА] В лог-файле не найдены данные измерений EIS.")
        sys.exit(1)

    print(f"Успешно загружено спектров EIS: {len(eis_dict)} шт. (уровни SoC: {list(eis_dict.keys())}%)")
    if APPLY_HORIZONTAL_SYMMETRY:
        print("Применена горизонтальная симметрия импеданса относительно R0 (Im(Z) ≈ 0).")

    soc_keys = sorted(eis_dict.keys(), reverse=True)
    colors = plt.cm.viridis(np.linspace(0, 0.95, len(soc_keys)))

    # =========================================================================
    # ОКНО 1: Телеметрия профилирования (Напряжение, Ток, Энергия, SoC)
    # =========================================================================
    if len(telem["time_h"]) > 0:
        fig1, (ax1, ax2, ax3, ax4) = plt.subplots(4, 1, figsize=(11, 10), sharex=True)
        fig1.canvas.manager.set_window_title("1. Телеметрия профилирования батареи")

        ax1.plot(telem["time_h"], telem["volt"], color="tab:blue", lw=1.5)
        ax1.set_ylabel("Напряжение (В)", fontsize=10, fontweight="bold")
        ax1.set_title(f"Телеметрия эксперимента ({os.path.basename(filepath)})", fontsize=12)
        ax1.grid(True, linestyle=":", alpha=0.7)

        ax2.plot(telem["time_h"], telem["cur"], color="tab:red", lw=1.5)
        ax2.axhline(0, color="black", lw=0.8, ls="--")
        ax2.set_ylabel("Ток (А)", fontsize=10, fontweight="bold")
        ax2.grid(True, linestyle=":", alpha=0.7)

        ax3.plot(telem["time_h"], telem["energy_wh"], color="tab:green", lw=1.5)
        ax3.fill_between(telem["time_h"], 0, telem["energy_wh"], color="tab:green", alpha=0.15)
        ax3.set_ylabel("Энергия (Вт·ч)", fontsize=10, fontweight="bold")
        ax3.grid(True, linestyle=":", alpha=0.7)

        ax4.plot(telem["time_h"], telem["soc"], color="tab:purple", lw=1.8)
        ax4.set_ylabel("SoC (%)", fontsize=10, fontweight="bold")
        ax4.set_xlabel("Время с начала эксперимента (часы)", fontsize=11)
        ax4.set_ylim(-5, 105)
        ax4.grid(True, linestyle=":", alpha=0.7)

        fig1.tight_layout()

    # =========================================================================
    # ОКНО 2: Семейство годографов Найквиста для всех SoC
    # =========================================================================
    fig2, ax_nq = plt.subplots(figsize=(10, 8))
    fig2.canvas.manager.set_window_title("2. Семейство годографов Найквиста (SoC 100% - 10%)")

    for idx, soc in enumerate(soc_keys):
        d = eis_dict[soc]
        ax_nq.plot(
            d["real"],
            d["imag"],
            marker="o",
            markersize=3.5,
            lw=1.5,
            color=colors[idx],
            label=f"SoC {soc}%",
        )

    ax_nq.invert_yaxis()
    ax_nq.axhline(0, color="black", lw=0.8, ls="--")
    ax_nq.grid(True, linestyle=":", alpha=0.7)
    ax_nq.set_xlabel("Re(Z), мОм", fontsize=12)
    ax_nq.set_ylabel("-Im(Z), мОм (Емкостная составляющая сверху)", fontsize=12)
    sym_label = " [Симметрия по R0]" if APPLY_HORIZONTAL_SYMMETRY else ""
    ax_nq.set_title(f"Семейство годографов Найквиста по уровням SoC{sym_label}", fontsize=13)
    ax_nq.legend(loc="best", ncol=2, fontsize=9)
    ax_nq.axis("equal")
    fig2.tight_layout()

    # =========================================================================
    # ОКНО 3: Семейство диаграмм Боде для всех SoC
    # =========================================================================
    fig3, (bx1, bx2, bx3, bx4) = plt.subplots(4, 1, figsize=(11, 11), sharex=True)
    fig3.canvas.manager.set_window_title("3. Семейство диаграмм Боде (SoC 100% - 10%)")

    for idx, soc in enumerate(soc_keys):
        d = eis_dict[soc]
        c = colors[idx]
        lbl = f"SoC {soc}%"
        bx1.plot(d["freq"], d["mag"], color=c, lw=1.3, label=lbl)
        bx2.plot(d["freq"], d["real"], color=c, lw=1.3)
        bx3.plot(d["freq"], d["imag"], color=c, lw=1.3)
        bx4.plot(d["freq"], d["phase"], color=c, lw=1.3)

    bx1.set_ylabel("|Z|, мОм", fontsize=10, fontweight="bold")
    bx1.set_title("Семейство диаграмм Боде по уровням SoC", fontsize=13)
    bx1.legend(loc="upper right", ncol=5, fontsize=8)
    bx1.grid(True, which="both", ls=":", alpha=0.7)

    bx2.set_ylabel("Re(Z), мОм", fontsize=10, fontweight="bold")
    bx2.grid(True, which="both", ls=":", alpha=0.7)

    bx3.set_ylabel("Im(Z), мОм", fontsize=10, fontweight="bold")
    bx3.axhline(0, color="black", lw=0.8, ls="--")
    bx3.grid(True, which="both", ls=":", alpha=0.7)

    bx4.set_ylabel("Фаза (град.)", fontsize=10, fontweight="bold")
    bx4.set_xlabel("Частота (Гц)", fontsize=11)
    bx4.set_xscale("log")
    bx4.grid(True, which="both", ls=":", alpha=0.7)
    fig3.tight_layout()

    # =========================================================================
    # ОКНО 4: Семейство спектров DRT (Временная и Частотная области)
    # =========================================================================
    fig4, (dx1, dx2) = plt.subplots(2, 1, figsize=(11, 9))
    fig4.canvas.manager.set_window_title("4. Семейство спектров DRT (Время и Частота)")

    for idx, soc in enumerate(soc_keys):
        d = eis_dict[soc]
        tau_grid, drt_vals = calculate_drt(d["freq"], d["imag"], reg_param=DRT_REG_PARAM)
        freq_grid = 1.0 / (2.0 * np.pi * tau_grid)
        c = colors[idx]
        lbl = f"SoC {soc}%"

        dx1.plot(tau_grid, drt_vals, color=c, lw=1.6, label=lbl)
        dx2.plot(freq_grid, drt_vals, color=c, lw=1.6, label=lbl)

    dx1.set_xscale("log")
    dx1.set_xlabel("Время релаксации τ (секунды)", fontsize=11)
    dx1.set_ylabel("Интенсивность DRT, мОм", fontsize=10, fontweight="bold")
    dx1.set_title("Спектры DRT во временной области (Метод Тихонова)", fontsize=12)
    dx1.legend(loc="best", ncol=2, fontsize=9)
    dx1.grid(True, which="both", ls=":", alpha=0.7)

    dx2.set_xscale("log")
    dx2.set_xlabel("Характеристическая частота f = 1 / (2πτ) (Гц)", fontsize=11)
    dx2.set_ylabel("Интенсивность DRT, мОм", fontsize=10, fontweight="bold")
    dx2.set_title("Спектры DRT в частотной области", fontsize=12)
    dx2.legend(loc="best", ncol=2, fontsize=9)
    dx2.grid(True, which="both", ls=":", alpha=0.7)

    fig4.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
