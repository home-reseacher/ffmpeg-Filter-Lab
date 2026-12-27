# Установка

[English](install.md) · [Обзор](index.ru.md) · [Скриншоты](screenshots.ru.md)

## Windows

**Microsoft Store** (рекомендуется). Найдите «ffmpeg Filter Lab» или используйте ссылки:

- Начальная редакция: <https://apps.microsoft.com/detail/9ngcbtgh40x7>
- Расширенная редакция: `<ссылка на расширенную редакцию>`

В пакете Store уже есть ffmpeg и ffplay, ничего дополнительно ставить не нужно.

Микрофон используется только когда вы нажимаете кнопку записи; записи остаются на вашем компьютере (Музыка → ffmpeg-filter-lab).

## Linux

Скачайте пакет нужной редакции со страницы [Releases](../../../releases).

- **AppImage:** сделайте файл исполняемым и запустите.
  ```
  chmod +x ffmpeg-filter-lab-<редакция>-<версия>-x86_64.AppImage
  ./ffmpeg-filter-lab-<редакция>-<версия>-x86_64.AppImage
  ```
- **Flatpak:** установите скачанный файл.
  ```
  flatpak install --user ffmpeg-filter-lab-<редакция>-<версия>.flatpak
  ```

Сверьте скачанное с `SHA256SUMS.txt` из того же релиза:
```
sha256sum -c SHA256SUMS.txt --ignore-missing
```

## Из исходников

Программа — приложение на Python с интерфейсом на Qt (PySide6). Нужны Python 3, PySide6 и ffmpeg с ffplay в `PATH`. Запуск:
```
python3 ffmpeg_filter_lab_qt.py
```
По умолчанию используется полная редакция; чтобы попробовать другую: `FFMPEG_LAB_EDITION=basic python3 ffmpeg_filter_lab_qt.py` (basic, extended, expert, expert_plus).

## Где хранятся данные

Настройки и пресеты лежат в профиле пользователя (Windows: `%APPDATA%\ffmpeg-filter-lab`). Удаление этой папки удаляет их.
