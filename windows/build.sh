#!/usr/bin/env bash
# Сборка портативного Windows-пакета (zip). Запускается в Git Bash на Windows (в GitHub Actions — runner windows-2022).
#   ./build.sh          полная сборка;   ./build.sh --check   только проверить входные файлы
# Входные файлы (windows/input/): app/*.py + lang.json; ffmpeg/*win64*.zip (GPL-сборка ffmpeg для Windows, не «shared»);
# python/cpython-…-x86_64-pc-windows-msvc-install_only….tar.gz (python-build-standalone). Результат: output/<имя>-<ред.>-<версия>-win64.zip
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IN="$ROOT/input"; RECIPE="$ROOT/recipe"; WORK="$ROOT/work"; OUT="$ROOT/output"
. "$ROOT/config.sh"
trap 'echo; echo "ОШИБКА: сборка прервана на строке $LINENO (команда: $BASH_COMMAND)" >&2' ERR
die() { echo; echo "ОШИБКА: $*" >&2; exit 1; }
APP_FILES="ffmpeg_filter_lab.py ffmpeg_filter_lab_qt.py ffmpeg_filter_lab_graph.py ffmpeg_filter_lab_graph_qt.py ffmpeg_filter_lab_edition.py ffmpeg_filter_lab.lang.json"
EDITION="${EDITION:-expert_plus}"

echo "== Проверка входных файлов (папка: $IN)"
problems=""; add() { problems="$problems\n  - $1"; }
for f in $APP_FILES; do [ -f "$IN/app/$f" ] || add "input/app/$f — файл программы"; done
case "$EDITION" in basic|extended|expert|expert_plus) ;; *) add "EDITION: basic, extended, expert или expert_plus (сейчас: \"$EDITION\")";; esac
FF_ZIP="$(ls "$IN"/ffmpeg/*win64*.zip 2>/dev/null | head -n1 || true)"
[ -n "$FF_ZIP" ] || add "input/ffmpeg/ffmpeg-…-win64-gpl-….zip — сборка ffmpeg для Windows (GPL, не shared)"
PY_TAR="$(ls "$IN"/python/cpython-*x86_64*windows*install_only*.tar.gz 2>/dev/null | head -n1 || true)"
[ -n "$PY_TAR" ] || add "input/python/cpython-…-x86_64-pc-windows-msvc-install_only….tar.gz — python-build-standalone для Windows"
for f in launcher.c README-win.txt; do [ -f "$RECIPE/$f" ] || add "recipe/$f"; done
command -v gcc >/dev/null 2>&1 || add "gcc (MinGW) — нужен для сборки запускающего файла"
if [ -n "$problems" ]; then printf "Не хватает:%b\n" "$problems" >&2; die "см. список выше"; fi
if [ -n "${PYTHON_EXPECT:-}" ]; then
    case "$(basename "$PY_TAR")" in cpython-"$PYTHON_EXPECT".*) ;; *) die "архив Python $(basename "$PY_TAR") не соответствует PYTHON_EXPECT=$PYTHON_EXPECT";; esac
fi
echo "  ffmpeg-архив:  $(basename "$FF_ZIP")"
echo "  Python-архив:  $(basename "$PY_TAR")"
echo "  редакция:      $EDITION"
[ "${1:-}" = "--check" ] && { echo "Проверка пройдена."; exit 0; }

NAME="$APP_NAME-${EDITION//_/-}-$APP_VERSION-win64"
PKG="$WORK/$NAME"
rm -rf "$WORK"; mkdir -p "$PKG/app" "$PKG/ffmpeg" "$OUT"

echo "== 1/6 Python"
( cd "$(dirname "$PY_TAR")" && tar -xzf "$(basename "$PY_TAR")" -C "$PKG" )        # создаёт PKG/python (относительное имя архива: у GNU tar «C:» — это «хост»)
PY="$PKG/python/python.exe"
[ -f "$PY" ] || die "в архиве Python нет python/python.exe (нужен вариант install_only)"
PYVER="$("$PY" --version 2>&1)"

echo "== 2/6 PySide6"
"$PY" -m pip install --no-cache-dir --disable-pip-version-check "PySide6-Essentials${PYSIDE_VERSION:+==$PYSIDE_VERSION}"
# библиотеки Microsoft Visual C++, нужные Qt (берутся с этой машины; кладутся рядом с python.exe — приложение не требует установки VC++ Redistributable)
for d in vcruntime140.dll vcruntime140_1.dll msvcp140.dll msvcp140_1.dll msvcp140_2.dll concrt140.dll; do
    [ -f "/c/Windows/System32/$d" ] && cp "/c/Windows/System32/$d" "$PKG/python/" || echo "  (нет $d на этой машине)"
done
export QT_QPA_PLATFORM=offscreen
"$PY" -c "import PySide6.QtWidgets, tkinter" || die "PySide6/tkinter не импортируются в собранном Python"
PYSIDE_REAL="$("$PY" -c 'import PySide6; print(PySide6.__version__)')"

