#!/bin/bash
# Сборка AppImage.  Запуск:   ./build.sh          (полная сборка)
#                             ./build.sh --check  (только проверить, всё ли лежит на своих местах)
# Что и куда класть — в README.txt рядом. Результат: output/<имя>-<версия>-x86_64.AppImage (путь печатается в конце).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IN="$ROOT/input"; RECIPE="$ROOT/recipe"; WORK="$ROOT/work"; OUT="$ROOT/output"
# shellcheck source=config.sh
. "$ROOT/config.sh"

trap 'echo; echo "ОШИБКА: сборка прервана на строке $LINENO (команда: $BASH_COMMAND)" >&2' ERR
die() { echo; echo "ОШИБКА: $*" >&2; exit 1; }
APP_FILES="ffmpeg_filter_lab.py ffmpeg_filter_lab_qt.py ffmpeg_filter_lab_graph.py ffmpeg_filter_lab_graph_qt.py ffmpeg_filter_lab_edition.py ffmpeg_filter_lab.lang.json"

# ---------------------------------------------------------------- 1. проверка входных файлов
echo "== Проверка входных файлов (папка: $IN)"
problems=""
add() { problems="$problems\n  - $1"; }
for f in $APP_FILES; do [ -f "$IN/app/$f" ] || add "input/app/$f — файл программы"; done
EDITION="${EDITION:-expert_plus}"
case "$EDITION" in basic|extended|expert|expert_plus) ;; *) add "EDITION в config.sh: basic, extended, expert или expert_plus (сейчас: \"$EDITION\")";; esac
for t in ffmpeg ffplay ffprobe; do [ -x "$IN/ffmpeg/$t" ] || add "input/ffmpeg/$t — статический бинарник (исполняемый: chmod +x)"; done
PY_TAR="$(ls "$IN"/python/cpython-*x86_64*linux*install_only*.tar.gz 2>/dev/null | head -n1 || true)"
[ -n "$PY_TAR" ] || add "input/python/cpython-…-x86_64-unknown-linux-gnu-install_only….tar.gz — архив python-build-standalone"
TOOL="$(ls "$IN"/tools/appimagetool*.AppImage 2>/dev/null | head -n1 || true)"
[ -n "$TOOL" ] || add "input/tools/appimagetool-x86_64.AppImage — программа сборки образов"
for f in AppRun ffmpeg-filter-lab.desktop ffmpeg-filter-lab.metainfo.xml ffmpeg-filter-lab.png; do [ -f "$RECIPE/$f" ] || add "recipe/$f (входит в комплект, не удаляйте)"; done
if [ -n "$problems" ]; then
    printf "Не хватает:%b\n" "$problems" >&2
    die "положите перечисленное на указанные места (см. README.txt) и запустите снова"
fi

if [ -n "$PYTHON_EXPECT" ]; then
    case "$(basename "$PY_TAR")" in cpython-"$PYTHON_EXPECT".*) ;; *) die "архив Python $(basename "$PY_TAR") не соответствует PYTHON_EXPECT=$PYTHON_EXPECT (config.sh)";; esac
fi
FFMPEG_VER="$("$IN/ffmpeg/ffmpeg" -version 2>/dev/null | head -n1 | sed -n 's/^ffmpeg version \([^ ]*\).*/\1/p')"
[ -n "$FFMPEG_VER" ] || die "input/ffmpeg/ffmpeg не запускается или не выводит версию (нужна сборка под Linux x86_64)"
if [ -n "$FFMPEG_EXPECT" ]; then
    case "$FFMPEG_VER" in "$FFMPEG_EXPECT"*|n"$FFMPEG_EXPECT"*) ;; *) die "версия ffmpeg $FFMPEG_VER не соответствует FFMPEG_EXPECT=$FFMPEG_EXPECT (config.sh)";; esac
