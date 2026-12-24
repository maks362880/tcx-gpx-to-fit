# -*- coding: utf-8 -*-
"""
TCX / GPX → FIT конвертер для DJI Studio
Преобразует тренировки Xiaomi Smart Band (экспорт TCX из Mi Fitness)
в Garmin FIT, который DJI Studio принимает как источник данных Dashboard.
Работает офлайн. GUI на customtkinter + CLI-режим.
"""

import os
import sys
import math
import threading
import datetime
import xml.etree.ElementTree as ET

from fit_tool.fit_file_builder import FitFileBuilder
from fit_tool.fit_file import FitFile
from fit_tool.profile.messages.file_id_message import FileIdMessage
from fit_tool.profile.messages.record_message import RecordMessage
from fit_tool.profile.messages.lap_message import LapMessage
from fit_tool.profile.messages.session_message import SessionMessage
from fit_tool.profile.messages.activity_message import ActivityMessage
from fit_tool.profile.profile_type import FileType, Sport, Manufacturer

TCX_NS = "{http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2}"
TPX_NS = "{http://www.garmin.com/xmlschemas/ActivityExtension/v2}"

SPORT_MAP = {
    "running": Sport.RUNNING,
    "biking": Sport.CYCLING,
    "cycling": Sport.CYCLING,
    "walking": Sport.WALKING,
    "other": Sport.GENERIC,
}


