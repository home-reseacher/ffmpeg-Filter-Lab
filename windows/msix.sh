#!/usr/bin/env bash
# MSIX-пакет для Microsoft Store поверх готового Windows-пакета (после windows/build.sh, в Git Bash на Windows).
# Результат в output/:  <имя>.msix            — без подписи: именно его загружают в Partner Center (Store подписывает сам);
#                       <имя>-test.msix/.cer — подписан временным сертификатом: ТОЛЬКО для проверки установки у себя, не распространять.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RECIPE="$ROOT/recipe"; WORK="$ROOT/work"; OUT="$ROOT/output"
. "$ROOT/config.sh"; . "$ROOT/msix.config.sh"
trap 'echo; echo "ОШИБКА: сборка MSIX прервана на строке $LINENO (команда: $BASH_COMMAND)" >&2' ERR
die() { echo; echo "ОШИБКА: $*" >&2; exit 1; }
EDITION="${EDITION:-expert_plus}"
NAME="$APP_NAME-${EDITION//_/-}-$APP_VERSION-win64"
PKG="$WORK/$NAME"
[ -f "$PKG/ffmpeg-filter-lab.exe" ] || die "нет $PKG — сначала выполните build.sh"
PY="$PKG/python/python.exe"

v="MSIX_NAME_$EDITION";    IDENTITY_NAME="${!v:-}";  [ -n "$IDENTITY_NAME" ] || die "в msix.config.sh не задано $v"
v="MSIX_DISPLAY_$EDITION"; DISPLAY_NAME="${!v:-}";   [ -n "$DISPLAY_NAME" ]  || die "в msix.config.sh не задано $v"
case "$APP_VERSION" in *.*.*.*) VERSION="$APP_VERSION";; *.*.*) VERSION="$APP_VERSION.0";; *) die "APP_VERSION вида 1.2.3";; esac
# Store требует, чтобы последняя часть версии была 0.
VERSION="${VERSION%.*}.0"

SDK="$(ls -d "/c/Program Files (x86)/Windows Kits/10/bin/"10.*/x64 2>/dev/null | sort -V | tail -n1 || true)"
MAKEAPPX="$SDK/makeappx.exe"; SIGNTOOL="$SDK/signtool.exe"
[ -f "$MAKEAPPX" ] || die "не найден makeappx.exe (нужен Windows SDK)"
export MSYS2_ARG_CONV_EXCL="*"        # Git Bash не должен «исправлять» ключи вида /d и /p
W() { cygpath -w "$1"; }

echo "== 1/4 манифест и значки (идентификатор: $IDENTITY_NAME, версия $VERSION)"
mkdir -p "$PKG/Assets"
export IDENTITY_NAME DISPLAY_NAME VERSION MSIX_PUBLISHER MSIX_PUBLISHER_DISPLAY MSIX_DESCRIPTION
"$PY" -I - "$(W "$RECIPE/AppxManifest.xml.in")" "$(W "$PKG/AppxManifest.xml")" <<'PYM'
import os, sys
from xml.sax.saxutils import quoteattr
t = open(sys.argv[1], encoding='utf-8').read()
def attr(v):  # значение внутри кавычек атрибута или текст элемента
    return quoteattr(v)[1:-1]
m = {'@IDENTITY_NAME@': os.environ['IDENTITY_NAME'], '@PUBLISHER@': os.environ['MSIX_PUBLISHER'], '@VERSION@': os.environ['VERSION'],
     '@DISPLAY@': os.environ['DISPLAY_NAME'], '@PUBLISHER_DISPLAY@': os.environ['MSIX_PUBLISHER_DISPLAY'],
     '@DESCRIPTION@': os.environ['MSIX_DESCRIPTION']}
for k, v in m.items():
    t = t.replace(k, attr(v))
open(sys.argv[2], 'w', encoding='utf-8').write(t)
PYM
QT_QPA_PLATFORM=offscreen "$PY" -I - "$(W "$RECIPE/icon.png")" "$(W "$PKG/Assets")" <<'PYI'
import sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
src, out = QImage(sys.argv[1]), sys.argv[2]
assert not src.isNull(), 'не прочитан icon.png'
for size, name in ((44, 'Square44x44Logo'), (150, 'Square150x150Logo'), (50, 'StoreLogo')):
    img = src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    assert img.save(f'{out}/{name}.png'), name
PYI

echo "== 1b/4 пакет для Microsoft Store: без кнопки доната и раздела 20 руководства"
# Только в MSIX: политика Магазина (10.8.2) требует приём пожертвований через их API. zip, AppImage и Flatpak это не затрагивает:
# zip уже собран и упакован в build.sh, а правится здесь копия в каталоге пакета.
EDF="$PKG/app/ffmpeg_filter_lab_edition.py"
sed -i -E 's/^DONATE = .*/DONATE = False/' "$EDF"
grep -q '^DONATE = False$' "$EDF" || die "не удалось выключить DONATE (нет строки DONATE = … в $EDF)"

echo "== 2/4 заготовка байт-кода (каталог пакета только для чтения)"
"$PY" -m compileall -q "$(W "$PKG/python/Lib")" "$(W "$PKG/app")" >/dev/null || true

echo "== 3/4 упаковка"
mkdir -p "$OUT"
MSIX="$OUT/$NAME.msix"
rm -f "$MSIX"
"$MAKEAPPX" pack /d "$(W "$PKG")" /p "$(W "$MSIX")" /o

echo "== 4/4 тестовая копия с временной подписью"
if [ -f "$SIGNTOOL" ]; then
    TMP="$WORK/sign"; mkdir -p "$TMP"
    PFXPW="t$RANDOM$RANDOM"
    export PFXPW PFX="$(W "$TMP/test.pfx")" CER="$(W "$OUT/$NAME-test.cer")"
    cat > "$TMP/cert.ps1" <<'PS'
$ErrorActionPreference = 'Stop'
$cert = New-SelfSignedCertificate -Type Custom -Subject $env:MSIX_PUBLISHER -KeyUsage DigitalSignature `
    -FriendlyName 'ffmpeg Filter Lab (test)' -CertStoreLocation 'Cert:\CurrentUser\My' `
    -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')
Export-Certificate -Cert $cert -FilePath $env:CER | Out-Null
$pw = ConvertTo-SecureString -String $env:PFXPW -Force -AsPlainText
Export-PfxCertificate -Cert $cert -FilePath $env:PFX -Password $pw | Out-Null
PS
    powershell -NoProfile -ExecutionPolicy Bypass -File "$(W "$TMP/cert.ps1")"
    TEST="$OUT/$NAME-test.msix"
    cp "$MSIX" "$TEST"
    "$SIGNTOOL" sign /fd SHA256 /f "$PFX" /p "$PFXPW" "$(W "$TEST")"
    rm -rf "$TMP"
else
    echo "  signtool.exe не найден — тестовая копия не создана"
fi
( cd "$OUT" && sha256sum "$NAME.msix" > "$NAME.msix.sha256" )
echo; echo "Готово: $MSIX"