fi
for t in ffplay ffprobe; do
    "$IN/ffmpeg/$t" -version >/dev/null 2>&1 || die "input/ffmpeg/$t не запускается (не та платформа?)"
done
# Статический бинарник (в том числе static-pie) не использует внешних .so: в выводе ldd нет строк «=> /путь/библиотека».
# (Раньше я судил по коду возврата ldd — а у static-pie он 0, поэтому статический ffmpeg ошибочно признавался динамическим.)
DYNAMIC=0
NLIBS="$(LC_ALL=C ldd "$IN/ffmpeg/ffmpeg" 2>/dev/null | grep -c '=> /' || true)"
if [ "$NLIBS" -gt 0 ]; then
    DYNAMIC=1
    echo "  ffmpeg динамический: использует $NLIBS внешних библиотек; они будут скопированы в образ (BUNDLE_FFMPEG_LIBS в config.sh)."
    LC_ALL=C ldd "$IN/ffmpeg/ffmpeg" | grep "not found" && die "у ffmpeg на этой машине не хватает библиотек (см. выше)" || true
else
    echo "  ffmpeg статический (внешних библиотек нет)."
fi
echo "  ffmpeg:        $FFMPEG_VER"
echo "  Python-архив:  $(basename "$PY_TAR")"
echo "  appimagetool:  $(basename "$TOOL")"
echo "  фильтры-плагины в ffmpeg: $("$IN/ffmpeg/ffmpeg" -hide_banner -filters 2>/dev/null | grep -cE ' (ladspa|lv2) ' || true) из 2 (ladspa, lv2)"
[ "${1:-}" = "--check" ] && { echo "Проверка пройдена."; exit 0; }

# ---------------------------------------------------------------- 2. сборка
APPDIR="$WORK/AppDir"
IMG_NAME="$APP_NAME-${EDITION//_/-}-$APP_VERSION-x86_64.AppImage"
rm -rf "$WORK"; mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib" "$APPDIR/usr/share/licenses/ffmpeg" "$APPDIR/app" "$OUT"

echo "== 1/6 Python"
tar -xzf "$PY_TAR" -C "$APPDIR"                   # создаёт AppDir/python
PY="$APPDIR/python/bin/python3"
[ -x "$PY" ] || die "в архиве Python нет python/bin/python3 (нужен вариант install_only)"
PYVER="$("$PY" --version 2>&1)"

