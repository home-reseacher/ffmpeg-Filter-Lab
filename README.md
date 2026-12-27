# ffmpeg Filter Lab

A helper and teaching tool for beginners and podcasters: pick ffmpeg audio filters **by ear**, then copy the resulting
filter chain. It is not an editor. / Помощник и «учитель» для начинающих и подкастеров: подбор аудиофильтров ffmpeg
на слух с копированием готовой цепочки. Это не редактор.

Interface languages: Russian, English, Ukrainian, German, Spanish, French. Built-in manual (F1).

**More / Подробнее:** [docs/index.md](docs/index.md) (English) · [docs/index.ru.md](docs/index.ru.md) (русский) ·
[Screenshots / Скриншоты](docs/screenshots.md) · [Install / Установка](docs/install.md)

## Get it / Где взять

- **Windows:** Microsoft Store — [Basic edition](https://apps.microsoft.com/detail/9ngcbtgh40x7) (Extended edition: see [docs/install.md](docs/install.md)).
- **Linux:** AppImage and Flatpak in [Releases](../../releases).
- **From source:** see below.

- **Windows:** Microsoft Store — [начальная редакция](https://apps.microsoft.com/detail/9ngcbtgh40x7) (расширенная: см. [docs/install.ru.md](docs/install.ru.md)).
- **Linux:** AppImage и Flatpak на странице [Releases](../../releases).
- **Из исходников:** см. ниже.

## Editions / Редакции

| | Basic | Extended | Expert | Expert Plus |
|---|:-:|:-:|:-:|:-:|
| Built-in ffmpeg filters, files, microphone recording, Favorites | ✔ | ✔ | ✔ | ✔ |
| Preset bank (with the belt), graph window | – | ✔ | ✔ | ✔ |
| Templates (Mid/Side, L/R, parallel and multiband) | – | – | ✔ | ✔ |
| Ready-made set of templates and presets | – | – | – | ✔ |

| | Начальная | Расширенная | Эксперт | Эксперт расширенный |
|---|:-:|:-:|:-:|:-:|
| Встроенные фильтры, файлы, запись с микрофона, «Избранное» | ✔ | ✔ | ✔ | ✔ |
| Банк пресетов (с патронташем), окно графиков | – | ✔ | ✔ | ✔ |
| Шаблоны (Mid/Side, L/R, параллельная и многополосная обработка) | – | – | ✔ | ✔ |
| Готовый набор шаблонов и пресетов | – | – | – | ✔ |

Expert and Expert Plus are coming in the next release. / Экспертная и Экспертная расширенная редакции выйдут в следующей версии.

### How the edition is chosen / Как выбирается редакция

The edition is fixed **when a package is built**: `EDITION` in `appimage/config.sh` / `flatpak/config.sh` / `windows/config.sh`
(`basic`, `extended`, `expert`, `expert_plus`) is written into `ffmpeg_filter_lab_edition.py` of the package.
The package file name contains the edition. There are no license files. Running from the sources gives the full
edition; to try another one: `FFMPEG_LAB_EDITION=basic python3 src/ffmpeg_filter_lab_qt.py`.
The settings and presets of a user live in a common data folder and survive a switch between editions.

Редакция задаётся **при сборке пакета**: параметр `EDITION` в `appimage/config.sh`, `flatpak/config.sh` и `windows/config.sh`
(`basic`, `extended`, `expert`, `expert_plus`) записывается в `ffmpeg_filter_lab_edition.py` пакета; имя файла результата
содержит редакцию. Файлов лицензий нет. Запуск из исходников даёт полную редакцию; чтобы проверить другую:
`FFMPEG_LAB_EDITION=basic python3 src/ffmpeg_filter_lab_qt.py`. Настройки и пресеты пользователя лежат в общей папке данных
и сохраняются при переходе между редакциями.

The Expert Plus data pack is `preset_pack.json` (read-only, “Ready-made” tab of the presets window). Put it into
`input/app/` before building an `expert_plus` package and it is included; `make_pack.py` builds it from your presets.
Набор Expert Plus — `preset_pack.json` (только чтение, вкладка «Готовые» окна пресетов). Положите его в `input/app/` перед
сборкой `expert_plus`, и он войдёт в пакет; собирается `make_pack.py` из ваших пресетов.

### Source code and editions / Исходный код и редакции

The source code is open (GPL). Editions are different feature sets in different packages and a way to support the
project, **not** a protection against changing the code: anyone may build any edition from the sources. Until the Expert and
Expert Plus editions are released, everything is free; what happens after that will be announced separately.

Исходный код открыт (GPL). Редакции — разные наборы возможностей в разных пакетах и способ поддержать проект, а **не**
защита от изменения кода: любой может собрать любую редакцию из исходников. До выхода Экспертной и Экспертной расширенной
редакций всё бесплатно; что будет дальше, объявим отдельно.

## Repository layout / Устройство репозитория

- `src/` — the program (copy its files into `appimage/input/app/`, `flatpak/input/app/` or `windows/input/app/` before building a package);
- `appimage/`, `flatpak/`, `windows/` — build scripts (see `README.txt` in each); `ci/` and `.github/workflows/` — package builds in GitHub Actions (see `ci/README.md`);
- `docs/` — detailed pages in English and Russian: [overview](docs/index.md), [installation](docs/install.md), [screenshots](docs/screenshots.md) (images are in `docs/img/`); `tools/` — author's tools;
- `NOTICE.md` — third-party components (ffmpeg, Qt, Python…); `DONATE.md` — supporting the project.

`src/` — программа (перед сборкой пакета скопируйте её файлы в `appimage/input/app/`, `flatpak/input/app/` или `windows/input/app/`);
`appimage/`, `flatpak/`, `windows/` — скрипты сборки (см. `README.txt`); `ci/` и `.github/workflows/` — сборка пакетов в GitHub Actions (см. `ci/README.md`);
`docs/` — подробные страницы по-русски и по-английски: [обзор](docs/index.ru.md), [установка](docs/install.ru.md), [скриншоты](docs/screenshots.ru.md) (картинки в `docs/img/`); `tools/` — инструменты автора;
`NOTICE.md` — сторонние компоненты; `DONATE.md` — поддержка проекта.

## Files / Файлы

- `ffmpeg_filter_lab_qt.py` — the main (PySide6) application; `ffmpeg_filter_lab.py` — the shared core (also a Tk version,
  for source use only; Tk is not packaged).
- `ffmpeg_filter_lab_graph*.py` — graph modules; `ffmpeg_filter_lab_edition.py` — the edition (set at build time) and the preset pack reader.
- `ffmpeg_filter_lab.lang.json` — all texts, the manual and translations.
- `make_pack.py` — the author's tool that builds `preset_pack.json` from your presets.

## Running from source / Запуск из исходников

```
python3 src/ffmpeg_filter_lab_qt.py [file]
```

Requires Python 3, PySide6 and ffmpeg/ffplay/ffprobe (in `PATH` or at the paths set in the constants at the top of
`ffmpeg_filter_lab.py`). For testing a given edition from the sources: `FFMPEG_LAB_EDITION=expert python3 ffmpeg_filter_lab_qt.py`.

## Поддержать проект / Support the project

Программа свободная и работает без пожертвований. Добровольная поддержка (криптовалюта) — на странице [DONATE.md](DONATE.md).

The program is free and works without donations. Voluntary support (cryptocurrency) is described in [DONATE.md](DONATE.md).

[![Ko-fi](https://img.shields.io/badge/ko--fi-support-blue)](https://ko-fi.com/bvv2001)
