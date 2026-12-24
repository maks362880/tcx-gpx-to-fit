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


def convert_to_fit(input_path, fit_path, sport_override=None, time_offset_s=0):
    """Конвертирует TCX или GPX в FIT; time_offset_s сдвигает время в секундах."""
    sport_str, points, calories = parse_activity(input_path)
    offset_ms = int(round(float(time_offset_s) * 1000))
    if offset_ms:
        for p in points:
            p["ms"] += offset_ms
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
        "start_ms": start_ms,
        "end_ms": end_ms,
        "time_offset_s": float(time_offset_s),
    }


def convert_tcx_to_fit(tcx_path, fit_path, sport_override=None, time_offset_s=0):
    """Старое имя функции сохранено для совместимости; GPX тоже поддерживается."""
    return convert_to_fit(tcx_path, fit_path, sport_override=sport_override,
                          time_offset_s=time_offset_s)


# ---------------------------------------------------------------- GUI

def run_gui():
    try:
        import customtkinter as ctk
    except ModuleNotFoundError as exc:
        if exc.name != "customtkinter":
            raise
        raise SystemExit(
            "CustomTkinter is not installed. Run: python -m pip install customtkinter"
        ) from None
    from tkinter import filedialog, messagebox

    TEXTS = {
        "ru": {
            "window_title": "TCX / GPX → FIT · конвертер для DJI Studio",
            "title": "TCX / GPX → FIT конвертер",
            "subtitle": "Mi Fitness / Xiaomi / GPS → Garmin FIT для DJI Studio Dashboard",
            "language": "Язык / Language:",
            "add": "＋ Файлы TCX/GPX", "folder": "📁 Папка", "clear": "✖ Очистить",
            "files_count": "Файлов: {}", "sport": "Вид спорта:",
            "offset": "Смещение времени:", "save": "Сохранять:",
            "same_dir": "Рядом с исходным файлом", "change": "Изменить…",
            "convert": "▶ Конвертировать",
            "sport_auto": "Авто (из файла)", "sport_running": "Бег",
            "sport_cycling": "Велосипед", "sport_walking": "Ходьба", "sport_generic": "Другое",
            "offset_zero": "Без смещения", "offset_p1h": "+1 час", "offset_m1h": "−1 час",
            "offset_p2h": "+2 часа", "offset_m2h": "−2 часа", "offset_p30m": "+30 минут",
            "offset_m30m": "−30 минут", "offset_other": "Свое значение…", "minutes_short": "мин",
            "custom_title": "Смещение времени",
            "custom_prompt": "Введите смещение в минутах (например: 60, -30, -90):",
            "bad_offset": "Введите число в минутах. Используйте минус для сдвига назад.",
            "pick_files": "Выберите TCX- или GPX-файлы", "pick_folder": "Выберите папку с TCX или GPX",
            "pick_save": "Куда сохранять FIT", "file_types": "Треки TCX и GPX",
            "no_files_title": "Нет файлов", "no_files": "Сначала добавьте TCX- или GPX-файлы.",
            "yes": "да", "no": "НЕТ", "hr_no": "нет", "ok_count": "записей",
            "min_unit": "мин", "gps": "GPS", "hr": "пульс",
            "done_summary": "— Готово: успешно {ok}, ошибок {fail} —",
            "done": "Готово", "done_ok": "Сконвертировано файлов: {}",
            "in_dir": "в папке:",
        },
        "en": {
            "window_title": "TCX / GPX → FIT · DJI Studio Converter",
            "title": "TCX / GPX → FIT Converter",
            "subtitle": "Mi Fitness / Xiaomi / GPS → Garmin FIT for DJI Studio Dashboard",
            "language": "Language / Язык:",
            "add": "＋ TCX/GPX Files", "folder": "📁 Folder", "clear": "✖ Clear",
            "files_count": "Files: {}", "sport": "Sport:",
            "offset": "Time offset:", "save": "Save to:",
            "same_dir": "Next to source file", "change": "Change…",
            "convert": "▶ Convert to FIT",
            "sport_auto": "Auto (from file)", "sport_running": "Running",
            "sport_cycling": "Cycling", "sport_walking": "Walking", "sport_generic": "Other",
            "offset_zero": "No offset", "offset_p1h": "+1 hour", "offset_m1h": "−1 hour",
            "offset_p2h": "+2 hours", "offset_m2h": "−2 hours", "offset_p30m": "+30 minutes",
            "offset_m30m": "−30 minutes", "offset_other": "Custom value…", "minutes_short": "min",
            "custom_title": "Time offset",
            "custom_prompt": "Enter offset in minutes (for example: 60, -30, -90):",
            "bad_offset": "Enter a number in minutes. Use a negative value to move time backward.",
            "pick_files": "Select TCX or GPX files", "pick_folder": "Select folder with TCX or GPX files",
            "pick_save": "Where to save FIT files", "file_types": "TCX and GPX tracks",
            "no_files_title": "No files", "no_files": "Add TCX or GPX files first.",
            "yes": "yes", "no": "NO", "hr_no": "no", "ok_count": "records",
            "min_unit": "min", "gps": "GPS", "hr": "HR",
            "done_summary": "— Done: {ok} succeeded, {fail} failed —",
            "done": "Done", "done_ok": "Files converted: {}",
            "in_dir": "Folder:",
        },
    }

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = ctk.CTk()
    app.geometry("780x780")
    app.minsize(700, 680)
    language = {"code": "ru"}
    files = []
    pad = {"padx": 16, "pady": 5}

    def t(key):
        return TEXTS[language["code"]][key]

    title = ctk.CTkLabel(app, text="", font=ctk.CTkFont(size=22, weight="bold"))
    title.pack(**pad)
    sub = ctk.CTkLabel(app, text="", text_color="#9aa0a6")
    sub.pack(padx=16, pady=(0, 4))

    # Нижний блок создаём заранее и закрепляем: кнопка всегда остаётся в окне.
    footer = ctk.CTkFrame(app, fg_color="transparent")
    footer.pack(side="bottom", fill="x", padx=16, pady=(4, 14))
    progress = ctk.CTkProgressBar(footer)
    progress.pack(fill="x", pady=(0, 8))
    progress.set(0)
    convert_btn = ctk.CTkButton(footer, text="", height=44,
                                font=ctk.CTkFont(size=15, weight="bold"))
    convert_btn.pack(fill="x")

    lang_row = ctk.CTkFrame(app, fg_color="transparent")
    lang_row.pack(fill="x", padx=16, pady=(0, 2))
    lang_label = ctk.CTkLabel(lang_row, text="")
    lang_label.pack(side="left", padx=(4, 6))
    lang_var = ctk.StringVar(value="Русский")
    lang_menu = ctk.CTkOptionMenu(
        lang_row, variable=lang_var, width=150, values=["Русский", "English"],
        command=lambda value: (language.update(code="ru" if value == "Русский" else "en"), apply_language()))
    lang_menu.pack(side="left", padx=4)

    list_frame = ctk.CTkFrame(app)
    list_frame.pack(fill="both", expand=True, **pad)
    list_box = ctk.CTkScrollableFrame(list_frame, height=130)
    list_box.pack(fill="both", expand=True, padx=8, pady=8)
    list_rows = []

    btn_row = ctk.CTkFrame(app, fg_color="transparent")
    btn_row.pack(fill="x", **pad)
    add_btn = ctk.CTkButton(btn_row, text="")
    folder_btn = ctk.CTkButton(btn_row, text="")
    clear_btn = ctk.CTkButton(btn_row, text="", fg_color="#5f6368", hover_color="#80868b")
    add_btn.pack(side="left", padx=4)
    folder_btn.pack(side="left", padx=4)
    clear_btn.pack(side="left", padx=4)
    count_lbl = ctk.CTkLabel(btn_row, text="")
    count_lbl.pack(side="right", padx=8)

    opt_frame = ctk.CTkFrame(app, fg_color="transparent")
    opt_frame.pack(fill="x", **pad)
    sport_row = ctk.CTkFrame(opt_frame, fg_color="transparent")
    sport_row.pack(fill="x")
    offset_row = ctk.CTkFrame(opt_frame, fg_color="transparent")
    offset_row.pack(fill="x", pady=(5, 0))
    sport_label = ctk.CTkLabel(sport_row, text="", width=150, anchor="w")
    sport_label.pack(side="left", padx=(4, 6))
    sport_var = ctk.StringVar()
    sport_menu = ctk.CTkOptionMenu(sport_row, variable=sport_var, width=210)
    sport_menu.pack(side="left", padx=4)
    offset_label = ctk.CTkLabel(offset_row, text="", width=150, anchor="w")
    offset_label.pack(side="left", padx=(4, 6))
    offset_var = ctk.StringVar()
    offset_menu = ctk.CTkOptionMenu(offset_row, variable=offset_var, width=210)
    offset_menu.pack(side="left", padx=4)

    out_var = ctk.StringVar()
    out_dir = {"path": None}
    out_frame = ctk.CTkFrame(app, fg_color="transparent")
    out_frame.pack(fill="x", **pad)
    out_label = ctk.CTkLabel(out_frame, text="")
    out_label.pack(side="left", padx=(4, 6))
    out_value = ctk.CTkLabel(out_frame, textvariable=out_var, text_color="#9aa0a6", anchor="w")
    out_value.pack(side="left", fill="x", expand=True, padx=4)
    out_btn = ctk.CTkButton(out_frame, text="", width=110)
    out_btn.pack(side="right", padx=4)

    log_box = ctk.CTkTextbox(app, height=120, font=ctk.CTkFont(family="Consolas", size=12))
    log_box.pack(fill="both", expand=True, **pad)
    log_box.configure(state="disabled")

    SPORT_VALUES = {
        "auto": None, "running": Sport.RUNNING, "cycling": Sport.CYCLING,
        "walking": Sport.WALKING, "generic": Sport.GENERIC,
    }
    SPORT_LABEL_KEYS = {
        "auto": "sport_auto", "running": "sport_running", "cycling": "sport_cycling",
        "walking": "sport_walking", "generic": "sport_generic",
    }
    OFFSET_PRESETS = {
        "zero": (0, "offset_zero"), "p1h": (3600, "offset_p1h"),
        "m1h": (-3600, "offset_m1h"), "p2h": (7200, "offset_p2h"),
        "m2h": (-7200, "offset_m2h"), "p30m": (1800, "offset_p30m"),
        "m30m": (-1800, "offset_m30m"),
    }
    sport_key = {"value": "auto"}
    offset_key = {"value": "zero"}
    offset_seconds = {"value": 0}
    sport_by_label, offset_by_label = {}, {}

    def refresh_list():
        for w in list_rows:
            w.destroy()
        list_rows.clear()
        for f in files:
            lbl = ctk.CTkLabel(list_box, text=os.path.basename(f), anchor="w",
                               font=ctk.CTkFont(size=12))
            lbl.pack(fill="x", padx=4, pady=1)
            list_rows.append(lbl)
        count_lbl.configure(text=t("files_count").format(len(files)))

    def add_files():
        paths = filedialog.askopenfilenames(
            title=t("pick_files"),
            filetypes=[(t("file_types"), "*.tcx *.gpx"),
                       ("TCX", "*.tcx"), ("GPX", "*.gpx"), ("*.*", "*.*")])
        for p in paths:
            if p not in files:
                files.append(p)
        refresh_list()

    def add_folder():
        d = filedialog.askdirectory(title=t("pick_folder"))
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

    def pick_out():
        d = filedialog.askdirectory(title=t("pick_save"))
        if d:
            out_dir["path"] = d
            out_var.set(d)

    def on_sport(value):
        if value in sport_by_label:
            sport_key["value"] = sport_by_label[value]

    def custom_offset_text():
        minutes = offset_seconds["value"] / 60
        return f"{minutes:+g} {t('minutes_short')}"

    def current_offset_text():
        key = offset_key["value"]
        return t(OFFSET_PRESETS[key][1]) if key in OFFSET_PRESETS else custom_offset_text()

    def apply_offset_labels():
        offset_by_label.clear()
        labels = []
        for key, (_, label_key) in OFFSET_PRESETS.items():
            label = t(label_key)
            offset_by_label[label] = key
            labels.append(label)
        other = t("offset_other")
        offset_by_label[other] = "other"
        labels.append(other)
        offset_menu.configure(values=labels)
        offset_var.set(current_offset_text())

    def on_offset(value):
        key = offset_by_label.get(value)
        if key in OFFSET_PRESETS:
            offset_key["value"] = key
            offset_seconds["value"] = OFFSET_PRESETS[key][0]
        elif key == "other":
            dialog = ctk.CTkInputDialog(text=t("custom_prompt"), title=t("custom_title"))
            answer = dialog.get_input()
            if answer:
                try:
                    minutes = float(answer.strip().replace(",", "."))
                    offset_seconds["value"] = minutes * 60
                    offset_key["value"] = "custom"
                except ValueError:
                    messagebox.showwarning(t("custom_title"), t("bad_offset"))
        apply_offset_labels()

    add_btn.configure(command=add_files)
    folder_btn.configure(command=add_folder)
    clear_btn.configure(command=clear_files)
    out_btn.configure(command=pick_out)
    sport_menu.configure(command=on_sport)
    offset_menu.configure(command=on_offset)

    def apply_language():
        app.title(t("window_title"))
        title.configure(text=t("title"))
        sub.configure(text=t("subtitle"))
        lang_label.configure(text=t("language"))
        add_btn.configure(text=t("add"))
        folder_btn.configure(text=t("folder"))
        clear_btn.configure(text=t("clear"))
        sport_label.configure(text=t("sport"))
        offset_label.configure(text=t("offset"))
        out_label.configure(text=t("save"))
        out_btn.configure(text=t("change"))
        convert_btn.configure(text=t("convert"))

        sport_by_label.clear()
        sport_labels = []
        for key, label_key in SPORT_LABEL_KEYS.items():
            label = t(label_key)
            sport_by_label[label] = key
            sport_labels.append(label)
        sport_menu.configure(values=sport_labels)
        sport_var.set(t(SPORT_LABEL_KEYS[sport_key["value"]]))
        apply_offset_labels()
        if out_dir["path"] is None:
            out_var.set(t("same_dir"))
        count_lbl.configure(text=t("files_count").format(len(files)))

    def log(msg):
        log_box.configure(state="normal")
        log_box.insert("end", msg + "\n")
        log_box.see("end")
        log_box.configure(state="disabled")

    def do_convert():
        ok, fail = 0, 0
        override = SPORT_VALUES[sport_key["value"]]
        for i, src in enumerate(files, 1):
            try:
                base = os.path.splitext(os.path.basename(src))[0] + ".fit"
                dst_dir = out_dir["path"] or os.path.dirname(src)
                fit_path = os.path.join(dst_dir, base)
                info = convert_to_fit(src, fit_path, sport_override=override,
                                      time_offset_s=offset_seconds["value"])
                log(f"✔ {os.path.basename(src)} → {os.path.basename(fit_path)} | "
                    f"{info['records_written']} {t('ok_count')}, "
                    f"{info['distance_m']:.0f} m, "
                    f"{info['duration_s'] / 60:.1f} {t('min_unit')}, "
                    f"{t('gps')}:{'✔' if info['has_gps'] else t('no')}, "
                    f"{t('hr')}:{'✔' if info['has_hr'] else t('hr_no')}")
                ok += 1
            except Exception as e:
                log(f"✖ {os.path.basename(src)}: {e}")
                fail += 1
            progress.set(i / len(files))
        log(t("done_summary").format(ok=ok, fail=fail))
        if fail == 0 and ok > 0:
            where = ("\n" + t("in_dir") + f"\n{out_dir['path']}") if out_dir["path"] else f"\n({t('same_dir')})"
            messagebox.showinfo(t("done"), t("done_ok").format(ok) + where)

    def start_convert():
        if not files:
            messagebox.showwarning(t("no_files_title"), t("no_files"))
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
    apply_language()
    app.mainloop()


# ---------------------------------------------------------------- CLI

def run_cli(argv):
    if len(argv) < 2:
        print("Использование: tcx2fit_gui.py [--time-offset СЕКУНДЫ] файл1.tcx|gpx [файл2 ...]")
        print("Usage: tcx2fit_gui.py [--time-offset SECONDS] file1.tcx|gpx [file2 ...]")
        print("Без аргументов запускается GUI. / Without arguments the GUI opens.")
        return 1
    import argparse
    parser = argparse.ArgumentParser(description="TCX / GPX → FIT converter")
    parser.add_argument("files", nargs="+", help="Input .tcx or .gpx files")
    parser.add_argument("--time-offset", type=float, default=0.0, metavar="SECONDS",
                        help="Shift activity time in seconds (may be negative)")
    args = parser.parse_args(argv[1:])
    rc = 0
    for src in args.files:
        try:
            fit_path = os.path.splitext(src)[0] + ".fit"
            info = convert_to_fit(src, fit_path, time_offset_s=args.time_offset)
            print(f"OK {src} -> {fit_path} ({info['records_written']} records)")
        except Exception as e:
            print(f"FAIL {src}: {e}")
            rc = 1
    return rc


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(run_cli(sys.argv))
    run_gui()