echo "== 2/6 PySide6"
SPEC="PySide6-Essentials${PYSIDE_VERSION:+==$PYSIDE_VERSION}"
if ls "$IN"/wheels/*.whl >/dev/null 2>&1; then
    echo "  из input/wheels (без сети)"
    "$PY" -m pip install --no-index --find-links "$IN/wheels" --no-cache-dir --disable-pip-version-check "$SPEC"
else
    echo "  из PyPI (нужна сеть)${PYSIDE_VERSION:+, версия $PYSIDE_VERSION}"
    [ -n "$PYSIDE_VERSION" ] || echo "  ВНИМАНИЕ: PYSIDE_VERSION пуст — будет взята последняя версия (config.sh)"
    "$PY" -m pip install --no-cache-dir --disable-pip-version-check "$SPEC"
fi
"$PY" -c "import PySide6.QtWidgets, tkinter" || die "PySide6/tkinter не импортируются в собранном Python"
PYSIDE_REAL="$("$PY" -c 'import PySide6; print(PySide6.__version__)')"

echo "== 3/6 ffmpeg"
for t in ffmpeg ffplay ffprobe; do install -m755 "$IN/ffmpeg/$t" "$APPDIR/usr/bin/$t"; done
# библиотеки динамического ffmpeg/ffplay/ffprobe -> usr/lib (кроме системных: glibc, графика, звуковые клиенты — они берутся с машины пользователя)
bundle_libs() {
    local skip='/(ld-linux[^/]*|libc|libm|libdl|libpthread|librt|libutil|libresolv|libnsl|libGL|libGLX|libGLdispatch|libEGL|libOpenGL|libdrm|libgbm|libasound|libpulse[^/]*|libpulsecommon[^/]*|libjack[^/]*|libvulkan|libgcc_s|libmvec|libanl|libBrokenLocale|libnss_[^/]*|libthread_db|libmemusage)[.-]'
    local n=0 lib
    for t in ffmpeg ffplay ffprobe; do
        while read -r lib; do
            [ -f "$lib" ] || continue
            if printf '%s' "$lib" | grep -Eq "$skip"; then continue; fi
            [ -f "$APPDIR/usr/lib/$(basename "$lib")" ] || { cp -L "$lib" "$APPDIR/usr/lib/"; n=$((n + 1)); }
        done < <(LC_ALL=C ldd "$IN/ffmpeg/$t" 2>/dev/null | awk '/=> \//{print $3}')
    done
    echo "  скопировано библиотек ffmpeg: $n"
}
if [ "$DYNAMIC" = 1 ] && [ "${BUNDLE_FFMPEG_LIBS:-1}" = 1 ]; then bundle_libs; fi
for f in "$IN"/ffmpeg/LICENSE* "$IN"/ffmpeg/COPYING* "$IN"/ffmpeg/*.txt "$IN"/ffmpeg/*.md; do
    [ -f "$f" ] && cp "$f" "$APPDIR/usr/share/licenses/ffmpeg/" || true
done

echo "== 4/6 программа"
for f in $APP_FILES; do install -m644 "$IN/app/$f" "$APPDIR/app/$f"; done
# редакция задаётся при сборке: подставляем её в установленную копию модуля (файл в input/ не меняется)
sed -i -E "s/^BUILD_EDITION = .*/BUILD_EDITION = \"$EDITION\"/" "$APPDIR/app/ffmpeg_filter_lab_edition.py"
grep -q "^BUILD_EDITION = \"$EDITION\"$" "$APPDIR/app/ffmpeg_filter_lab_edition.py" || die "не удалось задать редакцию в ffmpeg_filter_lab_edition.py (нет строки BUILD_EDITION = \"…\")"
if [ "$EDITION" = expert_plus ] && [ -f "$IN/app/preset_pack.json" ]; then install -m644 "$IN/app/preset_pack.json" "$APPDIR/app/preset_pack.json"; echo "  набор готовых пресетов: preset_pack.json включён"; fi
install -m755 "$RECIPE/AppRun" "$APPDIR/AppRun"
sed -e "s/^Icon=.*/Icon=$APP_NAME/" "$RECIPE/ffmpeg-filter-lab.desktop" > "$APPDIR/$APP_ID.desktop"      # имя .desktop = id компонента (требует AppStream)
mkdir -p "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp "$APPDIR/$APP_ID.desktop" "$APPDIR/usr/share/applications/$APP_ID.desktop"      # AppStream ищет ярлык и здесь
cp "$RECIPE/ffmpeg-filter-lab.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/$APP_NAME.png"
cp "$RECIPE/ffmpeg-filter-lab.png" "$APPDIR/$APP_NAME.png"
cp "$RECIPE/ffmpeg-filter-lab.png" "$APPDIR/.DirIcon"
mkdir -p "$APPDIR/usr/share/metainfo"
sed -e "s/@APP_ID@/$APP_ID/g" -e "s/<release version=\"[^\"]*\"/<release version=\"$APP_VERSION\"/" "$RECIPE/ffmpeg-filter-lab.metainfo.xml" \
    > "$APPDIR/usr/share/metainfo/$APP_ID.appdata.xml"

