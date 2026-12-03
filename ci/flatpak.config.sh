# Параметры сборки Flatpak в GitHub Actions (подставляются вместо flatpak/config.sh; значение EDITION задаёт workflow).
APP_NAME="ffmpeg-filter-lab"
APP_VERSION="1.0.0"
APP_ID="io.github.ffmpegfilterlab.FilterLab"
RUNTIME_VERSION="6.10"
FFMPEG_EXPECT="9.0"
BUNDLE_FFMPEG_LIBS=1
KEEP_WORK=0
PYSIDE_PIP_VERSION="6.10.2"   # PySide6 из pip со своим Qt: не зависит от версии Qt в среде KDE
EDITION="expert_plus"
