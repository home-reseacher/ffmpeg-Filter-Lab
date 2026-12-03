# Параметры сборки AppImage в GitHub Actions (подставляются вместо appimage/config.sh; значение EDITION задаёт workflow).
APP_NAME="ffmpeg-filter-lab"
APP_VERSION="1.0.0"
APP_ID="io.github.ffmpegfilterlab.FilterLab"
FFMPEG_EXPECT="9.0"        # ffmpeg n9.0 (static, GPL); сборка не пойдёт, если версия другая
PYTHON_EXPECT="3.12"
PYSIDE_VERSION="6.10.2"
COPY_HOST_LIBS=1
KEEP_WORK=0
BUNDLE_FFMPEG_LIBS=1
VALIDATE_APPSTREAM=0       # на раннере нет appstream-util
EDITION="expert_plus"