echo "== 5/6 проверка собранного"
mkdir -p "$WORK/home"
FFMPEG_LAB_HOME="$WORK/home" PATH="$APPDIR/usr/bin:$PATH" "$PY" "$APPDIR/app/ffmpeg_filter_lab.py" --lang-check | tail -n1
if [ "$COPY_HOST_LIBS" = 1 ]; then
    # Ищем по каталогам напрямую: у обычного пользователя ldconfig часто не в PATH (/sbin), и кэш оказывался пустым.
    LIBDIRS="$(ldconfig -p 2>/dev/null | awk -F' => ' '/=>/ {sub(/\/[^\/]*$/, "", $2); print $2}' | sort -u || true)"
    LIBDIRS="$LIBDIRS $(/sbin/ldconfig -p 2>/dev/null | awk -F' => ' '/=>/ {sub(/\/[^\/]*$/, "", $2); print $2}' | sort -u || true)"
    LIBDIRS="$LIBDIRS /usr/lib64 /usr/lib /usr/lib/x86_64-linux-gnu /lib64 /lib /lib/x86_64-linux-gnu /usr/local/lib64 /usr/local/lib $(printf %s "${LD_LIBRARY_PATH:-}" | tr : " ")"
    find_lib() {
        local d f
        for d in $LIBDIRS; do [ -e "$d/$1" ] && { echo "$d/$1"; return 0; }; done
        # запасной путь: база locate (если установлена и обновлена командой updatedb)
        if command -v locate >/dev/null 2>&1; then
            f="$(locate -b "\\$1" 2>/dev/null | grep -v -e '^/home/' -e '^/tmp/' | head -n1 || true)"
            [ -n "$f" ] && [ -e "$f" ] && echo "$f"
        fi
        return 0
    }
    for lib in libxcb-cursor.so.0 libxcb-icccm.so.4 libxcb-image.so.0 libxcb-keysyms.so.1 libxcb-render-util.so.0 libxcb-xkb.so.1 libxkbcommon-x11.so.0; do
        p="$(find_lib "$lib")"
        if [ -n "$p" ]; then cp -L "$p" "$APPDIR/usr/lib/"; else echo "  на этой машине нет $lib (понадобится на целевой)"; fi
    done
fi
{
    echo "$APP_NAME $APP_VERSION, редакция: $EDITION — собрано $(date -u '+%Y-%m-%d %H:%M UTC')"
    echo "ffmpeg: $FFMPEG_VER ($([ "$DYNAMIC" = 1 ] && echo динамический, библиотеки в usr/lib || echo статический))"
    echo "Python: $PYVER ($(basename "$PY_TAR"))"
    echo "PySide6-Essentials: $PYSIDE_REAL"
    echo "sha256 ffmpeg/ffplay/ffprobe:"; (cd "$IN/ffmpeg" && sha256sum ffmpeg ffplay ffprobe)
    echo "sha256 файлов программы:"; (cd "$IN/app" && sha256sum $APP_FILES)
} > "$APPDIR/usr/share/licenses/BUILD-INFO.txt"

echo "== 6/6 образ"
chmod +x "$TOOL"
run_tool() { ARCH=x86_64 "$TOOL" --appimage-extract-and-run "$@" "$APPDIR" "$OUT/$IMG_NAME"; }      # --appimage-extract-and-run — первым (обрабатывает сам образ appimagetool)
if [ "${VALIDATE_APPSTREAM:-1}" = 1 ]; then
    # проверка описания вызывает внешние программы машины (appstreamcli, appstream-util); если они сломаны — повторяем без проверки
    run_tool || { echo; echo "Проверка AppStream не удалась (возможно, неисправна установленная на этой машине утилита) — повторяю сборку без неё."; run_tool --no-appstream; }
else
    run_tool --no-appstream
fi
chmod +x "$OUT/$IMG_NAME"
(cd "$OUT" && sha256sum "$IMG_NAME" > "$IMG_NAME.sha256")
cp "$APPDIR/usr/share/licenses/BUILD-INFO.txt" "$OUT/$IMG_NAME.build-info.txt"
[ "$KEEP_WORK" = 1 ] || rm -rf "$WORK"

echo
echo "ГОТОВО. Файлы в папке: $OUT"
ls -l "$OUT"
