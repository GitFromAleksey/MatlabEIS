import re
import glob
import os
import sys
from datetime import datetime
import numpy as np
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d import Axes3D
from scipy.optimize import lsq_linear

# =========================================================================
# НАСТРОЙКИ СКРИПТА
# =========================================================================
# Укажите имя файла лога или оставьте None для автоматического поиска самого свежего
LOG_FILE = None

# Применять ли горизонтальную симметрию относительно R0: Z_sym = R0 - conj(Z - R0)
APPLY_HORIZONTAL_SYMMETRY = True

# Параметр регуляризации Тихонова (лямбда) для расчета DRT
DRT_REG_PARAM = 0.02

# Количество точек сетки времен релаксации tau для DRT
DRT_TAU_POINTS = 80


def find_latest_log():
    """Ищет самый свежий лог-файл профилирования в текущей директории."""
    files = glob.glob("soc_eis_profile_*.txt")
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def parse_log_file(filepath):
    """Разбирает лог-файл на данные телеметрии и словарь спектров EIS по точкам SoC."""
    ts_pattern = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\]")
    telemetry_pattern = re.compile(
        r"WorkMode:\s*(\w+),\s*bat_volt:\s*([-+]?[\d.]+),\s*bat_cur:\s*([-+]?[\d.]+),\s*power:\s*([-+]?[\d.]+)"
    )
    soc_header_pattern = re.compile(r"ЗАМЕР EIS ПРИ\s*(\d+)%\s*SoC")
    eis_freq_pattern = re.compile(r"Freq:\s*([\d.]+)[^=]+=\s*,\s*([-+]?[\d.]+)\s*,\s*([-+]?[\d.]+)")
    full_cap_pattern = re.compile(r"ИЗМЕРЕНА ПОЛНАЯ ЕМКОСТЬ \(100% SoC\):\s*([\d.]+)\s*Ач")

    telemetry_records = []
    eis_spectra = {}
    current_eis_soc = None
    measured_full_cap = None
    start_dt = None

    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            ts_match = ts_pattern.search(line)
            current_dt = None
            if ts_match:
                current_dt = datetime.strptime(ts_match.group(1), "%Y-%m-%d %H:%M:%S.%f")
                if start_dt is None:
                    start_dt = current_dt

            cap_match = full_cap_pattern.search(line)
            if cap_match:
                measured_full_cap = float(cap_match.group(1))

            soc_match = soc_header_pattern.search(line)
            if soc_match:
                current_eis_soc = int(soc_match.group(1))
                eis_spectra[current_eis_soc] = {"freq": [], "real": [], "imag": []}
                continue

            if "УСПЕШНО ЗАВЕРШЕН" in line or "BatMeasureStop" in line:
                if "EIS ПРИ" in line:
                    current_eis_soc = None

            if current_eis_soc is not None:
                freq_match = eis_freq_pattern.search(line)
                if freq_match:
                    freq = float(freq_match.group(1))
                    real = float(freq_match.group(2))
                    imag = float(freq_match.group(3))
                    if abs(real) < 1e6 and abs(imag) < 1e6:
                        eis_spectra[current_eis_soc]["freq"].append(freq)
                        eis_spectra[current_eis_soc]["real"].append(real)
                        eis_spectra[current_eis_soc]["imag"].append(imag)
                    continue

            tel_match = telemetry_pattern.search(line)
            if tel_match and current_dt is not None:
                t_hours = (current_dt - start_dt).total_seconds() / 3600.0
                mode = tel_match.group(1)
                volt = float(tel_match.group(2))
                cur = float(tel_match.group(3))
                power = float(tel_match.group(4))
                telemetry_records.append({
                    "t_hours": t_hours,
                    "mode": mode,
                    "volt": volt,
                    "cur": cur,
                    "power": power
                })

    eis_spectra = {k: v for k, v in eis_spectra.items() if len(v["freq"]) > 0}
    return telemetry_records, eis_spectra, measured_full_cap


