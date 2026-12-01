#!/bin/bash
# Сборка Flatpak.  Запуск:   ./build.sh          (полная сборка)
#                            ./build.sh --check  (только проверить, всё ли лежит на местах)
# Что и куда класть — в README.txt рядом. Результат: output/<имя>-<версия>.flatpak (путь печатается в конце).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IN="$ROOT/input"; RECIPE="$ROOT/recipe"; WORK="$ROOT/work"; OUT="$ROOT/output"
# shellcheck source=config.sh
. "$ROOT/config.sh"
trap 'echo; echo "ОШИБКА: сборка прервана на строке $LINENO (команда: $BASH_COMMAND)" >&2' ERR
die() { echo; echo "ОШИБКА: $*" >&2; exit 1; }
APP_FILES="ffmpeg_filter_lab.py ffmpeg_filter_lab_qt.py ffmpeg_filter_lab_graph.py ffmpeg_filter_lab_graph_qt.py ffmpeg_filter_lab_edition.py ffmpeg_filter_lab.lang.json"

echo "== Проверка (папка: $ROOT)"
problems=""
add() { problems="$problems\n  - $1"; }
for f in $APP_FILES; do [ -f "$IN/app/$f" ] || add "input/app/$f — файл программы"; done
EDITION="${EDITION:-expert_plus}"
case "$EDITION" in basic|extended|expert|expert_plus) ;; *) add "EDITION в config.sh: basic, extended, expert или expert_plus (сейчас: \"$EDITION\")";; esac
for t in ffmpeg ffplay ffprobe; do [ -x "$IN/ffmpeg/$t" ] || add "input/ffmpeg/$t — бинарник (исполняемый: chmod +x)"; done
for f in launcher.sh run-flatpak.sh manifest.yml.in ffmpeg-filter-lab.desktop ffmpeg-filter-lab.metainfo.xml ffmpeg-filter-lab.png; do [ -f "$RECIPE/$f" ] || add "recipe/$f (входит в комплект, не удаляйте)"; done
command -v flatpak >/dev/null 2>&1 || add "программа flatpak не установлена на этой машине"
# flatpak-builder бывает обычной программой дистрибутива или Flatpak-приложением org.flatpak.Builder (запуск: flatpak run org.flatpak.Builder)
if command -v flatpak-builder >/dev/null 2>&1; then FB=(flatpak-builder)
elif command -v flatpak >/dev/null 2>&1 && flatpak info org.flatpak.Builder >/dev/null 2>&1; then FB=(flatpak run org.flatpak.Builder)
else FB=(); add "flatpak-builder не найден (ни программой, ни как flatpak-приложение org.flatpak.Builder)"; fi
[ -n "$RUNTIME_VERSION" ] || add "в config.sh не задан RUNTIME_VERSION (версия среды KDE; как узнать — там же в комментарии)"
if [ -n "$problems" ]; then
    printf "Не хватает:%b\n" "$problems" >&2
    die "исправьте перечисленное (см. README.txt) и запустите снова"
fi

FFMPEG_VER="$("$IN/ffmpeg/ffmpeg" -version 2>/dev/null | head -n1 | sed -n 's/^ffmpeg version \([^ ]*\).*/\1/p')"
[ -n "$FFMPEG_VER" ] || die "input/ffmpeg/ffmpeg не запускается или не выводит версию (нужна сборка под Linux x86_64)"
if [ -n "$FFMPEG_EXPECT" ]; then
    case "$FFMPEG_VER" in "$FFMPEG_EXPECT"*|n"$FFMPEG_EXPECT"*) ;; *) die "версия ffmpeg $FFMPEG_VER не соответствует FFMPEG_EXPECT=$FFMPEG_EXPECT (config.sh)";; esac
fi
for t in ffplay ffprobe; do "$IN/ffmpeg/$t" -version >/dev/null 2>&1 || die "input/ffmpeg/$t не запускается (не та платформа?)"; done
NLIBS="$(LC_ALL=C ldd "$IN/ffmpeg/ffmpeg" 2>/dev/null | grep -c '=> /' || true)"
DYNAMIC=0; [ "$NLIBS" -gt 0 ] && DYNAMIC=1
echo "  ffmpeg: $FFMPEG_VER ($([ "$DYNAMIC" = 1 ] && echo "динамический, $NLIBS библиотек" || echo статический))"
echo "  среда KDE: $RUNTIME_VERSION; id приложения: $APP_ID; flatpak-builder: ${FB[*]}"
echo "  фильтры-плагины в ffmpeg: $("$IN/ffmpeg/ffmpeg" -hide_banner -filters 2>/dev/null | grep -cE ' (ladspa|lv2) ' || true) из 2 (ladspa, lv2)"
[ "${1:-}" = "--check" ] && { echo "Проверка пройдена."; exit 0; }

# ---------------------------------------------------------------- сборка
IMG_NAME="$APP_NAME-${EDITION//_/-}-$APP_VERSION.flatpak"
rm -rf "$WORK"; mkdir -p "$WORK/stage/app" "$WORK/stage/ffmpeg" "$OUT"

