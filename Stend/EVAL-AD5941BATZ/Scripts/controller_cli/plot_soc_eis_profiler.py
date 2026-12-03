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
# Укажите имя файла лога или оставьте None для автоматического выбора самого свежего
LOG_FILE = None

# Параметр регуляризации Тихонова для DRT (чем больше, тем более гладкие пики)
DRT_REG_PARAM = 0.02


def find_latest_log():
    files = glob.glob("soc_eis_profile_*.txt")
    if not files:
        return None
    files.sort(key=os.path.getmtime, reverse=True)
    return files[0]


def parse_log_file(filepath):
    """Разбирает лог-файл: извлекает телеметрию во времени и спектры EIS по уровням SoC."""
    tel_timestamps = []
    tel_modes = []
    tel_volts = []
    tel_curs = []
    tel_powers = []

    eis_datasets = {}  # {soc_int: {"freq": [], "real": [], "imag": []}}
    current_eis_soc = None
    in_bat_measure = False

    # Регулярные выражения с явными группами захвата
    re_time = re.compile(r"^\[(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})\]")
    re_tel = re.compile(
        r"WorkMode:\s*(\w+),\s*bat_volt:\s*([-+]?[\d.]+),\s*bat_cur:\s*([-+]?[\d.]+),\s*power:\s*([-+]?[\d.]+)"
    )
    re_soc_header = re.compile(r"ЗАМЕР EIS ПРИ\s*(\d+)%\s*SoC")
    re_eis_freq = re.compile(
        r"Freq:\s*([\d.]+)\s*\(real,\s*image\)\s*=\s*,\s*([-+]?[\d.]+)\s*,\s*([-+]?[\d.]+)"
    )

    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line_clean = line.strip()
            if not line_clean:
                continue

            # 1. Извлекаем временную метку строки
            t_match = re_time.search(line_clean)
            dt_obj = None
            if t_match:
                try:
                    dt_obj = datetime.strptime(t_match.group(1), "%Y-%m-%d %H:%M:%S.%f")
                except ValueError:
                    pass

            # 2. Проверяем телеметрию (U, I, P, WorkMode)
            tel_match = re_tel.search(line_clean)
            if tel_match and dt_obj is not None:
                tel_timestamps.append(dt_obj)
                tel_modes.append(tel_match.group(1))
                tel_volts.append(float(tel_match.group(2)))
                tel_curs.append(float(tel_match.group(3)))
                tel_powers.append(float(tel_match.group(4)))

            # 3. Отслеживаем заголовок блока EIS для конкретного SoC
            soc_match = re_soc_header.search(line_clean)
            if soc_match:
                current_eis_soc = int(soc_match.group(1))
                if current_eis_soc not in eis_datasets:
                    eis_datasets[current_eis_soc] = {"freq": [], "real": [], "imag": []}
                in_bat_measure = False
                continue

            # 4. Отслеживаем границы непосредственно замера батареи (игнорируя RcalVolt калибровки)
            if "BatMeasureStart" in line_clean:
                in_bat_measure = True
                continue
            if "BatMeasureStop" in line_clean:
                in_bat_measure = False
                continue

            # 5. Считываем точки импеданса батареи
            if in_bat_measure and current_eis_soc is not None:
                eis_match = re_eis_freq.search(line_clean)
                if eis_match:
                    freq = float(eis_match.group(1))
                    real = float(eis_match.group(2))
                    imag = float(eis_match.group(3))

                    if abs(real) <= 1e6 and abs(imag) <= 1e6:
                        eis_datasets[current_eis_soc]["freq"].append(freq)
                        eis_datasets[current_eis_soc]["real"].append(real)
                        eis_datasets[current_eis_soc]["imag"].append(imag)

    # Конвертируем и сортируем данные EIS по возрастанию частоты
    cleaned_eis = {}
    for soc, data in eis_datasets.items():
        if len(data["freq"]) > 0:
            f_arr = np.array(data["freq"])
            r_arr = np.array(data["real"])
            i_arr = np.array(data["imag"])
            idx = np.argsort(f_arr)
            cleaned_eis[soc] = {
                "freq": f_arr[idx],
                "real": r_arr[idx],
                "imag": i_arr[idx],
            }

    tel_data = {
        "time": tel_timestamps,
        "mode": tel_modes,
        "volt": np.array(tel_volts),
        "cur": np.array(tel_curs),
        "power": np.array(tel_powers),
    }

    return tel_data, cleaned_eis


