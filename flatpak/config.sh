# Настройки сборки Flatpak (редактируйте при необходимости). Ничего не скачивается, кроме среды выполнения Flatpak (см. ниже).

APP_NAME="ffmpeg-filter-lab"
APP_VERSION="1.0.0"
# Идентификатор приложения (обратный домен). Замените на свой.
APP_ID="io.github.ffmpegfilterlab.FilterLab"

# Версия среды KDE, ОБЯЗАТЕЛЬНО: должна существовать и у org.kde.Platform, и у io.qt.PySide.BaseApp.
# Узнать доступные:  flatpak remote-ls flathub --all | grep -E "org.kde.Platform|PySide.BaseApp"
RUNTIME_VERSION=""

# Ожидаемая версия ffmpeg (начало строки версии, например "7.1" или "9.0"). Пусто = не проверять.
FFMPEG_EXPECT=""

# 1 = если ffmpeg динамический, скопировать его библиотеки в /app/lib (статический — ничего не копируется)
BUNDLE_FFMPEG_LIBS=1

# 1 = не удалять временную папку work/ после сборки
KEEP_WORK=0

# PySide6: пусто = брать из io.qt.PySide.BaseApp (Qt должен совпадать со средой KDE точно, иначе ImportError ... Qt_6_PRIVATE_API).
# Версия, например "6.10.2" = ставить PySide6 из pip со своим Qt внутри пакета: от среды не зависит, но пакет больше
# и при сборке нужна сеть (скачивается именно эта версия с PyPI).
PYSIDE_PIP_VERSION=""

# Редакция пакета: basic (Начальная), extended (Расширенная), expert (Эксперт), expert_plus (Эксперт расширенный).
# Подставляется в ffmpeg_filter_lab_edition.py при сборке; имя файла результата содержит редакцию.
# Для expert_plus, если в input/app лежит preset_pack.json, он включается в пакет (готовый набор пресетов и шаблонов).
EDITION="expert_plus"