echo "== 1/4 подготовка файлов"
for f in $APP_FILES; do install -m644 "$IN/app/$f" "$WORK/stage/app/$f"; done
# редакция задаётся при сборке: подставляем её в установленную копию модуля (файл в input/ не меняется)
sed -i -E "s/^BUILD_EDITION = .*/BUILD_EDITION = \"$EDITION\"/" "$WORK/stage/app/ffmpeg_filter_lab_edition.py"
grep -q "^BUILD_EDITION = \"$EDITION\"$" "$WORK/stage/app/ffmpeg_filter_lab_edition.py" || die "не удалось задать редакцию в ffmpeg_filter_lab_edition.py (нет строки BUILD_EDITION = \"…\")"
if [ "$EDITION" = expert_plus ] && [ -f "$IN/app/preset_pack.json" ]; then install -m644 "$IN/app/preset_pack.json" "$WORK/stage/app/preset_pack.json"; echo "  набор готовых пресетов: preset_pack.json включён"; fi
install -m755 "$RECIPE/launcher.sh" "$WORK/stage/app/launcher.sh"
sed -e "s/^Icon=.*/Icon=$APP_ID/" -e "s/^Exec=.*/Exec=ffmpeg-filter-lab %f/" "$RECIPE/ffmpeg-filter-lab.desktop" > "$WORK/stage/app/app.desktop"
sed -e "s/@APP_ID@/$APP_ID/g" -e "s/<release version=\"[^\"]*\"/<release version=\"$APP_VERSION\"/" "$RECIPE/ffmpeg-filter-lab.metainfo.xml" > "$WORK/stage/app/app.metainfo.xml"
cp "$RECIPE/ffmpeg-filter-lab.png" "$WORK/stage/app/app.png"
for t in ffmpeg ffplay ffprobe; do install -m755 "$IN/ffmpeg/$t" "$WORK/stage/ffmpeg/$t"; done
mkdir -p "$WORK/stage/ffmpeg/licenses"
for f in "$IN"/ffmpeg/LICENSE* "$IN"/ffmpeg/COPYING* "$IN"/ffmpeg/*.txt "$IN"/ffmpeg/*.md; do [ -f "$f" ] && cp "$f" "$WORK/stage/ffmpeg/licenses/" || true; done
if [ "$DYNAMIC" = 1 ] && [ "${BUNDLE_FFMPEG_LIBS:-1}" = 1 ]; then
    mkdir -p "$WORK/stage/ffmpeg/lib"
    skip='/(ld-linux[^/]*|libc|libm|libdl|libpthread|librt|libutil|libresolv|libnsl|libGL|libGLX|libGLdispatch|libEGL|libOpenGL|libdrm|libgbm|libgcc_s|libstdc\+\+|libasound|libpulse[^/]*|libpulsecommon[^/]*|libjack[^/]*|libvulkan)[.-]'
    for t in ffmpeg ffplay ffprobe; do
        while read -r lib; do
            [ -f "$lib" ] || continue
            if printf '%s' "$lib" | grep -Eq "$skip"; then continue; fi
            cp -L "$lib" "$WORK/stage/ffmpeg/lib/"
        done < <(LC_ALL=C ldd "$IN/ffmpeg/$t" 2>/dev/null | awk '/=> \//{print $3}')
    done
    echo "  библиотек ffmpeg скопировано: $(ls "$WORK/stage/ffmpeg/lib" | wc -l)"
fi
if [ -n "${PYSIDE_PIP_VERSION:-}" ]; then       # PySide6 из pip (со своим Qt), BaseApp не используется
    echo "  PySide6 из pip, версия $PYSIDE_PIP_VERSION (нужна сеть при сборке)"
    sed -e '/#BASEAPP$/d' -e 's/ *#PIP$//' "$RECIPE/manifest.yml.in" > "$WORK/manifest.tmp"
else
    sed -e '/#PIP$/d' -e 's/ *#BASEAPP$//' "$RECIPE/manifest.yml.in" > "$WORK/manifest.tmp"
fi
sed -e "s|@APP_ID@|$APP_ID|g" -e "s|@RUNTIME_VERSION@|$RUNTIME_VERSION|g" -e "s|@PYSIDE_VERSION@|${PYSIDE_PIP_VERSION:-}|g" "$WORK/manifest.tmp" > "$WORK/manifest.yml"

echo "== 2/4 flatpak-builder (первый раз скачает среду KDE и BaseApp — нужна сеть и подключённый flathub)"
# все временные данные сборки — в work/, а не в ~/.flatpak-builder
"${FB[@]}" --user --force-clean --disable-rofiles-fuse --install-deps-from=flathub \
    --state-dir="$WORK/state" --repo="$WORK/repo" "$WORK/builddir" "$WORK/manifest.yml"

echo "== 3/4 пакет"
flatpak build-bundle "$WORK/repo" "$OUT/$IMG_NAME" "$APP_ID"
(cd "$OUT" && sha256sum "$IMG_NAME" > "$IMG_NAME.sha256")
sed "s|io.github.ffmpegfilterlab.FilterLab|$APP_ID|" "$RECIPE/run-flatpak.sh" > "$OUT/run-flatpak.sh"; chmod +x "$OUT/run-flatpak.sh"     # запуск в своей папке
{
    echo "$APP_NAME $APP_VERSION, редакция: $EDITION ($APP_ID) — собрано $(date -u '+%Y-%m-%d %H:%M UTC')"
    echo "ffmpeg: $FFMPEG_VER ($([ "$DYNAMIC" = 1 ] && echo динамический || echo статический)); среда KDE: $RUNTIME_VERSION"
    echo "sha256 ffmpeg/ffplay/ffprobe:"; (cd "$IN/ffmpeg" && sha256sum ffmpeg ffplay ffprobe)
    echo "sha256 файлов программы:"; (cd "$IN/app" && sha256sum $APP_FILES)
} > "$OUT/$IMG_NAME.build-info.txt"
[ "$KEEP_WORK" = 1 ] || rm -rf "$WORK"

echo "== 4/4 готово. Файлы в папке: $OUT"
ls -l "$OUT"
echo
echo "Установка и запуск:"
echo "  flatpak install --user \"$OUT/$IMG_NAME\"   &&   flatpak run $APP_ID      (обычная установка)"
echo "  $OUT/run-flatpak.sh                                  (установка и запуск целиком в папке output/, без следов в системе)"
