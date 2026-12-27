# ffmpeg Filter Lab

[Русский](index.ru.md) · [Screenshots](screenshots.md) · [Install](install.md) · [Back to README](../README.md)

ffmpeg Filter Lab is a graphical builder for ffmpeg audio filter chains. You assemble a chain from ffmpeg's built-in filters and from external LADSPA and LV2 plugins, move the sliders and hear the result on your own file right away.

It is a helper and a teaching tool for choosing filters **by ear**, not an audio editor. The finished chain is copied as an `-af` string or as a ready ffmpeg command, saved to a file, or applied to a whole file.

The program knows nothing about the filters in advance: the list, value limits, defaults and explanations are read from ffmpeg itself. So you always get exactly the filters and parameters present in your ffmpeg build.

## What it does

- Builds a chain of ffmpeg audio filters; every parameter has a slider and an explanation line.
- Plays the result immediately, with a selected fragment of your file or a recording from the microphone.
- Supports LADSPA and LV2 plugins.
- Shows a chart of the signal without sound ("virtual signal").
- Saves presets: favourites (all editions); the bandolier and the bank of presets organised in pages (Extended edition and above).
- Copies the chain as an `-af` string or a ready ffmpeg command, saves it or applies it to a whole file.
- Interface in six languages: Russian, English, Ukrainian, German, Spanish, French.

## Editions

The edition is fixed when the program is built. Your settings and presets are kept when you switch editions; whatever an edition does not support is simply hidden.

| Edition | Adds |
|---|---|
| **Basic** | Built-in ffmpeg filters, file handling, microphone recording, Favorites |
| **Extended** | The preset bank (with the bandolier) and the graph window |
| **Expert** (next release) | Templates ("Template" mode: Mid/Side, left/right, parallel and multiband processing) |
| **Expert Plus** (next release) | A ready-made set of templates and presets (read-only; apply to the working chain or save a copy) |

The source code is open (GPL). Editions are different feature sets in different packages and a way to support the project, not protection against code changes.

## Where to get it

See [Install](install.md): Microsoft Store (Windows), AppImage and Flatpak (Linux), or run from source.

## Feedback and support

- Bug reports, ideas and strings that did not parse: [Issues](../../../issues).
- Support the project: [DONATE.md](../DONATE.md) (optional; the program works fully without it).
