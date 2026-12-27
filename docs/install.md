# Install

[Русский](install.ru.md) · [Overview](index.md) · [Screenshots](screenshots.md)

## Windows

**Microsoft Store** (recommended). Search for "ffmpeg Filter Lab" or use the links:

- Basic edition: <https://apps.microsoft.com/detail/9ngcbtgh40x7>
- Extended edition: `<ссылка на расширенную редакцию>`

The Store package already contains ffmpeg and ffplay; nothing else needs to be installed.

The microphone is used only if you press the record button; recordings stay on your computer (Music → ffmpeg-filter-lab).

## Linux

Download a package for your edition from [Releases](../../../releases).

- **AppImage:** make the file executable and run it.
  ```
  chmod +x ffmpeg-filter-lab-<edition>-<version>-x86_64.AppImage
  ./ffmpeg-filter-lab-<edition>-<version>-x86_64.AppImage
  ```
- **Flatpak:** install the downloaded file.
  ```
  flatpak install --user ffmpeg-filter-lab-<edition>-<version>.flatpak
  ```

Check the download against `SHA256SUMS.txt` from the same release:
```
sha256sum -c SHA256SUMS.txt --ignore-missing
```

## From source

The program is a Python application with a Qt (PySide6) interface. You need Python 3, PySide6 and ffmpeg with ffplay available in `PATH`. Run:
```
python3 ffmpeg_filter_lab_qt.py
```
By default the full edition is used; to try another edition: `FFMPEG_LAB_EDITION=basic python3 ffmpeg_filter_lab_qt.py` (basic, extended, expert, expert_plus).

## Data location

Settings and presets are stored in your user profile (Windows: `%APPDATA%\ffmpeg-filter-lab`). Deleting that folder removes them.