echo "== 3/6 ffmpeg"
mkdir -p "$WORK/ff"
"$PY" -m zipfile -e "$FF_ZIP" "$WORK/ff"
FFEXE="$(find "$WORK/ff" -iname ffmpeg.exe | head -n1)"
[ -n "$FFEXE" ] || die "в архиве ffmpeg нет ffmpeg.exe"
FFBIN="$(dirname "$FFEXE")"
for t in ffmpeg ffplay ffprobe; do [ -f "$FFBIN/$t.exe" ] || die "в архиве ffmpeg нет $t.exe"; done
cp "$FFBIN"/*.exe "$FFBIN"/*.dll "$PKG/ffmpeg/" 2>/dev/null || cp "$FFBIN"/*.exe "$PKG/ffmpeg/"
for f in "$(dirname "$FFBIN")"/LICENSE* "$(dirname "$FFBIN")"/COPYING* "$FFBIN"/LICENSE*; do [ -f "$f" ] && cp "$f" "$PKG/ffmpeg/" || true; done
FFMPEG_VER="$("$PKG/ffmpeg/ffmpeg.exe" -version 2>/dev/null | head -n1 | sed -n 's/^ffmpeg version \([^ ]*\).*/\1/p')"
[ -n "$FFMPEG_VER" ] || die "ffmpeg.exe не запускается или не выводит версию"
if [ -n "${FFMPEG_EXPECT:-}" ]; then
    case "$FFMPEG_VER" in "$FFMPEG_EXPECT"*|n"$FFMPEG_EXPECT"*) ;; *) die "версия ffmpeg $FFMPEG_VER не соответствует FFMPEG_EXPECT=$FFMPEG_EXPECT";; esac
fi
for t in ffplay ffprobe; do "$PKG/ffmpeg/$t.exe" -version >/dev/null 2>&1 || die "$t.exe не запускается"; done
echo "  ffmpeg: $FFMPEG_VER; фильтры ladspa/lv2: $("$PKG/ffmpeg/ffmpeg.exe" -hide_banner -filters 2>/dev/null | grep -cE ' (ladspa|lv2) ' || true) из 2"

echo "== 4/6 программа"
for f in $APP_FILES; do install -m644 "$IN/app/$f" "$PKG/app/$f"; done
sed -i -E "s/^BUILD_EDITION = .*/BUILD_EDITION = \"$EDITION\"/" "$PKG/app/ffmpeg_filter_lab_edition.py"
grep -q "^BUILD_EDITION = \"$EDITION\"$" "$PKG/app/ffmpeg_filter_lab_edition.py" || die "не удалось задать редакцию (нет строки BUILD_EDITION = \"…\")"
if [ "$EDITION" = expert_plus ] && [ -f "$IN/app/preset_pack.json" ]; then install -m644 "$IN/app/preset_pack.json" "$PKG/app/"; echo "  preset_pack.json включён"; fi
cp "$RECIPE/README-win.txt" "$PKG/README-win.txt"
for f in LICENSE NOTICE.md; do [ -f "$ROOT/../$f" ] && cp "$ROOT/../$f" "$PKG/$f" || true; done

echo "== 5/6 запускающий файл и проверка"
gcc -O2 -municode -mwindows -o "$PKG/ffmpeg-filter-lab.exe" "$RECIPE/launcher.c"
mkdir -p "$WORK/home"
export FFMPEG_LAB_HOME="$WORK/home" PATH="$PKG/ffmpeg:$PATH"
"$PY" "$PKG/app/ffmpeg_filter_lab.py" --lang-check | tail -n1
# окно запускается без экрана (offscreen): если за 12 с программа не упала, старт прошёл (код 124 — «ещё работает»)
set +e
timeout 12 "$PY" "$PKG/app/ffmpeg_filter_lab_qt.py" >"$WORK/start.log" 2>&1
rc=$?
set -e
if [ "$rc" != 124 ]; then echo "--- вывод программы ---"; cat "$WORK/start.log"; die "программа завершилась при запуске (код $rc)"; fi
echo "  запуск в offscreen-режиме: работает"

echo "== 6/6 архив"
find "$PKG" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
rm -rf "$PKG/python/Lib/test" 2>/dev/null || true
ZIP="$OUT/$NAME.zip"
"$PY" - "$PKG" "$ZIP" <<'PYZ'
import os, sys, zipfile
src, dst = sys.argv[1], sys.argv[2]
top = os.path.basename(src.rstrip('/\\'))
with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for root, _dirs, files in os.walk(src):
        for f in files:
            p = os.path.join(root, f)
            z.write(p, os.path.join(top, os.path.relpath(p, src)))
PYZ
( cd "$OUT" && sha256sum "$NAME.zip" > "$NAME.zip.sha256" )
{
    echo "$APP_NAME $APP_VERSION, редакция: $EDITION — собрано $(date -u '+%Y-%m-%d %H:%M UTC')"
    echo "ffmpeg: $FFMPEG_VER ($(basename "$FF_ZIP"))"
    echo "Python: $PYVER ($(basename "$PY_TAR"))"
    echo "PySide6-Essentials: $PYSIDE_REAL"
} > "$OUT/$NAME.build-info.txt"
echo; echo "Готово: $ZIP"