def reconstruct_soc_curve(tel_data):
    """Кулонометрически восстанавливает кривую SoC (%) по всему времени эксперимента."""
    times = tel_data["time"]
    modes = tel_data["mode"]
    curs = tel_data["cur"]

    n = len(times)
    if n == 0:
        return np.array([]), np.array([])

    t_hours = np.array([(t - times[0]).total_seconds() / 3600.0 for t in times])
    q_ah = np.zeros(n)

    # Интегрируем заряд (при WM_CHARGE ток отрицательный -> емкость растет, при WM_DISCHARGE положительный -> падает)
    for i in range(1, n):
        dt = t_hours[i] - t_hours[i - 1]
        if 0 < dt < 0.05:  # Игнорируем длительные разрывы телеметрии во время EIS/calib
            if modes[i] == "WM_CHARGE":
                q_ah[i] = q_ah[i - 1] + abs(curs[i]) * dt
            elif modes[i] == "WM_DISCHARGE":
                q_ah[i] = q_ah[i - 1] - abs(curs[i]) * dt
            else:
                q_ah[i] = q_ah[i - 1]
        else:
            q_ah[i] = q_ah[i - 1]

    # Находим минимум (конец начального разряда = 0% SoC) и максимум (конец калибровочного заряда = 100% SoC)
    q_min = np.min(q_ah)
    q_max = np.max(q_ah)
    full_cap = q_max - q_min

    if full_cap > 0.01:
        soc_pct = ((q_ah - q_min) / full_cap) * 100.0
    else:
        soc_pct = np.zeros(n)

    return t_hours, soc_pct


