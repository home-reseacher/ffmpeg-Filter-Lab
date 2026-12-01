Сборка AppImage ffmpeg Filter Lab
=================================
Скрипт ничего не скачивает сам (кроме PySide6 через pip, если не положены wheel-файлы): версии вы выбираете сами.
Структура папки (положите файлы РОВНО так):

  appimage/
    build.sh              — запуск сборки
    config.sh             — версии и параметры (при желании отредактируйте)
    recipe/               — шаблоны из комплекта (AppRun, .desktop, значок) — не трогать
    input/                — ВСЁ, ЧТО ПОЛОЖИТЕ ВЫ:
      app/                  6 файлов программы:
                            ffmpeg_filter_lab.py  ffmpeg_filter_lab_qt.py  ffmpeg_filter_lab_graph.py
                            ffmpeg_filter_lab_graph_qt.py  ffmpeg_filter_lab_edition.py  ffmpeg_filter_lab.lang.json
      ffmpeg/               статические ffmpeg, ffplay, ffprobe ОДНОЙ версии (+ файлы LICENSE, если есть).
                            Нужны именно сборки Linux x86_64, в которых есть ffplay.
      python/               один архив python-build-standalone вида
                            cpython-3.12.*-x86_64-unknown-linux-gnu-install_only*.tar.gz
                            (страница релизов: github.com/astral-sh/python-build-standalone/releases)
      tools/                appimagetool-x86_64.AppImage (github.com/AppImage/appimagetool/releases)
      wheels/               необязательно: wheel-файлы PySide6-Essentials, shiboken6 (тогда сеть не нужна)
    output/               — СЮДА ляжет готовый AppImage (+ .sha256 и .build-info.txt)
    work/                 — временная папка сборки (создаётся и удаляется скриптом)

Порядок:
  1. Положите файлы по местам.
  2. (по желанию) в config.sh укажите FFMPEG_EXPECT (версия ffmpeg, которую вы ожидаете) и PYSIDE_VERSION.
  3. ./build.sh --check   — проверит, что всё на месте, и покажет версии.
  4. ./build.sh           — соберёт. В конце печатается папка с результатом:
        output/ffmpeg-filter-lab-<версия>-x86_64.AppImage
  Версии ffmpeg, Python и PySide6 и контрольные суммы записываются в output/…build-info.txt и внутрь образа.

Нужно на машине сборки: bash, tar, sha256sum, ldd, ldconfig (есть почти везде). Сеть — только для pip (если нет wheels).
Лицензия: если ffmpeg-сборка GPL, при распространении приложите лицензии и ссылку на исходники именно той версии, что положили.

РЕДАКЦИЯ ПАКЕТА
  В config.sh добавьте строку  EDITION="expert_plus"  (допустимо: basic, extended, expert, expert_plus; если строки нет — expert_plus).
  Сборка записывает редакцию в ffmpeg_filter_lab_edition.py внутри пакета (файл в input/app не меняется), а имя результата содержит редакцию.
  Для expert_plus: если в input/app лежит preset_pack.json (готовый набор пресетов и шаблонов, см. make_pack.py), он включается в пакет.
