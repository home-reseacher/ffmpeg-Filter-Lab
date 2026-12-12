# Параметры сборки Windows-пакета в GitHub Actions (подставляются вместо windows/config.sh; значение EDITION задаёт workflow).
APP_NAME="ffmpeg-filter-lab"
APP_VERSION="1.0.0"
FFMPEG_EXPECT="9.0"        # ffmpeg n9.0 (GPL, win64); сборка не пойдёт, если версия другая
PYTHON_EXPECT="3.12"
PYSIDE_VERSION="6.10.2"
EDITION="expert_plus"
