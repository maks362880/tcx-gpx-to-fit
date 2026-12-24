# FitConverter — конвертер TCX и GPX в FIT для DJI Studio

**FitConverter** — бесплатный офлайн-конвертер спортивных треков **TCX и GPX в Garmin FIT** с графическим интерфейсом для Windows. Подходит для переноса тренировок и GPS-маршрутов в **DJI Studio**, чтобы использовать их как источник данных для Dashboard.

Проект особенно полезен владельцам **Xiaomi Smart Band**, пользователям **Mi Fitness**, а также всем, кому нужно быстро преобразовать файлы **TCX to FIT** или **GPX to FIT** без онлайн-сервисов и загрузки приватных треков в интернет.

[Скачать FitConverter для Windows](https://github.com/maks362880/tcx-gpx-to-fit/releases/latest/download/FitConverter.exe) · [Все релизы](https://github.com/maks362880/tcx-gpx-to-fit/releases) · [Сообщить об ошибке](https://github.com/maks362880/tcx-gpx-to-fit/issues)

## Возможности

- Импорт файлов **TCX** и **GPX 1.0 / 1.1**.
- Создание FIT-файлов типа **Activity** для DJI Studio и совместимых приложений.
- Перенос координат GPS, времени, высоты, дистанции, скорости, пульса и каденса.
- Поддержка расширений Garmin TrackPointExtension в GPX.
- Автоматический расчёт дистанции и скорости по GPS, если их нет в исходном файле.
- Автоопределение бега, велосипеда и ходьбы; ручной выбор вида спорта.
- Пакетная конвертация нескольких файлов или всей папки.
- Проверка созданного FIT обратным чтением.
- Работа полностью **офлайн**, без регистрации и облачных сервисов.
- Готовый EXE: Python для обычного использования устанавливать не нужно.

## Быстрый старт — готовая программа

1. Откройте страницу [последнего релиза](https://github.com/maks362880/tcx-gpx-to-fit/releases/latest).
2. Скачайте **`FitConverter.exe`**.
3. Запустите файл двойным щелчком.
4. Нажмите **«Файлы TCX/GPX»** или **«Папка»** и выберите исходные треки.
5. При необходимости выберите вид спорта и папку сохранения.
6. Нажмите **«Конвертировать»**.

По умолчанию FIT-файл создаётся рядом с исходным, с тем же именем и расширением `.fit`.

> Windows SmartScreen может предупредить о неподписанном приложении: EXE собран через PyInstaller и не имеет коммерческой цифровой подписи. Исходный код полностью открыт в этом репозитории, а контрольная сумма указана в описании релиза.

## Какие данные переносятся

| Данные | TCX | GPX |
|---|---:|---:|
| Время точек | Да | Да |
| Координаты GPS | Да | Да |
| Высота | Да | Да |
| Дистанция | Да | Да / расчёт по GPS |
| Скорость | Да | Да / расчёт по GPS |
| Пульс | Да | Да, если присутствует в Extensions |
| Каденс | Да | Да, если присутствует в Extensions |
| Калории | Да | Нет, в стандартном GPX поле отсутствует |

**Важно:** GPX-точки должны содержать тег `<time>`. Точки без времени пропускаются, поскольку FIT Activity требует временную шкалу тренировки. Если в файле несколько сегментов или треков, точки объединяются и сортируются по времени.

## Самостоятельная сборка EXE для новичков

Самый простой способ — использовать готовый **`build_exe.bat`**. Он автоматически создаёт отдельную среду, устанавливает зависимости и PyInstaller, а затем собирает один EXE-файл.

### 1. Установите Python

1. Скачайте Python с [python.org/downloads](https://www.python.org/downloads/).
2. Во время установки отметьте **«Add python.exe to PATH»**.
3. Сборка проверена на **Python 3.13 / Windows 10**.

### 2. Скачайте исходный код

Нажмите на GitHub **Code → Download ZIP** и распакуйте архив в обычную папку.

Рядом должны находиться три файла:

```text
tcx2fit_gui.py
requirements.txt
build_exe.bat
```

### 3. Запустите сборку

Дважды щёлкните **`build_exe.bat`** и дождитесь сообщения `SUCCESS`.

При первой сборке нужен интернет для скачивания зависимостей. Готовый файл появится здесь:

```text
dist\FitConverter.exe
```

Сборка использует изолированную папку `.venv-build`, поэтому не изменяет пакеты основного Python. Повторный запуск BAT полностью пересобирает EXE из текущего `tcx2fit_gui.py`.

### Ручной запуск из исходников

```bat
python -m pip install -r requirements.txt
python tcx2fit_gui.py
```

### Запуск из командной строки

Можно передать один или несколько файлов:

```bat
FitConverter.exe workout.gpx
FitConverter.exe ride.tcx run.gpx
```

Или через Python:

```bat
python tcx2fit_gui.py workout.gpx ride.tcx
```

Каждый входной файл преобразуется в отдельный FIT рядом с исходником.

## Устранение неполадок

**`ModuleNotFoundError: No module named 'customtkinter'`**

```bat
python -m pip install customtkinter
```

**`ModuleNotFoundError: No module named 'fit_tool'`**

```bat
python -m pip install fit-tool
```

**BAT сообщает, что Python не найден** — переустановите Python с включённым параметром **Add python.exe to PATH**, затем закройте и снова откройте окно сборки.

**В GPX не найдены точки с временем** — экспортируйте именно трек тренировки с отметками времени, а не только маршрут или набор координат.

## Структура проекта

| Файл | Назначение |
|---|---|
| `tcx2fit_gui.py` | GUI, разбор TCX/GPX и создание FIT |
| `build_exe.bat` | Автоматическая сборка EXE одним двойным щелчком |
| `requirements.txt` | Зафиксированные версии зависимостей |

## English summary

**FitConverter is a free offline TCX/GPX to Garmin FIT converter for Windows.** It helps import Xiaomi Smart Band / Mi Fitness workouts and GPS activities into DJI Studio Dashboard. It includes a desktop GUI, batch conversion, heart-rate and cadence support, and a one-click BAT script for building a standalone EXE with PyInstaller.

**Search keywords:** TCX to FIT, GPX to FIT, TCX GPX FIT converter, Garmin FIT converter, DJI Studio Dashboard GPS, DJI Studio telemetry, Mi Fitness to FIT, Xiaomi Smart Band FIT, GPS track converter, Windows FIT converter, конвертер TCX в FIT, конвертер GPX в FIT, конвертер для DJI Studio, треки Xiaomi в FIT.

## Автор

[maks362880](https://github.com/maks362880)
