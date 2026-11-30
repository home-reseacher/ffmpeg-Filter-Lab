ffmpeg Filter Lab is a helper and teaching tool for beginners and podcasters, not an editor. You try ffmpeg audio filters by ear, then copy the resulting filter chain.

Filters and chains

Browse ffmpeg audio filters and edit their parameters. Boolean parameters use a true/false selector.
Build a working chain and apply it with live preview playback.
There is also a free-form -af line for typing or pasting a chain by hand.

Presets: chains and templates

Chains and templates are stored in three places: a bank (paged, with a picker window), a belt (quick-access slots) and favorites.
A displaced item goes back to the bank only if it came from the bank. Otherwise it is deleted.
Menus let you record a working chain or a working template into a chosen slot.

Graphs

Separate graph modules (ffmpeg_filter_lab_graph*.py) draw visualizations for both the Tk and Qt versions, including a spectrogram and a waterfall.
The "haze" effect is an independent setting with a strength of 5–50% (default 10), changeable in the settings window.

Recording and playback

Record from a microphone or an output monitor into the recordings/ folder.
A green glowing edge on the Play button shows that playback is running.

Documentation and translations

Built-in documentation (a manual with numbered sections) lives in the language file, together with all interface text.
Six languages: Russian, English, Ukrainian, German, Spanish and French, with about 700 keys. A language-check script verifies that the keys are used.

Code and packaging

A Tk version (ffmpeg_filter_lab.py, also the shared core) and a Qt (PySide6) version.
Linux packages: an AppImage and a Flatpak, each built by a script with input/ and output/ folders. ffmpeg is bundled, plugins stay external, and user data stays outside the package.

Next steps discussed: Windows and macOS builds (ffmpeg for each platform, microphone input, signing on macOS), and a public GitHub repository with Actions to build all packages.