def compute_telemetry_curves(records, full_cap_ah):
    """Рассчитывает временные ряды напряжения, тока, энергии (Вт*ч) и SoC (%)."""
    if not records:
        return None

    t = np.array([r["t_hours"] for r in records])
    v = np.array([r["volt"] for r in records])
    i_raw = np.array([r["cur"] for r in records])
    modes = [r["mode"] for r in records]

    # Для наглядности: при заряде ток отрицательный в логе, делаем заряд > 0, разряд < 0 или оставляем как в логе
    # В логе: разряд > 0, заряд < 0. Инвертируем знак для графика тока: заряд (+), разряд (-)
    i_plot = -i_raw

    ah_acc = np.zeros_like(t)
    wh_acc = np.zeros_like(t)

    for idx in range(1, len(t)):
        dt = t[idx] - t[idx - 1]
        if 0 < dt < 0.1:  # Игнорируем паузы во время EIS
            mode = modes[idx]
            cur_abs = abs(i_raw[idx])
            volt = v[idx]
            if mode == "WM_CHARGE":
                ah_acc[idx] = ah_acc[idx - 1] + cur_abs * dt
                wh_acc[idx] = wh_acc[idx - 1] + volt * cur_abs * dt
            elif mode == "WM_DISCHARGE":
                ah_acc[idx] = ah_acc[idx - 1] - cur_abs * dt
                wh_acc[idx] = wh_acc[idx - 1] - volt * cur_abs * dt
            else:
                ah_acc[idx] = ah_acc[idx - 1]
                wh_acc[idx] = wh_acc[idx - 1]
        else:
            ah_acc[idx] = ah_acc[idx - 1]
            wh_acc[idx] = wh_acc[idx - 1]

    # Привязываем минимум после предварительного разряда к 0 Ач и 0 Вт*ч
    min_ah = np.min(ah_acc)
    ah_shifted = ah_acc - min_ah

    min_wh = np.min(wh_acc)
    wh_shifted = wh_acc - min_wh

    cap = full_cap_ah if (full_cap_ah and full_cap_ah > 0) else np.max(ah_shifted)
    soc = np.clip((ah_shifted / cap) * 100.0, 0.0, 105.0)

    return {
        "t": t,
        "v": v,
        "i": i_plot,
        "wh": wh_shifted,
        "soc": soc
    }


def calculate_drt(frequencies, imag_parts, reg_param=0.02, n_tau=80):
    """Расчет спектра DRT методом регуляризации Тихонова + NNLS."""
    omega = 2 * np.pi * frequencies
    tau_min = 1.0 / np.max(omega)
    tau_max = 1.0 / np.min(omega)
    tau_grid = np.logspace(np.log10(tau_min), np.log10(tau_max), n_tau)

    n_freq = len(frequencies)
    A = np.zeros((n_freq, n_tau))
    for i, w in enumerate(omega):
        for j, tau in enumerate(tau_grid):
            A[i, j] = -(w * tau) / (1.0 + (w * tau) ** 2)

    A_reg = np.vstack([A, reg_param * np.eye(n_tau)])
    b_reg = np.concatenate([imag_parts, np.zeros(n_tau)])

    res = lsq_linear(A_reg, b_reg, bounds=(0, np.inf))
    return tau_grid, res.x


