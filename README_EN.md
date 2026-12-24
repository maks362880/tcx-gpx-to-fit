# FitConverter — TCX and GPX to FIT Converter for DJI Studio

[Русская версия / Russian README](README.md)

**FitConverter** is a free, fully offline **TCX and GPX to Garmin FIT** converter for Windows. It converts fitness activities and GPS tracks into FIT `Activity` files that can be used as a data source for **DJI Studio Dashboard**.

It is especially useful for **Xiaomi Smart Band** and **Mi Fitness** users who export TCX files, and for anyone who needs a fast **TCX to FIT** or **GPX to FIT** converter without uploading private tracks to an online service.

[Download FitConverter for Windows](https://github.com/maks362880/tcx-gpx-to-fit/releases/latest/download/FitConverter.exe) · [All releases](https://github.com/maks362880/tcx-gpx-to-fit/releases) · [Report an issue](https://github.com/maks362880/tcx-gpx-to-fit/issues)

## Features

- Imports **TCX** and **GPX 1.0 / 1.1** tracks.
- Switchable **Russian / English** graphical interface.
- **Time offset / timestamp correction** for tracks with incorrect watch, camera or device time.
- Preset offsets of **±30 minutes and ±1 or 2 hours**, plus a custom offset in minutes.
- Produces FIT **Activity** files for DJI Studio and compatible applications.
- Transfers GPS position, timestamps, elevation, distance, speed, heart rate and cadence.
- Supports Garmin TrackPointExtension values embedded in GPX `extensions`.
- Estimates distance and speed from GPS when the source file does not provide them.
- Automatic sport detection for running, cycling and walking, with a manual override.
- Batch conversion of multiple selected files or an entire folder.
- Verifies every generated FIT file by reading it back.
- Works **offline**: no account, cloud service or network connection is required.
- Ready-to-run Windows EXE: Python is not required for normal use.

## Quick start with the prebuilt EXE

1. Open the [latest release page](https://github.com/maks362880/tcx-gpx-to-fit/releases/latest).
2. Download **`FitConverter.exe`**.
3. Double-click the executable to start it.
4. Click **“＋ TCX/GPX Files”** or **“📁 Folder”** and select your source tracks.
5. Optionally choose the sport, time offset and output directory.
6. Click **“▶ Convert to FIT”**.

By default, each `.fit` file is saved next to its source file with the same base name. The convert button is fixed in a bottom footer and remains visible when the window is resized.

> Windows SmartScreen may display a warning for an unsigned application. The EXE is built with PyInstaller and is not signed with a commercial code-signing certificate. The complete source code is available in this repository, and each release description includes a SHA-256 checksum.

## Switching between English and Russian

Select **“English”** or **“Русский”** in the **Language / Язык** menu at the top of the window. All application buttons, menus, labels and dialogs switch immediately. The language selection affects only the user interface, not the FIT data.

## Fixing incorrect track time with Time Offset

If a watch, camera or export device had the wrong clock or time zone, use **Time offset**:

- Choose a preset: **±30 minutes, ±1 hour or ±2 hours**.
- Or choose **Custom value…** and enter an offset in minutes, for example `60`, `-30`, `135` or `-90`.

A **positive** value moves timestamps **forward in time**. A **negative** value moves them **backward**.

Examples:

- A track is **2 hours 15 minutes behind** the video → enter `135`.
- A track is **30 minutes ahead** of the video → enter `-30`.
- A camera timestamps are off by one hour → choose `+1 hour` or `−1 hour`, depending on the direction.

The offset is applied to every trackpoint timestamp and to the activity start/end times. **Duration, GPS coordinates, heart rate and distance are not changed.** Source TCX/GPX files are never modified.

## Supported data

| Data | TCX | GPX |
|---|---:|---:|
| Point timestamps | Yes | Yes |
| GPS coordinates | Yes | Yes |
| Elevation | Yes | Yes |
| Distance | Yes | From source or estimated from GPS |
| Speed | Yes | From source or estimated from GPS |
| Heart rate | Yes | Yes, when present in `extensions` |
| Cadence | Yes | Yes, when present in `extensions` |
| Calories | Yes | No — standard GPX does not contain calories |

**Important:** GPX trackpoints must include `<time>`. Points without timestamps are skipped because a FIT `Activity` requires a timeline. If a file contains multiple tracks or segments, timed trackpoints are combined and sorted by timestamp.

## Build EXE yourself — step by step for beginners

The easiest method is the included **`build_exe.bat`**. It creates an isolated Python environment, installs dependencies and PyInstaller, and builds a single executable automatically.

### 1. Install Python

1. Download Python from [python.org/downloads](https://www.python.org/downloads/).
2. During installation, select **“Add python.exe to PATH”**.
3. The build has been tested with **Python 3.13 on Windows 10**.

### 2. Download the source code

On GitHub, click **Code → Download ZIP**, then extract the ZIP to a normal folder.

These three files must stay together:

```text
tcx2fit_gui.py
requirements.txt
build_exe.bat
```

### 3. Run the build

Double-click **`build_exe.bat`** and wait for `SUCCESS`.

An internet connection is required on the first run to download dependencies. The compiled program will be placed at:

```text
dist\FitConverter.exe
```

The BAT file uses `.venv-build`, an isolated environment that does not alter the packages installed in your main Python installation. Running the BAT again rebuilds the EXE from the current `tcx2fit_gui.py`.

### Run from source manually

```bat
python -m pip install -r requirements.txt
python tcx2fit_gui.py
```

### Command-line conversion

Convert one or several files:

```bat
FitConverter.exe workout.gpx
FitConverter.exe ride.tcx run.gpx
```

Set a time offset **in seconds** with `--time-offset`:

```bat
FitConverter.exe --time-offset 3600 workout.gpx
FitConverter.exe --time-offset -5400 workout.gpx
```

The first command adds one hour; the second subtracts one hour and 30 minutes. Using Python:

```bat
python tcx2fit_gui.py --time-offset 3600 workout.gpx
```

Each input file produces a separate FIT file next to the source.

## Troubleshooting

**`ModuleNotFoundError: No module named 'customtkinter'`**

```bat
python -m pip install customtkinter
```

**`ModuleNotFoundError: No module named 'fit_tool'`**

```bat
python -m pip install fit-tool
```

**The BAT script says Python was not found** — install Python again with **Add python.exe to PATH** enabled, then close and reopen the build window.

**No GPX trackpoints with time were found** — export a timestamped activity track rather than a route containing only coordinates.

## Project files

| File | Purpose |
|---|---|
| `tcx2fit_gui.py` | GUI, TCX/GPX parsers, time offset and FIT generation |
| `build_exe.bat` | One-double-click EXE build |
| `requirements.txt` | Pinned application dependencies |
| `README.md` | Complete Russian documentation |
| `README_EN.md` | This English documentation |

## Search keywords

TCX to FIT, GPX to FIT, TCX GPX FIT converter, Garmin FIT converter, DJI Studio Dashboard GPS, DJI Studio telemetry, DJI Studio workout overlay, Mi Fitness to FIT, Xiaomi Smart Band FIT, Xiaomi Smart Band 9 Pro, GPS track converter, shift GPX timestamps, fix incorrect FIT time, align watch and camera timestamps, Windows FIT converter, Python PyInstaller GUI, конвертер TCX в FIT, конвертер GPX в FIT, сдвиг времени трека, конвертер для DJI Studio.

## Author

[maks362880](https://github.com/maks362880)