def compute_drt(frequencies, imag_parts, reg_param=0.02):
    """Вычисляет спектр DRT методом регуляризации Тихонова + NNLS без обрезки частот."""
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
    filepath = LOG_FILE if LOG_FILE else find_latest_log()
    if not filepath or not os.path.exists(filepath):
        print("[ОШИБКА] Файл лога не найден. Укажите имя файла в переменной LOG_FILE.")
        sys.exit(1)

    print(f"Чтение и анализ файла: {filepath}...")
    tel_data, eis_datasets = parse_log_file(filepath)

    if not eis_datasets:
        print("[ОШИБКА] В лог-файле не найдены данные измерений EIS.")
        sys.exit(1)

    sorted_socs = sorted(eis_datasets.keys(), reverse=True)
    print(f"Успешно загружены спектры EIS для {len(sorted_socs)} уровней SoC: {sorted_socs}%")

    # Цветовая палитра для кривых SoC (от 100% к 10%)
    cmap = plt.get_cmap("jet_r")
    colors = {soc: cmap(i / max(1, len(sorted_socs) - 1)) for i, soc in enumerate(sorted_socs)}

    # =====================================================================
    # ОКНО 1: Телеметрия эксперимента (U, I, P, SoC от времени)
    # =====================================================================
    if len(tel_data["time"]) > 0:
        t_hours, soc_curve = reconstruct_soc_curve(tel_data)
        fig1, (ax_u, ax_i, ax_p, ax_soc) = plt.subplots(4, 1, figsize=(12, 10), sharex=True)
        fig1.canvas.manager.set_window_title("1. Телеметрия: U, I, P, SoC")

        ax_u.plot(t_hours, tel_data["volt"], color="tab:blue", lw=1.2)
        ax_u.set_ylabel("Напряжение\nU (В)", fontsize=10, fontweight="bold")
        ax_u.grid(True, linestyle=":", alpha=0.7)
        ax_u.set_title(f"Телеметрия профилирования батареи ({os.path.basename(filepath)})", fontsize=12)

        ax_i.plot(t_hours, tel_data["cur"], color="tab:red", lw=1.2)
        ax_i.axhline(0, color="black", lw=0.7, linestyle="--")
        ax_i.set_ylabel("Ток\nI (А)", fontsize=10, fontweight="bold")
        ax_i.grid(True, linestyle=":", alpha=0.7)

        ax_p.plot(t_hours, tel_data["power"], color="tab:green", lw=1.2)
        ax_p.axhline(0, color="black", lw=0.7, linestyle="--")
        ax_p.set_ylabel("Мощность\nP (Вт)", fontsize=10, fontweight="bold")
        ax_p.grid(True, linestyle=":", alpha=0.7)

        ax_soc.plot(t_hours, soc_curve, color="tab:purple", lw=1.5)
        ax_soc.set_ylabel("Расчетный\nSoC (%)", fontsize=10, fontweight="bold")
        ax_soc.set_xlabel("Время от начала эксперимента (часы)", fontsize=11)
        ax_soc.set_ylim(-5, 105)
        ax_soc.grid(True, linestyle=":", alpha=0.7)

        fig1.tight_layout()

    # =====================================================================
    # ОКНО 2: Семейство годографов Найквиста
    # =====================================================================
    fig2, ax_nyq = plt.subplots(figsize=(10, 8))
    fig2.canvas.manager.set_window_title("2. Семейство годографов Найквиста")

    for soc in sorted_socs:
        d = eis_datasets[soc]
        ax_nyq.plot(
            d["real"],
            d["imag"],
            marker="o",
            markersize=3.5,
            lw=1.5,
            color=colors[soc],
            label=f"SoC {soc}%"
        )

    # Подписываем опорные частоты для кривой 100% SoC
    ref_d = eis_datasets[sorted_socs[0]]
    for idx in [0, 8, 16, 24, 32, 36, len(ref_d["freq"]) - 1]:
        if idx < len(ref_d["freq"]):
            f_val = ref_d["freq"][idx]
            f_lbl = f"{f_val/1000:.1f} кГц" if f_val >= 1000 else f"{f_val:.1f} Гц"
            ax_nyq.annotate(
                f_lbl,
                xy=(ref_d["real"][idx], ref_d["imag"][idx]),
                xytext=(5, 5),
                textcoords="offset points",
                fontsize=7.5,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", alpha=0.7, ec="gray", lw=0.5)
            )

    ax_nyq.invert_yaxis()
    ax_nyq.axhline(0, color="black", lw=0.8, linestyle="--")
    ax_nyq.axvline(0, color="black", lw=0.8, linestyle="--")
    ax_nyq.set_xlabel("Re(Z), мОм", fontsize=12)
    ax_nyq.set_ylabel("-Im(Z), мОм (Емкостная составляющая сверху)", fontsize=12)
    ax_nyq.set_title("Семейство диаграмм Найквиста при разных уровнях SoC", fontsize=13)
    ax_nyq.grid(True, linestyle=":", alpha=0.7)
    ax_nyq.axis("equal")
    ax_nyq.legend(title="Уровень заряда", loc="best", ncol=2, fontsize=9)
    fig2.tight_layout()

    # =====================================================================
    # ОКНО 3: Семейство диаграмм Боде (|Z|, Re, Im, Фаза)
    # =====================================================================
    fig3, (ax_mag, ax_re, ax_im, ax_ph) = plt.subplots(4, 1, figsize=(11, 12), sharex=True)
    fig3.canvas.manager.set_window_title("3. Семейство диаграмм Боде")

    for soc in sorted_socs:
        d = eis_datasets[soc]
        f = d["freq"]
        mag = np.sqrt(d["real"] ** 2 + d["imag"] ** 2)
        ph = np.degrees(np.arctan2(d["imag"], d["real"]))
        c = colors[soc]

        ax_mag.plot(f, mag, lw=1.3, color=c, label=f"{soc}%")
        ax_re.plot(f, d["real"], lw=1.3, color=c)
        ax_im.plot(f, d["imag"], lw=1.3, color=c)
        ax_ph.plot(f, ph, lw=1.3, color=c)

    ax_mag.set_ylabel("Модуль |Z|, мОм", fontsize=10)
    ax_mag.set_title("Семейство расширенных диаграмм Боде по уровням SoC", fontsize=13)
    ax_mag.grid(True, which="both", linestyle=":", alpha=0.7)
    ax_mag.legend(title="SoC", loc="upper right", ncol=5, fontsize=8)

    ax_re.set_ylabel("Re(Z), мОм", fontsize=10)
    ax_re.grid(True, which="both", linestyle=":", alpha=0.7)

    ax_im.axhline(0, color="black", lw=0.7, linestyle="--")
    ax_im.set_ylabel("Im(Z), мОм", fontsize=10)
    ax_im.grid(True, which="both", linestyle=":", alpha=0.7)

    ax_ph.axhline(0, color="black", lw=0.7, linestyle="--")
    ax_ph.set_ylabel("Фаза (градусы)", fontsize=10)
    ax_ph.set_xlabel("Частота (Гц)", fontsize=11)
    ax_ph.set_xscale("log")
    ax_ph.grid(True, which="both", linestyle=":", alpha=0.7)

    fig3.tight_layout()

    # =====================================================================
    # ОКНО 4: Семейство спектров DRT (Временная и Частотная области)
    # =====================================================================
    fig4, (ax_drt_tau, ax_drt_freq) = plt.subplots(2, 1, figsize=(11, 9))
    fig4.canvas.manager.set_window_title("4. Семейство спектров DRT (Время и Частота)")

    for soc in sorted_socs:
        d = eis_datasets[soc]
        tau_grid, drt_vals = compute_drt(d["freq"], d["imag"], reg_param=DRT_REG_PARAM)
        freq_grid = 1.0 / (2.0 * np.pi * tau_grid)
        c = colors[soc]

        # 1. Временная область (tau в секундах)
        ax_drt_tau.plot(tau_grid, drt_vals, lw=1.8, color=c, label=f"SoC {soc}%")
        ax_drt_tau.fill_between(tau_grid, 0, drt_vals, color=c, alpha=0.05)

        # 2. Частотная область (f = 1 / (2 * pi * tau) в Гц)
        ax_drt_freq.plot(freq_grid, drt_vals, lw=1.8, color=c, label=f"SoC {soc}%")
        ax_drt_freq.fill_between(freq_grid, 0, drt_vals, color=c, alpha=0.05)

    ax_drt_tau.set_xscale("log")
    ax_drt_tau.set_xlabel("Время релаксации \u03c4 (секунды)", fontsize=11)
    ax_drt_tau.set_ylabel("Интенсивность DRT, мОм", fontsize=11)
    ax_drt_tau.set_title("Распределение времен релаксации (DRT) — Временная область", fontsize=12)
    ax_drt_tau.grid(True, which="both", linestyle=":", alpha=0.7)
    ax_drt_tau.legend(title="Уровень заряда", loc="best", ncol=2, fontsize=9)

    ax_drt_freq.set_xscale("log")
    ax_drt_freq.set_xlabel("Характеристическая частота f = 1 / (2\u03c0\u03c4) (Гц)", fontsize=11)
    ax_drt_freq.set_ylabel("Интенсивность DRT, мОм", fontsize=11)
    ax_drt_freq.set_title("Распределение времен релаксации (DRT) — Частотная область", fontsize=12)
    ax_drt_freq.grid(True, which="both", linestyle=":", alpha=0.7)
    ax_drt_freq.legend(title="Уровень заряда", loc="best", ncol=2, fontsize=9)

    fig4.tight_layout()

    print("Построение графиков завершено. Закройте окна графиков для выхода.")
    plt.show()


if __name__ == "__main__":
    main()