def main():
    filepath = LOG_FILE if LOG_FILE else find_latest_log()
    if not filepath or not os.path.exists(filepath):
        print("[ОШИБКА] Не найден файл лога soc_eis_profile_*.txt!")
        sys.exit(1)

    print(f"Чтение и анализ файла: {filepath}...")
    records, eis_spectra, full_cap_ah = parse_log_file(filepath)

    if not eis_spectra:
        print("[ОШИБКА] В лог-файле не найдены данные измерений EIS.")
        sys.exit(1)

    soc_keys = sorted(eis_spectra.keys(), reverse=True)
    print(f"Найдено замеров EIS: {len(soc_keys)} шт. (точки SoC: {soc_keys}%)")

    # Обработка и сортировка спектров EIS
    processed_eis = {}
    for soc in soc_keys:
        freq = np.array(eis_spectra[soc]["freq"])
        real = np.array(eis_spectra[soc]["real"])
        imag = np.array(eis_spectra[soc]["imag"])

        sort_idx = np.argsort(freq)
        freq = freq[sort_idx]
        real = real[sort_idx]
        imag = imag[sort_idx]

        if APPLY_HORIZONTAL_SYMMETRY:
            Z = real + 1j * imag
            zero_idx = np.argmin(np.abs(imag))
            R0 = real[zero_idx]
            Z_sym = R0 - np.conj(Z - R0)
            real = Z_sym.real
            imag = Z_sym.imag

        mag = np.sqrt(real**2 + imag**2)
        phase = np.degrees(np.arctan2(imag, real))
        tau_grid, drt_vals = calculate_drt(freq, imag, DRT_REG_PARAM, DRT_TAU_POINTS)
        freq_drt = 1.0 / (2.0 * np.pi * tau_grid)

        processed_eis[soc] = {
            "freq": freq,
            "real": real,
            "imag": imag,
            "mag": mag,
            "phase": phase,
            "tau": tau_grid,
            "freq_drt": freq_drt,
            "drt": drt_vals
        }

    cmap = plt.get_cmap("jet")
    colors = [cmap(i / max(1, len(soc_keys) - 1)) for i in range(len(soc_keys))]

    # =====================================================================
    # ОКНО 1: Телеметрия профилирования (Напряжение, Ток, Энергия, SoC)
    # =====================================================================
    tel_curves = compute_telemetry_curves(records, full_cap_ah)
    if tel_curves:
        fig1, axes1 = plt.subplots(4, 1, figsize=(12, 10), sharex=True)
        fig1.canvas.manager.set_window_title("1. Телеметрия профилирования батареи")

        axes1[0].plot(tel_curves["t"], tel_curves["v"], color="tab:blue", lw=1.5)
        axes1[0].set_ylabel("Напряжение (В)", fontsize=10)
        axes1[0].set_title(f"Телеметрия эксперимента ({os.path.basename(filepath)})", fontsize=12)
        axes1[0].grid(True, linestyle=":", alpha=0.7)

        axes1[1].plot(tel_curves["t"], tel_curves["i"], color="tab:red", lw=1.5)
        axes1[1].axhline(0, color="black", lw=0.8, ls="--")
        axes1[1].set_ylabel("Ток (А)\n(+заряд / -разряд)", fontsize=10)
        axes1[1].grid(True, linestyle=":", alpha=0.7)

        axes1[2].plot(tel_curves["t"], tel_curves["wh"], color="tab:orange", lw=1.5)
        axes1[2].fill_between(tel_curves["t"], 0, tel_curves["wh"], color="tab:orange", alpha=0.15)
        axes1[2].set_ylabel("Энергия (Вт·ч)", fontsize=10)
        axes1[2].grid(True, linestyle=":", alpha=0.7)

        axes1[3].plot(tel_curves["t"], tel_curves["soc"], color="tab:green", lw=1.8)
        axes1[3].set_ylabel("Расчетный SoC (%)", fontsize=10)
        axes1[3].set_xlabel("Время от начала теста (часы)", fontsize=11)
        axes1[3].set_ylim(-5, 108)
        axes1[3].grid(True, linestyle=":", alpha=0.7)

        plt.tight_layout()

    # =====================================================================
    # ОКНО 2: Семейство 2D годографов Найквиста
    # =====================================================================
    fig2, ax_nq = plt.subplots(figsize=(10, 8))
    fig2.canvas.manager.set_window_title("2. Семейство годографов Найквиста (2D)")

    for idx, soc in enumerate(soc_keys):
        d = processed_eis[soc]
        ax_nq.plot(
            d["real"], d["imag"],
            marker="o", markersize=3.5, lw=1.5,
            color=colors[idx], label=f"SoC {soc}%"
        )

    ax_nq.invert_yaxis()
    ax_nq.axhline(0, color="black", lw=0.8, ls="--")
    ax_nq.set_title("Семейство годографов Найквиста при разных SoC (2D)", fontsize=13)
    ax_nq.set_xlabel("Re(Z), мОм", fontsize=11)
    ax_nq.set_ylabel("-Im(Z), мОм (Емкостная составляющая сверху)", fontsize=11)
    ax_nq.grid(True, linestyle=":", alpha=0.7)
    ax_nq.axis("equal")
    ax_nq.legend(title="Уровень заряда", loc="best", fontsize=9)
    plt.tight_layout()

    # =====================================================================
    # ОКНО 3: Семейство 3D годографов Найквиста (Ось Y: -Im(Z) вертикальная)
    # =====================================================================
    fig3 = plt.figure(figsize=(11, 8))
    fig3.canvas.manager.set_window_title("3. Семейство годографов Найквиста (3D)")
    ax_3d = fig3.add_subplot(111, projection="3d")

    all_reals = np.concatenate([processed_eis[s]["real"] for s in soc_keys])
    min_r, max_r = np.min(all_reals), np.max(all_reals)

    # Полупрозрачная опорная плоскость нуля -Im(Z) = 0
    xx, yy_soc = np.meshgrid(
        np.linspace(min_r - 0.5, max_r + 0.5, 10),
        np.linspace(min(soc_keys), max(soc_keys), 10)
    )
    zz_zero = np.zeros_like(xx)
    ax_3d.plot_surface(xx, yy_soc, zz_zero, alpha=0.12, color="gray")

    for idx, soc in enumerate(soc_keys):
        d = processed_eis[soc]
        soc_arr = np.full_like(d["real"], float(soc))
        # В matplotlib 3D вертикальная ось — третья (Z), передаем туда -d["imag"]
        ax_3d.plot(
            d["real"], soc_arr, -d["imag"],
            marker="o", markersize=3, lw=1.6,
            color=colors[idx], label=f"SoC {soc}%"
        )

    ax_3d.set_xlabel("Ось X: Re(Z), мОм", fontsize=10, labelpad=10)
    ax_3d.set_ylabel("Ось Z: SoC, %", fontsize=10, labelpad=10)
    ax_3d.set_zlabel("Ось Y: -Im(Z), мОм", fontsize=10, labelpad=10)
    ax_3d.set_title("3D Годографы Найквиста от уровня заряда SoC", fontsize=13)
    ax_3d.view_init(elev=22, azim=-55)
    ax_3d.legend(title="Уровень заряда", loc="upper left", fontsize=8)
    plt.tight_layout()

    # =====================================================================
    # ОКНО 4: Семейство диаграмм Боде (4 подграфика)
    # =====================================================================
    fig4, axes_bode = plt.subplots(4, 1, figsize=(11, 12), sharex=True)
    fig4.canvas.manager.set_window_title("4. Семейство диаграмм Боде")

    for idx, soc in enumerate(soc_keys):
        d = processed_eis[soc]
        c = colors[idx]
        lbl = f"SoC {soc}%"
        axes_bode[0].plot(d["freq"], d["mag"], color=c, lw=1.3, label=lbl)
        axes_bode[1].plot(d["freq"], d["phase"], color=c, lw=1.3)
        axes_bode[2].plot(d["freq"], d["real"], color=c, lw=1.3)
        axes_bode[3].plot(d["freq"], d["imag"], color=c, lw=1.3)

    axes_bode[0].set_ylabel("|Z|, мОм", fontsize=10)
    axes_bode[0].set_title("Семейство диаграмм Боде при различных SoC", fontsize=13)
    axes_bode[0].legend(ncol=5, fontsize=8, loc="upper right")

    axes_bode[1].set_ylabel("Фаза (°)", fontsize=10)
    axes_bode[2].set_ylabel("Re(Z), мОм", fontsize=10)
    axes_bode[3].set_ylabel("Im(Z), мОм", fontsize=10)
    axes_bode[3].set_xlabel("Частота (Гц)", fontsize=11)
    axes_bode[3].set_xscale("log")

    for ax in axes_bode:
        ax.grid(True, which="both", linestyle=":", alpha=0.7)

    plt.tight_layout()

    # =====================================================================
    # ОКНО 5: Семейство спектров DRT (Временная и частотная области)
    # =====================================================================
    fig5, (ax_drt_tau, ax_drt_freq) = plt.subplots(2, 1, figsize=(11, 9))
    fig5.canvas.manager.set_window_title("5. Семейство спектров DRT")

    for idx, soc in enumerate(soc_keys):
        d = processed_eis[soc]
        c = colors[idx]
        lbl = f"SoC {soc}%"
        ax_drt_tau.plot(d["tau"], d["drt"], color=c, lw=1.6, label=lbl)
        ax_drt_freq.plot(d["freq_drt"], d["drt"], color=c, lw=1.6, label=lbl)

    ax_drt_tau.set_xscale("log")
    ax_drt_tau.set_xlabel("Время релаксации τ (секунды)", fontsize=11)
    ax_drt_tau.set_ylabel("Интенсивность DRT, мОм", fontsize=10)
    ax_drt_tau.set_title("Спектры DRT во временной области (τ)", fontsize=12)
    ax_drt_tau.grid(True, which="both", linestyle=":", alpha=0.7)
    ax_drt_tau.legend(ncol=2, fontsize=8, loc="upper right")

    ax_drt_freq.set_xscale("log")
    ax_drt_freq.set_xlabel("Характеристическая частота f = 1 / (2πτ) (Гц)", fontsize=11)
    ax_drt_freq.set_ylabel("Интенсивность DRT, мОм", fontsize=10)
    ax_drt_freq.set_title("Спектры DRT в частотной области (f)", fontsize=12)
    ax_drt_freq.grid(True, which="both", linestyle=":", alpha=0.7)

    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
