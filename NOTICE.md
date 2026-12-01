# Third-party components / Сторонние компоненты

ffmpeg Filter Lab is free software (GPL-3.0-or-later, see `LICENSE`). Packages built with the scripts in this repository
bundle or use the following components, which are **not** part of this repository and are supplied by the person who builds the package:

| Component | License | Notes |
|---|---|---|
| FFmpeg (`ffmpeg`, `ffplay`, `ffprobe`) | LGPL-2.1+ or GPL-2+/3 depending on the build you choose | Run as separate processes. Whoever distributes a package must also provide the source of the FFmpeg build (or a written offer) as its license requires. |
| Qt 6 and PySide6 | LGPL-3.0 | Used dynamically. |
| Python | PSF License | In AppImage packages (python-build-standalone). |
| KDE Platform, `io.qt.PySide.BaseApp` (Flatpak) | LGPL and others | From Flathub. |

Не входящие в репозиторий компоненты (ffmpeg, Python, appimagetool и т. д.) вы подбираете и кладёте в папки `input/` сами;
тот, кто распространяет готовый пакет, обязан выполнить условия их лицензий (в том числе предоставить исходники сборки FFmpeg).
Готовый набор пресетов и шаблонов (`preset_pack.json`) в репозиторий не входит.
