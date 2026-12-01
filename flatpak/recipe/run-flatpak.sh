#!/bin/bash
# Запуск ffmpeg Filter Lab (Flatpak) целиком в папке рядом с этим скриптом — без файлов в ~/.local/share/flatpak и ~/.var.
#   ./run-flatpak.sh              — при первом запуске установить, затем запустить (аргументы передаются программе: файл для открытия и т.д.)
#   ./run-flatpak.sh install      — только установить/переустановить из .flatpak, лежащего рядом
#   ./run-flatpak.sh uninstall    — удалить приложение (данные остаются)
#   ./run-flatpak.sh purge        — удалить ВСЁ: папки flatpak-root/ и data/ (спросит подтверждение)
# Папки:  flatpak-root/  — установка Flatpak (приложение + среда KDE, несколько ГБ);  data/ — настройки, пресеты, записи.
# Нужны установленный flatpak и сеть при первой установке (среда KDE скачивается с flathub в flatpak-root).
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ID="${APP_ID:-io.github.ffmpegfilterlab.FilterLab}"
export FLATPAK_USER_DIR="$BASE/flatpak-root"        # вся установка Flatpak — здесь (действует только для этого скрипта)
DATA="$BASE/data"
die() { echo "ОШИБКА: $*" >&2; exit 1; }
command -v flatpak >/dev/null 2>&1 || die "flatpak не установлен"

installed() { flatpak info --user "$APP_ID" >/dev/null 2>&1; }
do_install() {
    local bundle
    bundle="$(ls "$BASE"/*.flatpak 2>/dev/null | head -n1 || true)"
    [ -n "$bundle" ] || die "рядом со скриптом нет файла *.flatpak"
    mkdir -p "$FLATPAK_USER_DIR" "$DATA"
    flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    flatpak install --user -y "$bundle"
}

case "${1:-run}" in
    install)   do_install ;;
    uninstall) flatpak uninstall --user -y "$APP_ID" ;;
    purge)
        read -r -p "Удалить $FLATPAK_USER_DIR и $DATA (все данные программы)? [y/N] " a
        case "$a" in y|Y|д|Д) rm -rf "$FLATPAK_USER_DIR" "$DATA"; echo "Удалено." ;; *) echo "Отменено." ;; esac ;;
    run|*)
        [ "${1:-}" = run ] && shift || true
        installed || do_install
        mkdir -p "$DATA"
        # данные программы — в data/ (переменная FFMPEG_LAB_HOME + доступ к папке из песочницы)
        exec flatpak run --user --filesystem="$DATA" --env=FFMPEG_LAB_HOME="$DATA" "$APP_ID" "$@" ;;
esac
