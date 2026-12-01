Сборка Flatpak ffmpeg Filter Lab
================================
Всё, что нужно положить, — в input/. Ничего не скачивается, кроме среды выполнения Flatpak (KDE Platform, SDK и
io.qt.PySide.BaseApp): их ставит flatpak-builder при первой сборке (нужны сеть и подключённый flathub).

  flatpak/
    build.sh, config.sh   — запуск и настройки
    recipe/               — шаблоны из комплекта (манифест, запуск, ярлык, значок) — не трогать
    input/
      app/                  6 файлов программы: ffmpeg_filter_lab.py  ffmpeg_filter_lab_qt.py  ffmpeg_filter_lab_graph.py
                            ffmpeg_filter_lab_graph_qt.py  ffmpeg_filter_lab_edition.py  ffmpeg_filter_lab.lang.json
                            (в ffmpeg_filter_lab.py константы FFMPEG_PATH/FFPLAY_PATH/FFPROBE_PATH должны быть пустыми '')
      ffmpeg/               ffmpeg, ffplay, ffprobe ОДНОЙ версии (те же, что для AppImage; лучше статические) + файлы LICENSE
    output/               — СЮДА ляжет готовый .flatpak (+ .sha256 и .build-info.txt)
    work/                 — временная папка (создаётся и удаляется скриптом; кэш flatpak-builder тоже здесь)

Порядок:
  1. Установите flatpak и flatpak-builder (пакетом дистрибутива ИЛИ Flatpak-приложением:  flatpak install flathub org.flatpak.Builder —
     скрипт найдёт и его), подключите flathub.
  2. Выберите версию среды KDE:   flatpak remote-ls flathub --all | grep -E "org.kde.Platform|PySide.BaseApp"
     Нужна версия, которая есть у ОБОИХ (например 6.9) — впишите её в config.sh (RUNTIME_VERSION).
  3. Положите файлы в input/, при желании измените APP_ID в config.sh.
  4. ./build.sh --check   — проверка и показ версий.   ./build.sh   — сборка.
  5. Установка:  flatpak install --user output/ffmpeg-filter-lab-<версия>.flatpak ;  запуск:  flatpak run <APP_ID>

Данные пользователя во Flatpak:  ~/.var/app/<APP_ID>/data/ffmpeg-filter-lab/
Внешние плагины LADSPA/LV2 берутся с системы (/usr/lib/ladspa, /usr/lib/lv2 …) и из ~/.ladspa, ~/.lv2 (чтение).

Что не проверено (в моей среде нет flatpak): сама сборка и запуск. Места риска:
  * версия RUNTIME_VERSION должна быть у Platform, SDK и BaseApp;
  * нет ли pactl в среде (иначе список микрофонов из одного пункта «по умолчанию»);
  * подхватывает ли python3 пакеты PySide6 из BaseApp (в launcher.sh есть запасной PYTHONPATH);
  * ffplay из вашей сборки должен выдавать звук через PulseAudio внутри песочницы.

Запуск целиком в одной папке (без файлов в ~/.local/share/flatpak и ~/.var):
  build.sh кладёт в output/ скрипт run-flatpak.sh. Запустите  output/run-flatpak.sh  — он создаст рядом папки flatpak-root/ (установка Flatpak
  вместе со средой KDE, несколько ГБ) и data/ (настройки, пресеты, записи) и запустит программу. Команды: install, uninstall, purge (удалить всё).
  Папку output/ можно перенести в любое место вместе с .flatpak и этими двумя папками.

РЕДАКЦИЯ ПАКЕТА
  В config.sh добавьте строку  EDITION="expert_plus"  (допустимо: basic, extended, expert, expert_plus; если строки нет — expert_plus).
  Сборка записывает редакцию в ffmpeg_filter_lab_edition.py внутри пакета (файл в input/app не меняется), а имя результата содержит редакцию.
  Для expert_plus: если в input/app лежит preset_pack.json (готовый набор пресетов и шаблонов, см. make_pack.py), он включается в пакет.