def parse_iso_utc(text):
    """ISO8601 (…Z) -> epoch ms (UTC)."""
    dt = datetime.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return int(dt.timestamp() * 1000)


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def median_smooth(values, window=5):
    n = len(values)
    if n < 3:
        return values[:]
    half = window // 2
    out = []
    for i in range(n):
        lo, hi = max(0, i - half), min(n, i + half + 1)
        seg = sorted(values[lo:hi])
        out.append(seg[len(seg) // 2])
    return out


def parse_tcx(path):
    """Читает TCX -> (sport_str, points[{ms,lat,lon,alt,dist,hr,cad,speed}], calories)."""
    tree = ET.parse(path)
    root = tree.getroot()
    activity = root.find(f"{TCX_NS}Activities/{TCX_NS}Activity")
    if activity is None:
        raise ValueError("В файле нет секции Activities/Activity — это не TCX тренировки.")

    sport_str = (activity.get("Sport") or "Other").strip()

    points = []
    calories = 0
    for lap in activity.findall(f"{TCX_NS}Lap"):
        cal = lap.find(f"{TCX_NS}Calories")
        if cal is not None and cal.text:
            try:
                calories += int(float(cal.text))
            except ValueError:
                pass
        for tp in lap.findall(f"{TCX_NS}Track/{TCX_NS}Trackpoint"):
            t_el = tp.find(f"{TCX_NS}Time")
            if t_el is None or not t_el.text:
                continue
            p = {"ms": parse_iso_utc(t_el.text), "lat": None, "lon": None,
                 "alt": None, "dist": None, "hr": None, "cad": None, "speed": None}

            pos = tp.find(f"{TCX_NS}Position")
            if pos is not None:
                la, lo = pos.find(f"{TCX_NS}LatitudeDegrees"), pos.find(f"{TCX_NS}LongitudeDegrees")
                if la is not None and lo is not None and la.text and lo.text:
                    p["lat"], p["lon"] = float(la.text), float(lo.text)

            for tag, key in (("AltitudeMeters", "alt"), ("DistanceMeters", "dist")):
                el = tp.find(f"{TCX_NS}{tag}")
                if el is not None and el.text:
                    p[key] = float(el.text)

            hr = tp.find(f"{TCX_NS}HeartRateBpm/{TCX_NS}Value")
            if hr is not None and hr.text:
                p["hr"] = int(float(hr.text))

            cad = tp.find(f"{TCX_NS}Cadence")
            if cad is not None and cad.text:
                p["cad"] = int(float(cad.text))

            spd = tp.find(f"{TCX_NS}Extensions/{TPX_NS}TPX/{TPX_NS}Speed")
            if spd is None:  # некоторые экспортеры пишут TPX без namespace
                spd = tp.find(f"{TCX_NS}Extensions/TPX/Speed")
            if spd is not None and spd.text:
                p["speed"] = float(spd.text)

            points.append(p)

    if not points:
        raise ValueError("В TCX не найдено ни одной точки трека (Trackpoint).")
    points.sort(key=lambda x: x["ms"])
    return sport_str, points, calories


def local_name(tag):
    """Имя XML-тега без namespace (для GPX 1.0/1.1 и разных расширений)."""
    return tag.rsplit("}", 1)[-1].lower()


def first_child(element, name):
    for child in element:
        if local_name(child.tag) == name:
            return child
    return None


def descendant_value(element, names):
    """Первое непустое значение среди прямых данных и Extensions."""
    for el in element.iter():
        if el is not element and local_name(el.tag) in names and el.text:
            value = el.text.strip()
            if value:
                return value
    return None


def parse_gpx(path):
    """Читает GPX -> (sport_str, points[{ms,lat,lon,alt,dist,hr,cad,speed}], 0)."""
    root = ET.parse(path).getroot()
    if local_name(root.tag) != "gpx":
        raise ValueError("Корневой элемент файла не gpx — это не GPX трека.")

    sport_str = "Other"
    for track in root.iter():
        if local_name(track.tag) == "trk":
            type_el = first_child(track, "type")
            if type_el is not None and type_el.text and type_el.text.strip():
                sport_str = type_el.text.strip()
                break

    points = []
    for tp in root.iter():
        if local_name(tp.tag) != "trkpt":
            continue
        t_el = first_child(tp, "time")
        if t_el is None or not t_el.text or not t_el.text.strip():
            continue  # без отметки времени точку нельзя записать в FIT activity

        p = {"ms": parse_iso_utc(t_el.text), "lat": None, "lon": None,
             "alt": None, "dist": None, "hr": None, "cad": None, "speed": None}
        try:
            p["lat"], p["lon"] = float(tp.get("lat")), float(tp.get("lon"))
        except (TypeError, ValueError):
            pass

        for key, names in (
                ("alt", {"ele"}),
                ("dist", {"dist", "distance", "distancemeters"}),
                ("speed", {"speed"})):
            value = descendant_value(tp, names)
            if value is not None:
                try:
                    p[key] = float(value)
                except ValueError:
                    pass

        for key, names in (("hr", {"hr", "heartrate"}), ("cad", {"cad", "cadence"})):
            value = descendant_value(tp, names)
            if value is not None:
                try:
                    p[key] = int(float(value))
                except ValueError:
                    pass
        points.append(p)

    if not points:
        raise ValueError("В GPX не найдено ни одной точки trkpt с отметкой времени.")
    points.sort(key=lambda x: x["ms"])
    return sport_str, points, 0


def parse_activity(path):
    """Выбирает разборщик по расширению входного файла."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".gpx":
        return parse_gpx(path)
    if ext == ".tcx":
        return parse_tcx(path)
    raise ValueError("Поддерживаются только файлы TCX и GPX.")


def fill_missing(points):
    """Восстанавливает дистанцию и скорость по GPS, если их нет в исходном треке."""
    gps = [p for p in points if p["lat"] is not None]
    need_dist = any(p["dist"] is None for p in points)
    need_speed = any(p["speed"] is None for p in points)

    if need_dist and gps:
        total = 0.0
        prev = None
        for p in points:
            if p["lat"] is not None:
                if prev is not None:
                    total += haversine_m(prev["lat"], prev["lon"], p["lat"], p["lon"])
                prev = p
            p["dist"] = total

    if need_speed:
        speeds = []
        prev = None
        for p in points:
            v = 0.0
            if prev is not None and p["ms"] > prev["ms"]:
                dt = (p["ms"] - prev["ms"]) / 1000.0
                if p["dist"] is not None and prev["dist"] is not None:
                    v = max(0.0, (p["dist"] - prev["dist"]) / dt)
                elif p["lat"] is not None and prev["lat"] is not None:
                    v = haversine_m(prev["lat"], prev["lon"], p["lat"], p["lon"]) / dt
            speeds.append(v)
            prev = p
        speeds = median_smooth(speeds, 5)
        for p, v in zip(points, speeds):
            if p["speed"] is None:
                p["speed"] = v
    return points


def convert_to_fit(input_path, fit_path, sport_override=None):
    """Конвертирует TCX или GPX в FIT и проверяет результат обратным чтением."""
    sport_str, points, calories = parse_activity(input_path)
    points = fill_missing(points)

    sport = SPORT_MAP.get(sport_str.lower(), Sport.GENERIC)
    if sport_override:
        sport = sport_override

    start_ms, end_ms = points[0]["ms"], points[-1]["ms"]
    total_time_s = max(0.0, (end_ms - start_ms) / 1000.0)
    total_dist = points[-1]["dist"] or 0.0

    speeds = [p["speed"] for p in points if p["speed"] is not None]
    hrs = [p["hr"] for p in points if p["hr"] is not None]
    avg_speed = (total_dist / total_time_s) if total_time_s > 0 else 0.0
    max_speed = max(speeds) if speeds else 0.0

    builder = FitFileBuilder(auto_define=True, min_string_size=50)

    fid = FileIdMessage()
    fid.type = FileType.ACTIVITY
    fid.manufacturer = Manufacturer.GARMIN
    fid.product = 0
    fid.time_created = start_ms
    builder.add(fid)

    for p in points:
        r = RecordMessage()
        r.timestamp = p["ms"]
        if p["lat"] is not None:
            r.position_lat = p["lat"]
            r.position_long = p["lon"]
        if p["alt"] is not None:
            r.altitude = p["alt"]
        if p["dist"] is not None:
            r.distance = p["dist"]
        if p["speed"] is not None:
            r.speed = p["speed"]
        if p["hr"] is not None:
            r.heart_rate = p["hr"]
        if p["cad"] is not None:
            r.cadence = p["cad"]
        builder.add(r)

    lap = LapMessage()
    lap.timestamp = end_ms
    lap.start_time = start_ms
    lap.total_elapsed_time = total_time_s
    lap.total_timer_time = total_time_s
    lap.total_distance = total_dist
    lap.avg_speed = avg_speed
    lap.max_speed = max_speed
    if hrs:
        lap.avg_heart_rate = round(sum(hrs) / len(hrs))
        lap.max_heart_rate = max(hrs)
    if calories:
        lap.total_calories = calories
    lap.sport = sport
    builder.add(lap)

    ses = SessionMessage()
    ses.timestamp = end_ms
    ses.start_time = start_ms
    ses.sport = sport
    ses.sub_sport = 0
    ses.num_laps = 1
    ses.first_lap_index = 0
    ses.total_elapsed_time = total_time_s
    ses.total_timer_time = total_time_s
    ses.total_distance = total_dist
    ses.avg_speed = avg_speed
    ses.max_speed = max_speed
    if hrs:
        ses.avg_heart_rate = round(sum(hrs) / len(hrs))
        ses.max_heart_rate = max(hrs)
    if calories:
        ses.total_calories = calories
    builder.add(ses)

    act = ActivityMessage()
    act.timestamp = end_ms
    act.num_sessions = 1
    act.type = 0  # manual
    act.event = 0  # timer
    act.event_type = 1  # stop
    builder.add(act)

    fit_file = builder.build()
    fit_file.to_file(fit_path)

    # валидация: читаем обратно
    check = FitFile.from_file(fit_path)
    n_records = sum(1 for row in check.to_rows()[1:]
                    if row[0] == "Data" and row[2] == "record")
    return {
        "points": len(points),
        "records_written": n_records,
        "duration_s": total_time_s,
        "distance_m": total_dist,
        "max_speed": max_speed,
        "has_gps": any(p["lat"] is not None for p in points),
        "has_hr": bool(hrs),
    }


def convert_tcx_to_fit(tcx_path, fit_path, sport_override=None):
    """Старое имя функции сохранено для совместимости; GPX тоже поддерживается."""
    return convert_to_fit(tcx_path, fit_path, sport_override=sport_override)


# ---------------------------------------------------------------- GUI

def run_gui():
    try:
        import customtkinter as ctk
    except ModuleNotFoundError as exc:
        if exc.name != "customtkinter":
            raise
        raise SystemExit(
            "Не установлена библиотека customtkinter.\n"
            "Выполните: python -m pip install customtkinter\n"
            "Затем снова запустите tcx2fit_gui.py"
        ) from None
    from tkinter import filedialog, messagebox

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    app = ctk.CTk()
    app.title("TCX / GPX → FIT · конвертер для DJI Studio")
    app.geometry("700x640")
    app.minsize(640, 600)

    files = []

    pad = {"padx": 16, "pady": 6}

    title = ctk.CTkLabel(app, text="TCX / GPX → FIT конвертер",
                         font=ctk.CTkFont(size=22, weight="bold"))
    title.pack(**pad)
    sub = ctk.CTkLabel(
        app,
        text="Mi Fitness (Xiaomi Smart Band 9 Pro) → Garmin FIT для Dashboard в DJI Studio",
        text_color="#9aa0a6")
    sub.pack(padx=16, pady=(0, 8))

    # --- список файлов
    list_frame = ctk.CTkFrame(app)
    list_frame.pack(fill="both", expand=True, **pad)
    list_box = ctk.CTkScrollableFrame(list_frame, height=150)
    list_box.pack(fill="both", expand=True, padx=8, pady=8)
    list_rows = []

    def refresh_list():
        for w in list_rows:
            w.destroy()
        list_rows.clear()
        for f in files:
            lbl = ctk.CTkLabel(list_box, text=os.path.basename(f), anchor="w",
                               font=ctk.CTkFont(size=12))
            lbl.pack(fill="x", padx=4, pady=1)
            list_rows.append(lbl)
        count_lbl.configure(text=f"Файлов: {len(files)}")

    btn_row = ctk.CTkFrame(app, fg_color="transparent")
    btn_row.pack(fill="x", **pad)

    def add_files():
        paths = filedialog.askopenfilenames(
            title="Выберите TCX- или GPX-файлы",
            filetypes=[("Треки TCX и GPX", "*.tcx *.gpx"),
                       ("TCX файлы", "*.tcx"), ("GPX файлы", "*.gpx"),
                       ("Все файлы", "*.*")])
        for p in paths:
            if p not in files:
                files.append(p)
        refresh_list()

    def add_folder():
        d = filedialog.askdirectory(title="Выберите папку с TCX или GPX")
        if d:
            for name in sorted(os.listdir(d)):
                if name.lower().endswith((".tcx", ".gpx")):
                    p = os.path.join(d, name)
                    if p not in files:
                        files.append(p)
        refresh_list()

    def clear_files():
        files.clear()
        refresh_list()

    ctk.CTkButton(btn_row, text="＋ Файлы TCX/GPX", command=add_files).pack(side="left", padx=4)
    ctk.CTkButton(btn_row, text="📁 Папка", command=add_folder).pack(side="left", padx=4)
    ctk.CTkButton(btn_row, text="✖ Очистить", fg_color="#5f6368",
                  hover_color="#80868b", command=clear_files).pack(side="left", padx=4)
    count_lbl = ctk.CTkLabel(btn_row, text="Файлов: 0")
    count_lbl.pack(side="right", padx=8)

    # --- опции
    opt_frame = ctk.CTkFrame(app, fg_color="transparent")
    opt_frame.pack(fill="x", **pad)

    ctk.CTkLabel(opt_frame, text="Вид спорта:").pack(side="left", padx=(4, 6))
    sport_var = ctk.StringVar(value="Авто (из файла)")
    sport_menu = ctk.CTkOptionMenu(
        opt_frame, variable=sport_var, width=180,
        values=["Авто (из файла)", "Бег", "Велосипед", "Ходьба", "Другое"])
    sport_menu.pack(side="left", padx=4)

    out_var = ctk.StringVar(value="Рядом с исходным файлом")
    out_dir = {"path": None}

    def pick_out():
        d = filedialog.askdirectory(title="Куда сохранять FIT")
        if d:
            out_dir["path"] = d
            out_var.set(d)

    out_frame = ctk.CTkFrame(app, fg_color="transparent")
    out_frame.pack(fill="x", **pad)
    ctk.CTkLabel(out_frame, text="Сохранять:").pack(side="left", padx=(4, 6))
    ctk.CTkLabel(out_frame, textvariable=out_var, text_color="#9aa0a6",
                 anchor="w").pack(side="left", fill="x", expand=True, padx=4)
    ctk.CTkButton(out_frame, text="Изменить…", width=110,
                  command=pick_out).pack(side="right", padx=4)

    # --- прогресс и лог
    progress = ctk.CTkProgressBar(app)
    progress.pack(fill="x", **pad)
    progress.set(0)

    log_box = ctk.CTkTextbox(app, height=140, font=ctk.CTkFont(family="Consolas", size=12))
    log_box.pack(fill="both", **pad)
    log_box.configure(state="disabled")

    def log(msg):
        log_box.configure(state="normal")
        log_box.insert("end", msg + "\n")
        log_box.see("end")
        log_box.configure(state="disabled")

    convert_btn = ctk.CTkButton(app, text="▶ Конвертировать", height=44,
                                font=ctk.CTkFont(size=15, weight="bold"))
    convert_btn.pack(fill="x", padx=16, pady=(6, 16))

    SPORT_CHOICES = {
        "Авто (из файла)": None,
        "Бег": Sport.RUNNING,
        "Велосипед": Sport.CYCLING,
        "Ходьба": Sport.WALKING,
        "Другое": Sport.GENERIC,
    }

    def do_convert():
        ok, fail = 0, 0
        override = SPORT_CHOICES[sport_var.get()]
        for i, src in enumerate(files, 1):
            try:
                base = os.path.splitext(os.path.basename(src))[0] + ".fit"
                dst_dir = out_dir["path"] or os.path.dirname(src)
                fit_path = os.path.join(dst_dir, base)
                info = convert_to_fit(src, fit_path, sport_override=override)
                log(f"✔ {os.path.basename(src)} → {os.path.basename(fit_path)} | "
                    f"{info['records_written']} записей, "
                    f"{info['distance_m']:.0f} м, "
                    f"{info['duration_s'] / 60:.1f} мин, "
                    f"GPS:{'да' if info['has_gps'] else 'НЕТ'}, "
                    f"пульс:{'да' if info['has_hr'] else 'нет'}")
                ok += 1
            except Exception as e:
                log(f"✖ {os.path.basename(src)}: {e}")
                fail += 1
            progress.set(i / len(files))
        log(f"— Готово: успешно {ok}, ошибок {fail} —")
        if fail == 0 and ok > 0:
            messagebox.showinfo("Готово",
                                f"Сконвертировано файлов: {ok}\n"
                                f"FIT-файлы лежат рядом с исходными"
                                + ("" if not out_dir["path"] else f"\nв папке:\n{out_dir['path']}"))

    def start_convert():
        if not files:
            messagebox.showwarning("Нет файлов", "Сначала добавьте TCX- или GPX-файлы.")
            return
        convert_btn.configure(state="disabled")
        progress.set(0)
        log_box.configure(state="normal")
        log_box.delete("1.0", "end")
        log_box.configure(state="disabled")

        def worker():
            try:
                do_convert()
            finally:
                app.after(0, lambda: convert_btn.configure(state="normal"))

        threading.Thread(target=worker, daemon=True).start()

    convert_btn.configure(command=start_convert)
    app.mainloop()


# ---------------------------------------------------------------- CLI

def run_cli(argv):
    if len(argv) < 2:
        print("Использование: tcx2fit_gui.py файл1.tcx|gpx [файл2 ...]")
        print("Без аргументов запускается графический интерфейс.")
        return 1
    rc = 0
    for src in argv[1:]:
        try:
            fit_path = os.path.splitext(src)[0] + ".fit"
            info = convert_to_fit(src, fit_path)
            print(f"OK {src} -> {fit_path} ({info['records_written']} записей)")
        except Exception as e:
            print(f"FAIL {src}: {e}")
            rc = 1
    return rc


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(run_cli(sys.argv))
    run_gui()
