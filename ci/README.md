# Сборка пакетов в GitHub Actions

Workflow `build-packages` (вкладка **Actions** → *build-packages* → **Run workflow**) собирает AppImage, Flatpak и портативный zip для Windows выбранной
редакции (или всех четырёх). Он ничего не берёт «последнего» и без проверки: входные файлы лежат в **релизе вашего же репозитория**
и проверяются по контрольным суммам из `ci/inputs.sha256`.

## Один раз: подготовить входные данные

1. Возьмите ровно те файлы, которые вы используете для локальной сборки:
   - `ffmpeg`, `ffplay`, `ffprobe` — **ffmpeg n9.0 (static, GPL)**, Linux x86_64. Загружайте как три отдельных файла с этими именами;
   - `LICENSE*` / `COPYING*` из архива ffmpeg (если есть);
   - `cpython-3.12.*-x86_64-unknown-linux-gnu-install_only*.tar.gz` (python-build-standalone) — для AppImage;
   - `appimagetool-x86_64.AppImage` — для AppImage;
   - по желанию `PySide6_Essentials-….whl` и `shiboken6-….whl` (иначе PySide6 версии из `ci/appimage.config.sh` скачает pip);
   - для Windows: `ffmpeg-….-win64-gpl-….zip` — GPL-сборка ffmpeg 9.0 для Windows **без «shared»** (в имени должно быть `win64`; файл не переименовывайте)
     и `cpython-3.12.*-x86_64-pc-windows-msvc-install_only*.tar.gz` (python-build-standalone, тот же релиз, что и для Linux);
   - **исходники этой сборки ffmpeg** (архив с кодом и скриптами сборки) под именем `src-…` или `ffmpeg-….tar.*` (например, `ffmpeg-9.0.3.tar.bz2`) — они в сборку не идут,
     но лежат в релизе рядом: для GPL вы обязаны дать получателю исходники той версии, что распространяете.
2. Создайте релиз с тегом **`build-inputs`** (Releases → Draft a new release → тег `build-inputs`) и загрузите туда эти файлы.
   (Через `gh`: `gh release create build-inputs ./файлы/* --title build-inputs --notes "входные данные для сборки"`.)
3. Посчитайте контрольные суммы и вставьте строки в `ci/inputs.sha256`:
   ```
   cd папка-с-файлами && sha256sum * 
   ```
   В файле должны быть **все** файлы релиза. Если файла там нет или сумма не совпала — сборка остановится.
4. Закоммитьте `ci/inputs.sha256`.

## Запуск

*Actions → build-packages → Run workflow*: редакция (`all` — все четыре), тег релиза (по умолчанию `build-inputs`) и три галочки: AppImage, Flatpak, Windows.
Результат — в разделе **Artifacts** запуска (`appimage-<редакция>`, `flatpak-<редакция>`, `windows-<редакция>`: пакет, `.sha256`, `…build-info.txt`).

## Параметры

Версии и параметры сборки — `ci/appimage.config.sh` и `ci/flatpak.config.sh` (в них: ffmpeg 9.0, Python 3.12, PySide6 6.10.2,
Flatpak runtime 6.10). Меняйте их здесь, а не в `appimage/config.sh` и `flatpak/config.sh`: на GitHub они подставляются поверх.
Значение `EDITION` задаёт workflow, в этих файлах оно ничего не значит.

## Что не делается в CI

- Набор готовых пресетов `preset_pack.json` (платные данные) в публичный репозиторий и релиз не кладётся, поэтому пакеты
  `expert_plus` из CI собираются **без него**. Его добавляют при локальной сборке (`input/app/preset_pack.json`).
- Проверить, что приложение запускается и звучит, CI не может: это делаете вы на своей машине.

## MSIX для Microsoft Store

Галочка **msix** (вместе с Windows) добавляет к zip два файла MSIX: `….msix` — без подписи, его загружают в Partner Center
(Store подписывает пакет сам), и `…-test.msix` + `…-test.cer` — подписанная временным сертификатом копия **только для проверки
установки у себя** (сертификат ставят в «Доверенные лица», потом двойной щелчок по `-test.msix`); её распространять нельзя.
Параметры — `ci/msix.config.sh`: после регистрации в Partner Center впишите туда Identity Name, Publisher и PublisherDisplayName
для каждой редакции ТОЧНО так, как они указаны в Product identity; пока там временные значения, в Store такой пакет не принимается.
