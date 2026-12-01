#!/bin/sh
# Точка входа Flatpak (/app/bin/ffmpeg-filter-lab).
# Статический ffmpeg лежит в /app/bin (берётся первым). Внешние плагины LADSPA/LV2 — с хоста: его /usr виден
# в песочнице как /run/host/usr (разрешение host-os), домашние ~/.ladspa и ~/.lv2 — через разрешения filesystem.
export PATH="/app/bin:$PATH"
export LADSPA_PATH="${LADSPA_PATH:-$HOME/.ladspa/lib:$HOME/.ladspa:/run/host/usr/lib/ladspa:/run/host/usr/lib64/ladspa:/run/host/usr/lib/x86_64-linux-gnu/ladspa:/run/host/usr/local/lib/ladspa}"
export LV2_PATH="${LV2_PATH:-$HOME/.lv2:/run/host/usr/lib/lv2:/run/host/usr/lib64/lv2:/run/host/usr/lib/x86_64-linux-gnu/lv2:/run/host/usr/local/lib/lv2}"
# PySide6 из io.qt.PySide.BaseApp: если его папка пакетов не подхвачена сама, добавляем
for d in /app/lib/python3*/site-packages; do
    [ -d "$d/PySide6" ] && export PYTHONPATH="$d${PYTHONPATH:+:$PYTHONPATH}" && break
done
# Данные пользователя (настройки, пресеты, записи) — ~/.var/app/<id>/data/ffmpeg-filter-lab (XDG_DATA_HOME песочницы)
exec python3 /app/share/ffmpeg-filter-lab/ffmpeg_filter_lab_qt.py "$@"
