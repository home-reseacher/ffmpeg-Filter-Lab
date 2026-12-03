#!/usr/bin/env bash
# Раскладывает скачанные из релиза файлы по папкам input/ скрипта сборки.
# Использование: ci/stage_inputs.sh <папка-с-файлами> <папка-input> <appimage|flatpak>
# Соответствие имён файлов папкам:
#   ffmpeg, ffplay, ffprobe, LICENSE*        -> ffmpeg/
#   cpython-*-install_only*.tar.gz           -> python/            (только appimage)
#   appimagetool*.AppImage                   -> tools/             (только appimage)
#   PySide6*.whl, shiboken6*.whl             -> wheels/            (только appimage, необязательно)
#   src-*, ffmpeg-*.tar.*, ffmpeg-*.zip      -> не используются (исходники ffmpeg для соблюдения GPL лежат в релизе рядом)
# Любой другой файл — ошибка: в сборку попадает только то, что названо и проверено по контрольным суммам.
set -euo pipefail
SRC="${1:?папка с файлами}"; IN="${2:?папка input}"; KIND="${3:?appimage|flatpak}"
case "$KIND" in appimage|flatpak) ;; *) echo "тип: appimage или flatpak" >&2; exit 2;; esac
mkdir -p "$IN/ffmpeg"
[ "$KIND" = appimage ] && mkdir -p "$IN/python" "$IN/tools" "$IN/wheels"
shopt -s nullglob
for f in "$SRC"/*; do
    [ -f "$f" ] || continue
    b="$(basename "$f")"
    case "$b" in
        ffmpeg|ffplay|ffprobe) install -m755 "$f" "$IN/ffmpeg/$b";;
        LICENSE*|COPYING*)     install -m644 "$f" "$IN/ffmpeg/$b";;
        src-*|ffmpeg-*.tar.*|ffmpeg-*.zip) ;;      # исходники ffmpeg (для GPL): лежат в релизе, в сборку не идут
        cpython-*-install_only*.tar.gz) [ "$KIND" = appimage ] && install -m644 "$f" "$IN/python/$b" || true;;
        appimagetool*.AppImage) [ "$KIND" = appimage ] && install -m755 "$f" "$IN/tools/$b" || true;;
        PySide6*.whl|shiboken6*.whl) [ "$KIND" = appimage ] && install -m644 "$f" "$IN/wheels/$b" || true;;
        *) echo "ОШИБКА: неизвестный файл в наборе входных данных: $b" >&2; exit 1;;
    esac
done
for t in ffmpeg ffplay ffprobe; do [ -x "$IN/ffmpeg/$t" ] || { echo "ОШИБКА: в наборе нет $t" >&2; exit 1; }; done
if [ "$KIND" = appimage ]; then
    ls "$IN"/python/cpython-*.tar.gz >/dev/null 2>&1 || { echo "ОШИБКА: в наборе нет архива python-build-standalone (cpython-…-install_only….tar.gz)" >&2; exit 1; }
    ls "$IN"/tools/appimagetool*.AppImage >/dev/null 2>&1 || { echo "ОШИБКА: в наборе нет appimagetool*.AppImage" >&2; exit 1; }
fi
echo "входные данные разложены: $IN"
