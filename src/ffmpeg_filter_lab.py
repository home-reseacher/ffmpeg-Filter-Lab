#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ffmpeg Filter Lab — подбор параметров аудиофильтров ffmpeg ползунками.

Скрипт сам читает список аудиофильтров и их параметры из ВАШЕГО ffmpeg
(`ffmpeg -filters`, `ffmpeg -h filter=ИМЯ`), поэтому доступны все встроенные
одновходовые аудиофильтры (A->A), а ползунки/списки/флажки строятся по типам
и диапазонам из справки.

Плагины LADSPA (внешние фильтры): папки с *.so указываются константой LADSPA_DIRS ниже,
ключом --ladspa ПАПКИ или переменной LADSPA_PATH; найденные плагины добавляются в общий список
с приставкой «ladspa:». Проверка: python3 ffmpeg_filter_lab.py --ladspa-list

Плагины LV2 (нужна сборка ffmpeg с --enable-lv2): папки с пакетами *.lv2 указываются константой
LV2_DIRS ниже, ключом --lv2 ПАПКИ или переменной LV2_PATH; плагины появляются в списке с приставкой «lv2:».
Проверка: python3 ffmpeg_filter_lab.py --lv2-list

Кнопка «Виртуальный сигнал…» открывает плавающее окно: цепочка (или только выбранный фильтр) прогоняется
через искусственный сигнал — белый шум (АЧХ), тон (спектр, гармоники, осциллограмма) или ступени уровня
(динамика компрессора/лимитера) — и результат рисуется без звука. Обновляется при каждой правке.

Запуск:   python3 ffmpeg_filter_lab.py [файл.wav]
Проверка: python3 ffmpeg_filter_lab.py --selftest      (без GUI)

Нужно: python3 с tkinter (Ubuntu/Debian: sudo apt install python3-tk),
ffmpeg и ffplay в PATH. Сторонние пакеты Python не нужны.
"""
import argparse
import atexit
import glob
import math
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, unquote, urljoin, urlparse

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from tkinter import font as tkfont
except ImportError:          # логика ниже работает и без tkinter (для --selftest)
    tk = ttk = filedialog = messagebox = tkfont = None

# ============================================================================
#  ЯЗЫК И ВНЕШНИЙ ВИД.
#  * Все тексты интерфейса лежат в ОДНОМ внешнем файле переводов  settings/ffmpeg_filter_lab.lang.json  (в папке settings рядом со
#    скриптом). Чтобы добавить язык, достаточно дописать его код в "languages" и перевод к каждому ключу в
#    "strings" — скрипт править не нужно. Проверка файла:  python3 ffmpeg_filter_lab.py --lang-check
#  * Язык, шрифты, цвета и толщина линий графиков — в файле  settings/ffmpeg_filter_lab.settings.json  (создаётся
#    при первом запуске; пустое значение "" = взять из системы). Всё это же меняется кнопкой «Настройки».
#  Пути можно переопределить переменными окружения FFMPEG_LAB_LANG_FILE и FFMPEG_LAB_SETTINGS.
#  Язык: ключ --lang КОД  >  файл настроек  >  язык системы (если его нет среди языков — английский).
# ============================================================================
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# Папки рядом со скриптами:  settings/ — все файлы настроек JSON (настройки, патронташ/избранное/банк цепочек и шаблонов);
# filters/ — цепочки, сохранённые на диск отдельными файлами; templates/ — шаблоны (графы), сохранённые отдельными файлами;
# icons/ — значки кнопок (*.png): недостающие создаются при запуске, любой можно заменить своим файлом того же имени.
#
# Где лежат эти папки (DATA_DIR): рядом со скриптом; если там нельзя писать (AppImage, Flatpak — программа внутри пакета только для
# чтения) — в папке данных пользователя ($XDG_DATA_HOME/ffmpeg-filter-lab, обычно ~/.local/share/ffmpeg-filter-lab). Явно — переменной
# окружения FFMPEG_LAB_HOME.


def _data_dir():
    env = os.environ.get('FFMPEG_LAB_HOME')
    if env and env.strip():
        return os.path.abspath(os.path.expanduser(env.strip()))
    if os.access(SCRIPT_DIR, os.W_OK):
        return SCRIPT_DIR
    base = os.environ.get('XDG_DATA_HOME') or os.path.join(os.path.expanduser('~'), '.local', 'share')
    return os.path.join(base, 'ffmpeg-filter-lab')


DATA_DIR = _data_dir()
SETTINGS_DIR = os.path.join(DATA_DIR, 'settings')
FILTERS_DIR = os.path.join(DATA_DIR, 'filters')
TEMPLATES_DIR = os.path.join(DATA_DIR, 'templates')
ICONS_DIR = os.path.join(DATA_DIR, 'icons')
RECORDINGS_DIR = os.path.join(DATA_DIR, 'recordings')      # записи с микрофона (кнопка «Микрофон»)
LANG_FILE = os.environ.get('FFMPEG_LAB_LANG_FILE') or os.path.join(SETTINGS_DIR, 'ffmpeg_filter_lab.lang.json')
SETTINGS_FILE = os.environ.get('FFMPEG_LAB_SETTINGS') or os.path.join(SETTINGS_DIR, 'ffmpeg_filter_lab.settings.json')
PRESETS_FILE = os.environ.get('FFMPEG_LAB_PRESETS') or os.path.join(SETTINGS_DIR, 'ffmpeg_filter_lab.presets.json')
TPL_PRESETS_FILE = os.environ.get('FFMPEG_LAB_TPL_PRESETS') or os.path.join(SETTINGS_DIR, 'ffmpeg_filter_lab.templates.json')


def ensure_dirs():
    """Создаёт папки settings, filters, templates, icons; файлы настроек и пресетов прежней версии (лежали рядом со скриптом)
    переносятся в settings один раз — только если нового файла ещё нет."""
    for d in (SETTINGS_DIR, FILTERS_DIR, TEMPLATES_DIR, ICONS_DIR, RECORDINGS_DIR):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass
    packaged = DATA_DIR != SCRIPT_DIR        # программа в пакете (только чтение): файлы из пакета копируются, а не переносятся
    for new in (SETTINGS_FILE, PRESETS_FILE, TPL_PRESETS_FILE, LANG_FILE):
        old = os.path.join(SCRIPT_DIR, os.path.basename(new))
        if packaged and new != LANG_FILE:
            continue
        if os.path.dirname(os.path.abspath(new)) != SETTINGS_DIR or not os.path.isfile(old):
            continue
        if packaged:                         # файл переводов из пакета: копируем, если своего ещё нет или в пакете версия новее
            try:
                if not os.path.exists(new) or os.path.getmtime(old) > os.path.getmtime(new):
                    if os.path.exists(new):
                        shutil.copy2(new, new + '.bak')        # свои правки переводов не пропадают
                    shutil.copy2(old, new)
            except OSError:
                pass
            continue
        # файл переводов, положенный рядом со скриптом (новая версия), заменяет более старый из settings; остальные — только если нового нет
        newer = new == LANG_FILE and os.path.exists(new) and os.path.getmtime(old) > os.path.getmtime(new)
        if not os.path.exists(new) or newer:
            try:
                shutil.move(old, new)
            except OSError:
                pass


ensure_dirs()

# "" (или 0 для размеров) = взять значение из системы / оставить по умолчанию
DEFAULT_SETTINGS = {
    'language': '',                  # код языка интерфейса ("" = язык системы)
    'scale': 2.0,                    # во сколько раз увеличить все шрифты и размеры
    'font_family': '',               # шрифт интерфейса ("" = системный)
    'font_size': 0,                  # базовый размер шрифта в пунктах (0 = системный), затем × scale
    'text_color': '',                # цвет основного текста ("" = системный)
    'param_name_size': 7,            # размер названий параметров фильтра
    'param_name_color': '',          # их цвет ("" = как основной текст)
    'heading_size': 5,               # размер подписей разделов
    'title_size': 13,                # размер названия выбранного фильтра
    'hint_size': 9,                  # размер пояснений под параметрами
    'hint_color': '#777777',         # цвет пояснений
    'status_color': '#555555',       # цвет строки состояния и описаний
    'error_color': '#aa0000',        # цвет сообщений об ошибках
    'info_color': '#006644',         # цвет информационных сообщений журнала
    'tooltip_size': 9,               # размер текста всплывающих подсказок
    'tooltip_background': '#fff8d6',
    'tooltip_color': '#222222',
    'selected_color': '#e8590c',     # выбранный параметр: движок, рамка строки, значок
    'slider_color': '#2e86de',       # движок ползунка
    'slider_trough_color': '#c5d3e6',  # желоб ползунка
    'theme': 'system',               # тема версии на Qt: 'system', 'light' или 'dark'; в Tk не используется
    'window_color': '',              # поверх темы (Qt): фон окон ("" = из темы)
    'base_color': '',                # поверх темы (Qt): фон полей ввода и списков
    'button_color': '',              # поверх темы (Qt): цвет обычных кнопок
    'button_style': '3d',            # вид кнопок в версии на Qt: 'flat' (плоский), '3d' (объёмный) или 'ridge' (с валиком); в Tk не используется
    'button_rim': 3,                 # толщина валика вокруг кнопки (стиль 'ridge'), px
    'button_radius': 3,              # скругление кнопок в версии на Qt (до масштабирования)
    'graph_font_family': '',         # шрифт надписей на графиках ("" = как в интерфейсе)
    'graph_font_size': 7,            # размер надписей на графиках
    'graph_text_color': '',          # цвет надписей на графиках ("" = системный)
    'graph_background': '',          # фон графика ("" = системный фон полей ввода)
    'graph_grid_color': '',          # сетка ("" = подбирается по фону и тексту)
    'graph_axis_color': '',          # рамка и нулевая линия ("" = подбирается)
    'graph_input_color': '#9aa5b1',  # линия сигнала на входе
    'graph_output_color': '#2e86de',  # линия сигнала после фильтров
    'graph_warn_color': '#c92a2a',   # предупреждения (перегрузка, ошибки)
    'graph_input_width': 2,          # толщина линии входного сигнала
    'graph_output_width': 2,         # толщина линии выходного сигнала
    'graph_grid_width': 1,           # толщина линий сетки
    'heat_brightness': 100,          # яркость спектрограммы и «водопада», % (20..100); ползунок в окне графиков, запоминается сам
    'mic_seconds': 10,               # запись с микрофона (кнопка рядом с «Открыть файл»): длительность, с
    'mic_source': '',                # выбранный источник записи (запоминается сам; пусто = системный по умолчанию)
    'heat_haze_strength': 10,        # «Дымка»: сколько фона графика подмешивается к палитре, % (5..50)
    'heat_haze': 0,                  # 1 = «Дымка»: приглушение смешиванием с фоном графика вместо затемнения; 0 = затемнение
    'heat_scheme': 'D',              # цветовая гамма спектрограммы и «водопада»: D, R, G, B или BW (кнопки в окне графиков; запоминается сама)
}
CFG = dict(DEFAULT_SETTINGS)
SETTINGS_NOTES = []                  # замечания к файлу настроек (показываются в журнале)
LANG = 'ru'
LANGUAGES = {}                       # код -> название на своём языке
_TR = {}                             # ключ -> {код языка: текст}
LANG_ERROR = ''


def coerce_setting(k, v):
    """Приводит значение настройки k к нужному типу; неверное -> ValueError."""
    d = DEFAULT_SETTINGS[k]
    if isinstance(d, (int, float)) and not isinstance(d, bool):
        v = float(v)
        if v < 0:
            raise ValueError(k)
        if k == 'heat_brightness':
            return int(max(20, min(100, round(v))))
        if k == 'heat_haze':
            return 1 if v else 0
        if k == 'heat_haze_strength':
            return int(max(5, min(50, round(v))))
        if k == 'mic_seconds':
            return int(max(1, min(600, round(v))))
        return int(v) if isinstance(d, int) and v.is_integer() else v
    v = str(v).strip()
    if k == 'theme' and v not in ('system', 'light', 'dark'):
        raise ValueError(k)
    if k == 'button_style' and v not in ('flat', '3d', 'ridge'):
        raise ValueError(k)
    if k == 'heat_scheme':
        v = v.upper()
        if v not in ('D', 'R', 'G', 'B', 'BW'):
            raise ValueError(k)
    if k.endswith('color') or k in ('tooltip_background', 'graph_background'):
        if v and not re.fullmatch(r'#[0-9a-fA-F]{6}|[A-Za-z]+', v):
            raise ValueError(k)
    return v


def load_settings(path=None):
    """Читает файл настроек поверх значений по умолчанию (неверные значения игнорируются с замечанием)."""
    import json
    global CFG
    CFG = dict(DEFAULT_SETTINGS)
    del SETTINGS_NOTES[:]
    path = path or SETTINGS_FILE
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        SETTINGS_NOTES.append('%s: %s' % (path, e))
        return False
    for k, v in (data.items() if isinstance(data, dict) else ()):
        if k not in DEFAULT_SETTINGS:
            continue                     # служебные и неизвестные ключи (например, "_help") пропускаются
        try:
            v = coerce_setting(k, v)
        except (TypeError, ValueError):
            SETTINGS_NOTES.append('%s: %r' % (k, v))
            continue
        CFG[k] = v
    return True


def save_settings(path=None, cfg=None):
    import json
    cfg = cfg or CFG
    data = {'_help': tr('settings_help')}
    data.update({k: cfg.get(k, DEFAULT_SETTINGS[k]) for k in DEFAULT_SETTINGS})
    with open(path or SETTINGS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')


def load_lang_file(path=None):
    """Читает файл переводов. -> '' или текст ошибки."""
    import json
    global _TR, LANGUAGES, LANG_ERROR
    path = path or LANG_FILE
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        _TR = data['strings']
        LANGUAGES = {k: str(v) for k, v in data['languages'].items()}
        LANG_ERROR = ''
    except (OSError, ValueError, KeyError, AttributeError) as e:
        _TR, LANGUAGES = {}, {}
        LANG_ERROR = 'Language file not found or broken: %s (%s)' % (path, e)
    return LANG_ERROR


def tr(key):
    """Текст по ключу на текущем языке; если перевода нет — английский, затем русский, затем сам ключ."""
    d = _TR.get(key)
    if not d:
        return key
    return d.get(LANG) or d.get('en') or d.get('ru') or key


_PRS = None


def loc(text):
    """Название страницы или описание готового пресета на языке интерфейса. Тексты берутся из файла переводов (ключи prs.*) и
    подбираются по русскому оригиналу: если пользователь изменил текст, показывается его текст как есть."""
    global _PRS
    if not text:
        return text
    if _PRS is None or _PRS[0] is not _TR:
        _PRS = (_TR, {v['ru'].strip(): v for k, v in _TR.items() if k.startswith('prs.') and isinstance(v, dict) and v.get('ru')})
    e = _PRS[1].get(text.strip())
    return (e.get(LANG) or text) if e else text


def system_language():
    """Язык системы (из переменных окружения/локали), если он есть среди языков файла переводов; иначе английский."""
    import locale
    cands = [os.environ.get(k) for k in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG')]
    try:
        cands.append(locale.getlocale()[0])
    except Exception:       # noqa: BLE001
        pass
    for c in cands:
        for part in (c or '').split(':'):
            code = part.split('.')[0].split('_')[0].split('@')[0].strip().lower()
            if code in LANGUAGES:
                return code
    return 'en' if 'en' in LANGUAGES or not LANGUAGES else 'ru'


def set_language(code):
    global LANG
    code = (code or '').strip().lower()
    LANG = code if code in LANGUAGES else system_language()
    return LANG


def _early_language():
    for i, a in enumerate(sys.argv):
        if a == '--lang' and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith('--lang='):
            return a.split('=', 1)[1]
    return CFG['language']


load_settings()
load_lang_file()
set_language(_early_language())

SCALE = float(CFG['scale'])             # во сколько раз увеличить шрифты и размеры (--scale)

# --- значения, которые вычисляются из настроек и системы в apply_settings() (до этого — запасные)
UI_FAMILY = 'TkDefaultFont'
TEXT_COLOR = ''
SLIDER_COLOR, SLIDER_TROUGH_COLOR, SELECTED_COLOR = CFG['slider_color'], CFG['slider_trough_color'], CFG['selected_color']
HINT_COLOR, STATUS_COLOR, ERROR_COLOR, INFO_COLOR = CFG['hint_color'], CFG['status_color'], CFG['error_color'], CFG['info_color']
PARAM_NAME_SIZE = CFG['param_name_size']
VS_BG, VS_GRID, VS_AXIS, VS_TEXT = '#ffffff', '#e1e5ea', '#8a94a0', '#44505c'
VS_IN, VS_OUT, VS_WARN = CFG['graph_input_color'], CFG['graph_output_color'], CFG['graph_warn_color']
GRAPH_IN_W, GRAPH_OUT_W, GRAPH_GRID_W = CFG['graph_input_width'], CFG['graph_output_width'], CFG['graph_grid_width']
GRAPH_FAMILY = 'TkDefaultFont'


def _rgb(color, default=(255, 255, 255)):
    c = str(color or '').strip()
    m = re.fullmatch(r'#([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})', c)
    if m:
        return tuple(int(g, 16) for g in m.groups())
    try:
        r, g, b = tk._default_root.winfo_rgb(c)
        return (r // 257, g // 257, b // 257)
    except Exception:       # noqa: BLE001
        return default


def blend(c1, c2, t):
    """Смесь цветов: t=0 -> c1, t=1 -> c2 (результат #rrggbb)."""
    a, b = _rgb(c1), _rgb(c2, (0, 0, 0))
    return '#%02x%02x%02x' % tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def apply_settings():
    """Вычисляет итоговые шрифты и цвета: что в настройках пусто — берётся из системы. Вызывать после создания окна Tk."""
    global UI_FAMILY, TEXT_COLOR, SLIDER_COLOR, SLIDER_TROUGH_COLOR, SELECTED_COLOR, PARAM_NAME_SIZE
    global HINT_COLOR, STATUS_COLOR, ERROR_COLOR, INFO_COLOR, VS_BG, VS_GRID, VS_AXIS, VS_TEXT, VS_IN, VS_OUT, VS_WARN
    global GRAPH_IN_W, GRAPH_OUT_W, GRAPH_GRID_W, GRAPH_FAMILY
    c = CFG
    sys_family, sys_fg, sys_bg = 'TkDefaultFont', '#000000', '#ffffff'
    try:
        sys_family = tkfont.nametofont('TkDefaultFont').actual('family')
        st = ttk.Style()
        sys_fg = st.lookup('TLabel', 'foreground') or sys_fg
        sys_bg = st.lookup('TEntry', 'fieldbackground') or sys_bg
    except Exception:       # noqa: BLE001
        pass
    UI_FAMILY = c['font_family'] or sys_family
    GRAPH_FAMILY = c['graph_font_family'] or UI_FAMILY
    TEXT_COLOR = c['text_color'] or ''
    SLIDER_COLOR, SLIDER_TROUGH_COLOR, SELECTED_COLOR = c['slider_color'], c['slider_trough_color'], c['selected_color']
    HINT_COLOR, STATUS_COLOR, ERROR_COLOR, INFO_COLOR = c['hint_color'], c['status_color'], c['error_color'], c['info_color']
    PARAM_NAME_SIZE = c['param_name_size']
    VS_BG = c['graph_background'] or sys_bg
    VS_TEXT = c['graph_text_color'] or c['text_color'] or sys_fg
    VS_GRID = c['graph_grid_color'] or blend(VS_BG, VS_TEXT, 0.13)
    VS_AXIS = c['graph_axis_color'] or blend(VS_BG, VS_TEXT, 0.5)
    VS_IN, VS_OUT, VS_WARN = c['graph_input_color'], c['graph_output_color'], c['graph_warn_color']
    GRAPH_IN_W, GRAPH_OUT_W, GRAPH_GRID_W = c['graph_input_width'], c['graph_output_width'], c['graph_grid_width']


def ui_font(size, bold=False):
    """Шрифт интерфейса (кортеж для Tk): семейство — из настроек/системы, размер — в «условных» единицах × масштаб."""
    return (UI_FAMILY, max(6, fs(size)), 'bold' if bold else 'normal')


def text_kw():
    """Параметры цвета основного текста для ttk.Label и т.п. (пусто = системный)."""
    return {'foreground': TEXT_COLOR} if TEXT_COLOR else {}



# ============================================================================
#  НАСТРОЙКИ: пути к программам ffmpeg. Можно оставить пустыми — тогда они
#  ищутся в PATH. Указывать можно файл или папку, где лежат программы, например:
#      FFMPEG_PATH = '/opt/ffmpeg-7.1/bin/ffmpeg'    # ffplay и ffprobe возьмутся из этой же папки
#      FFMPEG_PATH = '/opt/ffmpeg-6.1/bin'           # или просто папка сборки
#  Если FFPLAY_PATH пуст, а FFMPEG_PATH указан, ffplay берётся из папки ffmpeg
#  (чтобы версии совпадали). Заданный, но неверный путь даёт ошибку, а не тихий откат в PATH.
#  Переключаться между 7.1 и 6.1 можно без правки файла:
#      python3 ffmpeg_filter_lab.py --ffmpeg /opt/ffmpeg-6.1/bin файл.wav
#  Приоритет: ключи --ffmpeg/--ffplay/--ffprobe  >  переменные окружения
#  FFMPEG_LAB_FFMPEG/FFMPEG_LAB_FFPLAY/FFMPEG_LAB_FFPROBE  >  эти константы  >  PATH.
# ============================================================================
FFMPEG_PATH = '/usr/local/ffmpeg-n9.0-static-gpl/bin'
FFPLAY_PATH = '/usr/local/ffmpeg-n9.0-static-gpl/bin'     # если пусто — ищется рядом с ffmpeg, затем в PATH
FFPROBE_PATH = '/usr/local/ffmpeg-n9.0-static-gpl/bin'    # необязательно (нужен только для «продолжения с места» после правок)

#  ПЛАГИНЫ LADSPA. Папки, где лежат библиотеки *.so, через двоеточие, например:
#      LADSPA_DIRS = '/usr/lib/ladspa:/home/me/my_plugins'
#  Пусто — берётся переменная окружения LADSPA_PATH, а если и её нет — стандартные
#  папки (~/.ladspa/lib, /usr/local/lib/ladspa, /usr/lib/ladspa и т.п.).
#  Приоритет: ключ --ladspa  >  FFMPEG_LAB_LADSPA  >  LADSPA_DIRS  >  LADSPA_PATH  >  стандартные папки.
#  Плагины (с одним или двумя аудиовходами и таким же числом выходов) появляются в общем списке
#  фильтров с приставкой «ladspa:» и настраиваются теми же ползунками.
LADSPA_DIRS = ''

#  ПЛАГИНЫ LV2 (в ffmpeg — фильтр lv2, нужна сборка с --enable-lv2). Папки, В КОТОРЫХ лежат пакеты
#  вида ИМЯ.lv2 (а не сами пакеты), через двоеточие, например:
#      LV2_DIRS = '/usr/local/lib/lv2:/home/me/.lv2'
#  Пусто — берётся переменная окружения LV2_PATH, а если и её нет — стандартные папки
#  (~/.lv2, /usr/local/lib/lv2, /usr/lib/lv2 и т.п.).
#  Приоритет: ключ --lv2  >  FFMPEG_LAB_LV2  >  LV2_DIRS  >  LV2_PATH  >  стандартные папки.
#  Плагины с одним или двумя аудиовходами и таким же числом выходов появляются в списке с приставкой «lv2:».
LV2_DIRS = '/usr/local/lv2-plugins'

#  ЦВЕТА, ШРИФТЫ, ТОЛЩИНА ЛИНИЙ И ЯЗЫК — в файле настроек ffmpeg_filter_lab.settings.json (см. выше).
# ============================================================================


def fs(n):
    """Размер в пикселях/пунктах с учётом масштаба."""
    return int(round(n * SCALE))


def shade(color, k):
    """Темнее (k<1) или светлее (k>1) цвета #rrggbb; при неверном значении возвращает его как есть."""
    m = re.fullmatch(r'#([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})', str(color).strip())
    if not m:
        return color
    return '#%02x%02x%02x' % tuple(max(0, min(255, int(round(int(g, 16) * k)))) for g in m.groups())


SLIDER_STYLE = 'Lab.Horizontal.TScale'


def setup_slider_style():
    """Цвет движка/желоба и подсветка выбранного (в фокусе) ползунка."""
    try:
        st = ttk.Style()
        st.configure(SLIDER_STYLE, background=SLIDER_COLOR, troughcolor=SLIDER_TROUGH_COLOR,
                     bordercolor=shade(SLIDER_COLOR, 0.7), lightcolor=SLIDER_COLOR, darkcolor=shade(SLIDER_COLOR, 0.8))
        sel, sel_d = SELECTED_COLOR, shade(SELECTED_COLOR, 0.8)
        st.map(SLIDER_STYLE, background=[('focus', sel), ('active', shade(SLIDER_COLOR, 1.15))],
               lightcolor=[('focus', sel)], darkcolor=[('focus', sel_d)], bordercolor=[('focus', shade(SELECTED_COLOR, 0.65))])
    except Exception:       # noqa: BLE001 — тема без таких настроек: останутся стандартные цвета
        pass


NUMERIC = {'double', 'float', 'int', 'int64', 'uint64', 'duration'}
INTLIKE = {'int', 'int64', 'uint64'}

# Цепочка из вопроса — подставляется в поле импорта как пример.
USER_CHAIN = (
    "highpass=f=380,lowpass=f=2100,"
    "afftfilt=real='hypot(re,im)*sin(0.07)':imag='hypot(re,im)*cos(0.07)':win_size=512:overlap=0.75,"
    "acompressor=threshold=-32dB:ratio=18:attack=3:release=25:makeup=9,"
    "aecho=0.7:0.55:25:0.25,volume=1.69"
)

# ----------------------------------------------------------------------------
#  Числа
# ----------------------------------------------------------------------------
_DB = re.compile(r'^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*dB\s*$', re.I)
_BOUNDS = {
    'I64_MAX': 9.223372036854775807e18, 'I64_MIN': -9.223372036854775808e18,
    'UINT64_MAX': 1.8446744073709552e19,
    'INT_MAX': 2147483647.0, 'INT_MIN': -2147483648.0, 'UINT_MAX': 4294967295.0,
    'FLT_MAX': 3.40282347e38, '-FLT_MAX': -3.40282347e38,
    'DBL_MAX': 1.7976931348623157e308, '-DBL_MAX': -1.7976931348623157e308,
    'inf': math.inf, '-inf': -math.inf,
}


def parse_bound(tok):
    t = tok.strip()
    if t in _BOUNDS:
        return _BOUNDS[t]
    try:
        return float(t)
    except ValueError:
        return None


def _executable(p):
    return os.path.isfile(p) and os.access(p, os.X_OK)


def find_tool(name, *candidates, near=None):
    """Ищет программу. candidates — по приоритету (ключ, переменная окружения, константа);
    пустые пропускаются. Если путь указан, но неверен — это ошибка, молча в PATH не уходим.
    near — файл другой программы из этого же комплекта: сначала ищем в её папке.
    Возвращает (путь или None, текст ошибки или None)."""
    for c in candidates:
        if not c or not str(c).strip():
            continue
        p = os.path.expanduser(str(c).strip().strip('"\''))
        if os.path.isdir(p):
            p = os.path.join(p, name)
        elif os.sep not in p and not os.path.exists(p):
            p = shutil.which(p) or p                 # голое имя («ffmpeg») ищем в PATH, а не в текущей папке
        if _executable(p):
            return os.path.abspath(p), None
        return None, tr('find_tool.1') % (name, c)
    if near:
        p = os.path.join(os.path.dirname(near), name)
        if _executable(p):
            return p, None
    p = shutil.which(name)
    return (p, None) if p else (None, tr('find_tool.2') % name)


class Tools:
    def __init__(self, ff=None, fp=None, probe=None, errors=None):
        self.ff, self.fp, self.probe, self.errors = ff, fp, probe, errors or []


def resolve_tools(cli_ff=None, cli_fp=None, cli_probe=None):
    env = os.environ.get
    ff_cfg = cli_ff or env('FFMPEG_LAB_FFMPEG') or FFMPEG_PATH
    ff, e1 = find_tool('ffmpeg', ff_cfg)
    near = ff if (ff and ff_cfg) else None      # ffplay/ffprobe берём из той же сборки
    fp, e2 = find_tool('ffplay', cli_fp, env('FFMPEG_LAB_FFPLAY'), FFPLAY_PATH, near=near)
    pr, _ = find_tool('ffprobe', cli_probe, env('FFMPEG_LAB_FFPROBE'), FFPROBE_PATH, near=near)
    return Tools(ff, fp, pr, [e for e in (e1, e2) if e])


TOOLS = None          # заполняется в main(); если None — App определяет пути сам


def tool_version(path):
    """'4.4.2' из первой строки `программа -version` (или None)."""
    try:
        out = subprocess.run([path, '-version'], capture_output=True, text=True, errors='replace',
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r'version\s+(\S+)', out.splitlines()[0]) if out.strip() else None
    return m.group(1) if m else None


def to_number(s):
    """Число из строки; понимает «-32dB» (возвращает линейный множитель)."""
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    m = _DB.match(s)
    if m:
        return 10 ** (float(m.group(1)) / 20)
    try:
        v = float(s)
    except ValueError:
        return None
    return None if math.isnan(v) else v


def fmt_num(v, is_int):
    return str(int(round(v))) if is_int else '%.6g' % v


def truthy(s):
    return str(s).strip().lower() in ('1', 'true', 'yes', 'on')


# ----------------------------------------------------------------------------
#  Разбор справки ffmpeg
# ----------------------------------------------------------------------------
# Строка списка `ffmpeg -filters`: «флаги имя порты описание». Формат слегка менялся между версиями (6/7/8/9),
# поэтому флаги — любые 3–4 символа без пробелов, а порты — любые «входы->выходы» из букв A V N |.
FILTER_LINE = re.compile(r'^\s*([A-Za-z.|]{2,4})\s+(\S+)\s+([AVNavn|]+\s*->\s*[AVNavn|]+)\s*(.*)$')
OPT_RE = re.compile(r'^(\s+)([A-Za-z0-9_][\w.\-]*)\s+<([^>]+)>\s*(.*)$')        # имя <тип> флаги описание
CONST_RE = re.compile(r'^(\s+)(\S+)\s+(\S+)\s*(.*)$')                   # имя значение флаги описание
FLAGS_CH = set('EDFVASXRBTPI.')


def split_flags(rest):
    """Отделяет колонку флагов ('..F.A....T.') от начала описания; число символов не важно."""
    m = re.match(r'^(\S+)\s*(.*)$', rest)
    if m and len(m.group(1)) >= 6 and set(m.group(1)) <= FLAGS_CH:
        return m.group(1), m.group(2)
    return '..F.A......', rest      # колонки флагов нет — считаем обычным аудиопараметром
FROM_RE = re.compile(r'\(from (\S+) to (\S+)\)')
DEFAULT_RE = re.compile(r'\(default ("[^"]*"|[^)]*)\)\s*$')


class Opt:
    def __init__(self, name, typ, flags, desc):
        self.names = [name]
        self.type = typ
        self.flags = flags
        self.desc = desc
        self.lo = self.hi = None
        self.default = None
        self.title = None           # человекочитаемое имя (у контролов LADSPA)
        self.required = False       # писать всегда (у контролов LADSPA без значения по умолчанию ffmpeg требует явное значение)
        self.consts = []            # (имя, значение, описание)
        self.log = False            # логарифмическая шкала (pprops:logarithmic у контролов LV2)
        self.runtime = 'T' in flags
        # скрыть: только для видео, read-only/export, deprecated (по буквам: не зависит от позиций)
        self.hidden = ('V' in flags and 'A' not in flags) or any(c in flags for c in 'XRP')

    @property
    def name(self):
        return self.names[0]

    def enum_names(self):
        seen, out = set(), []
        for n, v, _ in self.consts:
            if v not in seen:
                seen.add(v)
                out.append(n)
        return out

    def signature(self):
        return (self.type, self.flags, self.desc, self.lo, self.hi,
                self.default, tuple(self.consts))


class FilterSpec:
    def __init__(self, name, timeline=False, commands=False):
        self.name = name
        self.desc = ''
        self.timeline = timeline
        self.commands = commands
        self.options = []           # то, что показываем / собираем в строку
        self.shorthand = []         # порядок позиционных аргументов (name=1:2:3)
        self.n_in = self.n_out = 0
        self.dynamic = False
        self.raw = ''
        self.ladspa = None          # (путь к .so, имя библиотеки, метка плагина) у плагинов LADSPA
        self.lv2 = None             # (URI плагина, имя пакета .lv2, путь к пакету) у плагинов LV2
        self.unsupported = []       # требуемые возможности LV2, которых нет в ffmpeg

    def find(self, key):
        for o in self.options:
            if key in o.names:
                return o
        return None


def alias_like(a, b):
    """Похожи ли имена на «основное имя / псевдоним» (f ~ frequency, starti ~ start, measured_i ~ measured_I).
    Нужно, чтобы не склеивать разные параметры с одинаковым описанием (biquad: a1, a2, b0, b1, b2)."""
    return min(len(a), len(b)) == 1 or a.lower() == b.lower() or a == b + 'i' or b == a + 'i'


def parse_help(name, text, timeline=False, commands=False):
    spec = FilterSpec(name, timeline, commands)
    mode, cur, raw = None, None, []
    cur_indent = 0
    spec.raw = text
    for ln in text.splitlines():
        ln = ln.rstrip()
        s = ln.strip()
        if not s:
            continue
        if not spec.desc and re.match(r'^ {1,3}\S', ln) and not ln.startswith('Filter ') and mode is None:
            spec.desc = s
            continue
        if s == 'Inputs:':
            mode = 'in'
            continue
        if s == 'Outputs:':
            mode = 'out'
            continue
        if s.endswith('AVOptions:'):
            mode = 'opt'
            cur = None
            continue
        if mode in ('in', 'out'):
            if 'dynamic' in s:
                spec.dynamic = True
            if re.match(r'#\d+:', s):
                if mode == 'in':
                    spec.n_in += 1
                else:
                    spec.n_out += 1
            continue
        if mode != 'opt':
            continue
        m = OPT_RE.match(ln)
        if m and (cur is None or len(m.group(1)) <= cur_indent):
            flags, rest = split_flags(m.group(4))
            default = None
            md = DEFAULT_RE.search(rest)
            if md:
                default = md.group(1).strip()
                if len(default) >= 2 and default[0] == '"' and default[-1] == '"':
                    default = default[1:-1]
                rest = rest[:md.start()].rstrip()
            o = Opt(m.group(2), m.group(3).strip(), flags, '')
            mf = FROM_RE.search(rest)
            if mf:
                o.lo, o.hi = parse_bound(mf.group(1)), parse_bound(mf.group(2))
                rest = (rest[:mf.start()] + rest[mf.end():]).strip()
            o.desc = rest.strip()
            o.default = default
            raw.append(o)
            cur, cur_indent = o, len(m.group(1))
            continue
        m = CONST_RE.match(ln)
        if m and cur is not None and len(m.group(1)) > cur_indent:
            val = m.group(3)
            _, rest = split_flags(m.group(4))
            if len(val) >= 6 and set(val) <= FLAGS_CH:      # «имя флаги описание», значения нет
                val, rest = '', (m.group(4)).strip()
            cur.consts.append((m.group(2), val, rest.strip()))
        else:
            cur = None      # строка другого формата (напр. секция SWResampler) — константы не наши
    # Псевдонимы (f = frequency, w = width ...) идут подряд и совпадают во всём.
    merged = []
    for o in raw:
        if merged and merged[-1].signature() == o.signature() and alias_like(merged[-1].name, o.name):
            merged[-1].names.append(o.name)
        else:
            merged.append(o)
    spec.shorthand = list(merged)
    spec.options = list(merged)
    if timeline:
        e = Opt('enable', 'string', '..F.A......', tr('parse_help.1'))
        spec.options.append(e)
    return spec


def run(args, timeout=30):
    try:
        p = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def list_audio_filters(ff):
    _, out = run([ff, '-hide_banner', '-filters'])
    res, seen = [], 0
    for ln in out.splitlines():
        m = FILTER_LINE.match(ln)
        if not m:
            continue
        seen += 1
        if m.group(3).replace(' ', '').upper() == 'A->A':
            fl = m.group(1)
            res.append((m.group(2), 'T' in fl, 'C' in fl, m.group(4).strip()))
    list_audio_filters.seen = seen         # для диагностики: сколько строк-фильтров распознано вообще
    list_audio_filters.raw = out
    return res


LADSPA_DEFAULT_DIRS = ('~/.ladspa/lib', '/usr/local/lib/ladspa', '/usr/lib/ladspa', '/usr/lib64/ladspa',
                       '/usr/lib/x86_64-linux-gnu/ladspa')
LADSPA_CLI = None          # значение ключа --ladspa (заполняется в main)


def _resolve_dirs(cfg, env_path, defaults):
    """(существующие папки, указанные-но-отсутствующие). cfg — явная настройка (ключ/константа), иначе env_path, иначе defaults."""
    explicit = bool((cfg or '').strip())
    raw = cfg if explicit else (env_path or '')
    items = [x for x in raw.split(':') if x.strip()] if raw.strip() else list(defaults)
    dirs, missing, seen = [], [], set()
    for d in items:
        p = os.path.abspath(os.path.expanduser(d.strip()))
        if p in seen:
            continue
        seen.add(p)
        if os.path.isdir(p):
            dirs.append(p)
        elif explicit:
            missing.append(d.strip())
    return dirs, missing


def ladspa_dirs(cli=None):
    """(существующие папки, указанные-но-отсутствующие) по приоритету настроек."""
    return _resolve_dirs(cli or os.environ.get('FFMPEG_LAB_LADSPA') or LADSPA_DIRS,
                         os.environ.get('LADSPA_PATH'), LADSPA_DEFAULT_DIRS)


_LADSPA_PLUGIN = re.compile(r'^(\d+):(\d+)\s+(\S+)\s+(.*)$')
_LADSPA_CTL = re.compile(r'^c(\d+): (.*) \[(toggled|<\w+>)(.*)\]\s*$')


def _ff_lines(text):
    for ln in text.splitlines():
        yield re.sub(r'^\[[^\]]*\]\s?', '', ln).rstrip()      # без префикса «[Parsed_ladspa_0 @ 0x..]»


def _ladspa_probe(ff, path, plugin=None):
    arg = 'ladspa=file=' + quote_value(path) + (':plugin=%s:controls=help' % quote_value(plugin) if plugin else '')
    _, out = run([ff, '-hide_banner', '-v', 'info', '-f', 'lavfi', '-i', 'anullsrc=d=0.1', '-af', arg,
                  '-t', '0.1', '-f', 'null', '-'])
    return out


def _num(txt):
    m = re.search(r'([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)', txt or '')
    return float(m.group(1)) if m else None


def scan_ladspa(ff, dirs):
    """Находит плагины LADSPA (1:1 и 2:2) в папках. Возвращает ({имя: FilterSpec}, статистика)."""
    libs = {}
    for d in dirs:
        for pth in sorted(glob.glob(os.path.join(d, '*.so'))):
            libs.setdefault(os.path.splitext(os.path.basename(pth))[0], pth)
    stats = {'libs': len(libs), 'plugins': 0, 'skipped': 0, 'failed': [], 'no_filter': False}

    def list_lib(item):
        base, pth = item
        out = _ladspa_probe(ff, pth)
        if 'No such filter' in out:
            return base, pth, None, True
        found = []
        for ln in _ff_lines(out):
            m = _LADSPA_PLUGIN.match(ln)
            if m:
                found.append((m.group(3), m.group(4).strip(), int(m.group(1)), int(m.group(2))))
        return base, pth, found, False

    with ThreadPoolExecutor(max_workers=8) as ex:
        listed = list(ex.map(list_lib, sorted(libs.items())))
    jobs = []
    for base, pth, found, nofilter in listed:
        if nofilter:
            stats['no_filter'] = True
            break
        if not found:
            stats['failed'].append(base)
            continue
        for label, desc, nin, nout in found:
            if nin == nout and nin in (1, 2):
                jobs.append((base, pth, label, desc, nin))
            else:
                stats['skipped'] += 1

    def controls_of(job):
        base, pth, label, desc, nin = job
        ctls = []
        for ln in _ff_lines(_ladspa_probe(ff, pth, label)):
            m = _LADSPA_CTL.match(ln)
            if not m:
                continue
            kind, tail = m.group(3), m.group(4)
            md, mi, ma = re.search(r'default\s+(\S+?)\)', tail), re.search(r'min:\s*(\S+?)[,\s)]', tail), re.search(r'max:\s*(\S+?)[,\s)]', tail)
            ctls.append((int(m.group(1)), m.group(2), kind, _num(mi.group(1)) if mi else None,
                         _num(ma.group(1)) if ma else None, md.group(1) if md else None))
        return job, ctls

    specs = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for (base, pth, label, desc, nin), ctls in ex.map(controls_of, jobs):
            sp = FilterSpec('ladspa:%s:%s' % (base, label))
            sp.ladspa = (pth, base, label)
            sp.n_in = sp.n_out = nin
            sp.desc = '%s [%s%s]' % (desc, base, tr('scan_ladspa.1') if nin == 2 else '')
            for idx, name, kind, lo, hi, dflt in ctls:
                o = Opt('c%d' % idx, 'double' if kind == '<float>' else 'int', '..F.A......', '')
                o.title = name
                if kind == 'toggled':
                    o.lo, o.hi, o.desc = 0.0, 1.0, tr('scan_ladspa.2')
                else:
                    o.lo, o.hi = lo, hi
                if dflt is not None:        # '1.000000' -> '1', '16' -> '16'
                    v = _num(dflt)
                    dflt = fmt_num(v, o.type == 'int') if v is not None else dflt
                else:
                    # ffmpeg: «Control cN must be set» — без значения по умолчанию его нужно указывать всегда
                    o.required = True
                    base_v = o.lo if o.lo is not None else 0.0
                    if o.hi is not None and base_v > o.hi:
                        base_v = o.hi
                    dflt = fmt_num(base_v, o.type == 'int')
                o.default = dflt
                sp.options.append(o)
            sp.shorthand = list(sp.options)
            specs[sp.name] = sp
    stats['plugins'] = len(specs)
    return specs, stats


# ----------------------------------------------------------------------------
#  LV2. Сам ffmpeg список плагинов LV2 не печатает, поэтому плагины ищутся по описаниям
#  (manifest.ttl и файлам rdfs:seeAlso) в пакетах ИМЯ.lv2; ffmpeg нужен для проверки и работы.
# ----------------------------------------------------------------------------
LV2_DEFAULT_DIRS = ('~/.lv2', '/usr/local/lib/lv2', '/usr/lib/lv2', '/usr/lib64/lv2', '/usr/lib/x86_64-linux-gnu/lv2')
LV2_CLI = None             # значение ключа --lv2 (заполняется в main)

NS_LV2 = 'http://lv2plug.in/ns/lv2core#'
NS_RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
NS_RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
NS_XSD = 'http://www.w3.org/2001/XMLSchema#'
NS_DOAP = 'http://usefulinc.com/ns/doap#'
NS_UNITS = 'http://lv2plug.in/ns/extensions/units#'
NS_PPROPS = 'http://lv2plug.in/ns/ext/port-props#'
# Возможности (features), которых у фильтра lv2 в ffmpeg нет: плагин, требующий их, не создаётся
# (ffmpeg: «Options feature missing, cannot continue!»). Dragonfly Reverb, например, требует options.
LV2_UNSUPPORTED = {'http://lv2plug.in/ns/ext/options#options': 'options'}
RDF_TYPE = NS_RDF + 'type'

# единицы измерения LV2 (имя в описании плагина -> ключ перевода)
LV2_UNITS = {k: 'unit.' + k.lower() for k in ('hz', 'khz', 'mhz', 'db', 'ms', 's', 'min', 'pc', 'cent', 'semitone12TET',
                                              'oct', 'bpm', 'midiNote', 'degree', 'frame', 'm', 'cm', 'mm', 'km')}


def lv2_dirs(cli=None):
    """(папки с пакетами *.lv2, указанные-но-отсутствующие). Если дан сам пакет — берётся его родительская папка."""
    dirs, missing = _resolve_dirs(cli or os.environ.get('FFMPEG_LAB_LV2') or LV2_DIRS,
                                  os.environ.get('LV2_PATH'), LV2_DEFAULT_DIRS)
    out = []
    for d in dirs:
        if os.path.isfile(os.path.join(d, 'manifest.ttl')):
            d = os.path.dirname(d)
        if d not in out:
            out.append(d)
    return out, missing


# ---- минимальный разбор Turtle ---------------------------------------------
_TTL_TOK = re.compile(r"""
  (?P<ws>\s+|\#[^\n]*)
 |(?P<kw>@prefix|@base)
 |(?P<lang>@[A-Za-z]+(?:-[A-Za-z0-9]+)*)
 |(?P<iri><[^<>\s]*>)
 |(?P<dt>\^\^)
 |(?P<num>[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?)(?![\w:])
 |(?P<bn>_:[A-Za-z0-9_][\w.\-]*)
 |(?P<pn>(?:[A-Za-z_][\w\-]*)?:[^\s;,\[\]()<>"'\#]*)
 |(?P<p>[;,.\[\]()])
 |(?P<word>[A-Za-z_][\w\-]*)
""", re.X)
_TTL_ESC = {'n': '\n', 't': '\t', 'r': '\r', 'b': '\b', 'f': '\f', '"': '"', "'": "'", '\\': '\\'}


def _ttl_unescape(s):
    if '\\' not in s:
        return s
    return re.sub(r'\\(u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)',
                  lambda m: chr(int(m.group(1)[1:], 16)) if len(m.group(1)) > 1 else _TTL_ESC.get(m.group(1), m.group(1)), s,
                  flags=re.S)


def _ttl_tokens(text):
    toks, pos, n = [], 0, len(text)
    while pos < n:
        c = text[pos]
        if c in '"\'':
            q3 = c * 3
            if text.startswith(q3, pos):                      # длинная строка """..."""
                i = pos + 3
                while True:
                    j = text.find(q3, i)
                    if j < 0:
                        raise ValueError('unterminated string')
                    k, bs = j - 1, 0
                    while k >= pos + 3 and text[k] == '\\':
                        bs += 1
                        k -= 1
                    if bs % 2 == 0:
                        break
                    i = j + 1
                toks.append(('str', _ttl_unescape(text[pos + 3:j])))
                pos = j + 3
                continue
            i = pos + 1
            while i < n and text[i] != c:
                if text[i] == '\n':
                    raise ValueError('newline in string')
                i += 2 if text[i] == '\\' else 1
            if i >= n:
                raise ValueError('unterminated string')
            toks.append(('str', _ttl_unescape(text[pos + 1:i])))
            pos = i + 1
            continue
        m = _TTL_TOK.match(text, pos)
        if not m:
            raise ValueError('bad character %r' % c)
        kind, val = m.lastgroup, m.group(m.lastgroup)
        pos = m.end()
        if kind == 'ws':
            continue
        if kind == 'pn' and val.endswith('.'):                # «lv2:Plugin.» — точка закрывает предложение
            stripped = val.rstrip('.')
            pos -= len(val) - len(stripped)
            val = stripped
        toks.append((kind, val))
    return toks


class Ttl:
    """Мини-граф Turtle: субъект -> [(предикат, объект)]. Термы: ('i', IRI), ('b', id), ('l', текст, тип, язык)."""

    def __init__(self):
        self.d = {}
        self.errors = 0
        self._bn = 0

    def add(self, s, p, o):
        self.d.setdefault(s, []).append((p, o))

    def _new(self):
        self._bn += 1
        return ('b', 'n%d' % self._bn)

    # -- публичный разбор одного файла (можно вызывать для нескольких файлов подряд)
    def parse(self, text, base=''):
        self.base, self.prefixes, self.labels = base, {}, {}
        try:
            self.t = _ttl_tokens(text)
        except ValueError:
            self.errors += 1
            return
        self.i = 0
        try:
            while self.i < len(self.t):
                self._statement()
        except (ValueError, IndexError):
            self.errors += 1

    def _peek(self):
        return self.t[self.i]

    def _expand(self, pn):
        pfx, _, local = pn.partition(':')
        if pfx in self.prefixes:
            return self.prefixes[pfx] + local.replace('\\', '')
        return pn

    def _resolve(self, iri):
        if re.match(r'^[A-Za-z][\w+.\-]*:', iri):
            return iri
        return urljoin(self.base, iri)

    def _iri(self, tok):
        k, v = tok
        if k == 'iri':
            return self._resolve(v[1:-1])
        if k == 'pn':
            return self._expand(v)
        raise ValueError('IRI expected')

    def _statement(self):
        k, v = self._peek()
        if k == 'kw' and v == '@prefix' or (k == 'word' and v.upper() == 'PREFIX'):
            self.i += 1
            pn = self._peek()[1]
            self.i += 1
            self.prefixes[pn.partition(':')[0]] = self._iri(self._peek())
            self.i += 1
        elif k == 'kw' and v == '@base' or (k == 'word' and v.upper() == 'BASE'):
            self.i += 1
            self.base = self._iri(self._peek())
            self.i += 1
        else:
            s = self._subject()
            self._pol(s)
            return self._dot()
        if k == 'kw':
            self._dot()

    def _dot(self):
        if self.i < len(self.t) and self.t[self.i] == ('p', '.'):
            self.i += 1

    def _subject(self):
        k, v = self._peek()
        if k in ('iri', 'pn'):
            self.i += 1
            return ('i', self._iri((k, v)))
        if k == 'bn':
            self.i += 1
            return self._label(v)
        return self._object()               # [ ... ] или ( ... ) в роли субъекта

    def _label(self, v):
        if v not in self.labels:
            self.labels[v] = self._new()
        return self.labels[v]

    def _verb(self):
        k, v = self._peek()
        self.i += 1
        if k == 'word' and v == 'a':
            return RDF_TYPE
        return self._iri((k, v))

    def _pol(self, s):
        while True:
            if self._peek() in (('p', '.'), ('p', ']')):
                return
            verb = self._verb()
            while True:
                self.add(s, verb, self._object())
                if self._peek() == ('p', ','):
                    self.i += 1
                    continue
                break
            if self._peek() == ('p', ';'):
                while self._peek() == ('p', ';'):
                    self.i += 1
                if self._peek() in (('p', '.'), ('p', ']')):
                    return
                continue
            return

    def _object(self):
        k, v = self._peek()
        self.i += 1
        if k in ('iri', 'pn'):
            return ('i', self._iri((k, v)))
        if k == 'bn':
            return self._label(v)
        if k == 'num':
            dt = NS_XSD + ('double' if re.search('[eE]', v) else 'decimal' if '.' in v else 'integer')
            return ('l', v, dt, None)
        if k == 'word' and v in ('true', 'false'):
            return ('l', v, NS_XSD + 'boolean', None)
        if k == 'str':
            lang = dt = None
            if self.i < len(self.t) and self.t[self.i][0] == 'lang':
                lang = self.t[self.i][1][1:]
                self.i += 1
            elif self.i < len(self.t) and self.t[self.i][0] == 'dt':
                self.i += 1
                dt = self._iri(self._peek())
                self.i += 1
            return ('l', v, dt, lang)
        if (k, v) == ('p', '['):
            b = self._new()
            if self._peek() == ('p', ']'):
                self.i += 1
                return b
            self._pol(b)
            if self._peek() != ('p', ']'):
                raise ValueError('] expected')
            self.i += 1
            return b
        if (k, v) == ('p', '('):
            items = []
            while self._peek() != ('p', ')'):
                items.append(self._object())
            self.i += 1
            head = ('i', NS_RDF + 'nil')
            for it in reversed(items):
                b = self._new()
                self.add(b, NS_RDF + 'first', it)
                self.add(b, NS_RDF + 'rest', head)
                head = b
            return head
        raise ValueError('unexpected token %r' % (v,))

    # -- запросы
    def objs(self, s, p):
        return [o for pp, o in self.d.get(s, ()) if pp == p]

    def one(self, s, p):
        r = self.objs(s, p)
        return r[0] if r else None

    def types(self, s):
        return {o[1] for o in self.objs(s, RDF_TYPE) if o[0] == 'i'}

    def text(self, objs):
        """Строка из списка литералов: без языка или английская, иначе первая."""
        if isinstance(objs, tuple):
            objs = [objs]
        lits = [o for o in objs if o and o[0] == 'l']
        for o in lits:
            if o[3] in (None, '', 'en') or o[3].startswith('en-'):
                return o[1]
        return lits[0][1] if lits else None

    def number(self, o):
        if o and o[0] == 'l':
            m = re.fullmatch(r'\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*', o[1])
            if m:
                return float(m.group(1))
        return None


def _file_uri(path):
    return 'file://' + quote(os.path.abspath(path))


def _uri_file(uri):
    return unquote(urlparse(uri).path)


def _read_text(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


def lv2_bundles(dirs):
    out, seen = [], set()
    for d in dirs:
        for b in sorted(glob.glob(os.path.join(d, '*.lv2'))):
            if os.path.isfile(os.path.join(b, 'manifest.ttl')) and os.path.realpath(b) not in seen:
                seen.add(os.path.realpath(b))
                out.append(b)
    return out


def lv2_read_bundle(bdir):
    """Граф пакета (manifest.ttl + файлы seeAlso) и список URI плагинов из манифеста."""
    g = Ttl()
    man = os.path.join(bdir, 'manifest.ttl')
    g.parse(_read_text(man), _file_uri(man))
    plugins = [s[1] for s in list(g.d) if s[0] == 'i' and NS_LV2 + 'Plugin' in g.types(s)]
    files = []
    for uri in plugins:
        for o in g.objs(('i', uri), NS_RDFS + 'seeAlso'):
            if o[0] == 'i' and o[1].startswith('file:'):
                f = _uri_file(o[1])
                if f not in files and os.path.isfile(f):
                    files.append(f)
    for f in files:
        try:
            g.parse(_read_text(f), _file_uri(f))
        except OSError:
            g.errors += 1
    return g, plugins


def _lv2_unit(g, pb):
    u = g.one(pb, NS_UNITS + 'unit')
    if not u:
        return None
    if u[0] == 'i':
        local = re.split(r'[#/]', u[1])[-1]
        key = LV2_UNITS.get(local) or LV2_UNITS.get(local.lower())
        return tr(key) if key else local
    return g.text(g.objs(u, NS_UNITS + 'symbol')) or g.text(g.objs(u, NS_RDFS + 'label'))


def lv2_describe(g, uri):
    """Описание плагина из графа: имя, классы, порты (в порядке индексов)."""
    s = ('i', uri)
    name = g.text(g.objs(s, NS_DOAP + 'name')) or re.split(r'[#/:]', uri.rstrip('/#'))[-1]
    classes = sorted(re.sub(r'Plugin$', '', re.split(r'[#/]', t)[-1]) for t in g.types(s) if t != NS_LV2 + 'Plugin')
    ports = []
    for pb in g.objs(s, NS_LV2 + 'port'):
        t = g.types(pb)
        idx = g.number(g.one(pb, NS_LV2 + 'index'))
        sym = g.text(g.objs(pb, NS_LV2 + 'symbol'))
        if idx is None or not sym:
            continue
        scale = []
        for sp in g.objs(pb, NS_LV2 + 'scalePoint'):
            val = g.number(g.one(sp, NS_RDF + 'value'))
            lab = g.text(g.objs(sp, NS_RDFS + 'label'))
            if val is not None and lab:
                scale.append((val, lab))
        ports.append({
            'index': int(idx), 'symbol': sym, 'name': g.text(g.objs(pb, NS_LV2 + 'name')) or sym,
            'in': NS_LV2 + 'InputPort' in t, 'out': NS_LV2 + 'OutputPort' in t,
            'audio': NS_LV2 + 'AudioPort' in t, 'control': NS_LV2 + 'ControlPort' in t,
            'default': g.number(g.one(pb, NS_LV2 + 'default')), 'min': g.number(g.one(pb, NS_LV2 + 'minimum')),
            'max': g.number(g.one(pb, NS_LV2 + 'maximum')),
            'props': {o[1] for o in g.objs(pb, NS_LV2 + 'portProperty') if o[0] == 'i'},
            'unit': _lv2_unit(g, pb), 'scale': sorted(scale)})
    ports.sort(key=lambda p: p['index'])
    return {'uri': uri, 'name': name, 'classes': classes, 'ports': ports,
            'required': sorted(o[1] for o in g.objs(s, NS_LV2 + 'requiredFeature') if o[0] == 'i'),
            'n_in': sum(1 for p in ports if p['audio'] and p['in']),
            'n_out': sum(1 for p in ports if p['audio'] and p['out'])}


def lv2_make_spec(info, bundle, bdir):
    short = re.split(r'[#/:]', info['uri'].rstrip('/#'))[-1] or info['name']
    sp = FilterSpec('lv2:%s:%s' % (bundle, short))
    sp.lv2 = (info['uri'], bundle, bdir)
    sp.unsupported = [LV2_UNSUPPORTED[f] for f in info['required'] if f in LV2_UNSUPPORTED]
    sp.n_in = sp.n_out = info['n_in']
    sp.desc = '%s [%s%s]' % (info['name'], bundle, ', ' + ', '.join(info['classes']) if info['classes'] else '')
    for p in info['ports']:
        if not (p['control'] and p['in']):
            continue
        props = {re.split(r'[#/]', x)[-1] for x in p['props']}
        toggled = 'toggled' in props
        integer = toggled or bool(props & {'integer', 'enumeration'})
        o = Opt(p['symbol'], 'int' if integer else 'double', '..F.A......', '')
        o.title = p['name']
        lo, hi, df = p['min'], p['max'], p['default']
        if toggled:
            lo, hi = 0.0, 1.0
        o.lo, o.hi = lo, hi
        if df is None:
            df = lo if lo is not None else 0.0
        if lo is not None and df < lo:
            df = lo
        if hi is not None and df > hi:
            df = hi
        o.default = fmt_num(df, integer)
        o.log = 'logarithmic' in props
        notes = []
        if toggled:
            notes.append(tr('scan_ladspa.2'))
        if p['unit']:
            notes.append(p['unit'])
        if p['scale']:
            notes.append(tr('lv2_make_spec.1') + ', '.join('%s = %s' % (fmt_num(v, integer), lab) for v, lab in p['scale'][:16]))
        if 'sampleRate' in props:
            notes.append(tr('lv2_make_spec.2'))
        o.desc = '; '.join(notes)
        sp.options.append(o)
    sp.shorthand = list(sp.options)
    return sp


def _lv2_probe(ff, uri):
    """Пробный запуск плагина с настройками по умолчанию. -> (ok, последняя строка ошибки)."""
    rc, out = run([ff, '-hide_banner', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=d=0.1', '-af',
                   'lv2=plugin=' + quote_value(uri), '-t', '0.1', '-f', 'null', '-'], timeout=60)
    lines = [ln for ln in _ff_lines(out) if ln.strip()]
    return rc == 0, (lines[-1] if lines else '')


def lv2_find(specs, query):
    """Плагины, в имени/URI/описании которых есть подстрока query (без учёта регистра)."""
    q = query.lower()
    return [sp for n, sp in sorted(specs.items()) if q in n.lower() or q in sp.lv2[0].lower() or q in sp.desc.lower()]


def lv2_test(ff, sp, infile=None, say=print):
    """Подробная проверка одного плагина: запуск в ffmpeg с настройками по умолчанию и с явными, уровни до/после."""
    src = ['-i', infile] if infile else ['-f', 'lavfi', '-i', 'sine=frequency=440:duration=2']
    if sp.unsupported:
        say(tr('lv2_test.1')
            % ', '.join(sp.unsupported))
    say(tr('lv2_test.2') % (sp.name, sp.lv2[0], sp.lv2[2], sp.n_in, sp.n_out))
    for o in sp.options:
        say(tr('lv2_test.3') % (o.name, o.title, o.type, o.lo, o.hi, o.default,
                                                         ('  ' + o.desc) if o.desc else ''))

    def level(chain):
        rc, out = run([ff, '-hide_banner', '-v', 'info'] + src + ['-vn', '-af', (chain + ',' if chain else '') +
                       'astats=metadata=1:reset=0,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-',
                       '-t', '3', '-f', 'null', '-'], timeout=120)
        vals = re.findall(r'RMS_level=(\S+)', out)
        return rc, (vals[-1] if vals else None), out

    inst = Inst(sp)
    cases = [(tr('lv2_test.4'), ''), (tr('lv2_test.5'), fmt_filter(inst)), (tr('lv2_test.6'), fmt_filter(inst, True))]
    base = None
    for title, chain in cases:
        rc, rms, out = level(chain)
        say(tr('lv2_test.7') % (title, chain or tr('lv2_test.8'), rc, rms))
        if not chain:
            base = rms
            continue
        try:
            if rms is not None and base is not None:
                d = float(rms) - float(base)
                say(tr('lv2_test.9') % (d, tr('lv2_test.10') if float(rms) < -90 else ''))
        except ValueError:
            say(tr('lv2_test.11') % rms)
        bad = [ln for ln in _ff_lines(out) if not ln.startswith(('video:', 'size=')) and re.search(r'lv2|plugin|error|fail|unknown|invalid|cannot|unable|not found|warn', ln, re.I)]
        say(tr('lv2_test.12') + ('\n    ' + '\n    '.join(bad[:15]) if bad else tr('lv2_test.13')))
        if rc != 0 and not bad:
            say(tr('lv2_test.14') + '\n    '.join(out.strip().splitlines()[-8:]))


def scan_lv2(ff, dirs, check=False, keep_unsupported=False):
    """Находит плагины LV2 (1:1 и 2:2) в папках. check=True — каждый плагин пробно запускается в ffmpeg.
    Возвращает ({имя: FilterSpec}, статистика)."""
    bundles = lv2_bundles(dirs)
    if dirs:
        os.environ['LV2_PATH'] = ':'.join(dirs)             # чтобы ffmpeg (проверка) и ffplay видели те же пакеты
    stats = {'bundles': len(bundles), 'plugins': 0, 'skipped': 0, 'failed': [], 'parse_errors': 0, 'unreadable': [],
             'no_filter': False, 'unsupported': []}
    if ff:
        _, out = run([ff, '-hide_banner', '-h', 'filter=lv2'])
        stats['no_filter'] = 'Unknown filter' in out or 'lv2 AVOptions' not in out
    specs, seen_uri = {}, set()
    for bdir in bundles:
        bundle = os.path.splitext(os.path.basename(bdir.rstrip('/')))[0]
        try:
            g, uris = lv2_read_bundle(bdir)
        except OSError:
            stats['unreadable'].append(bundle)
            continue
        stats['parse_errors'] += g.errors
        for uri in uris:
            if uri in seen_uri:             # один и тот же плагин в двух папках: lilv берёт первый
                continue
            seen_uri.add(uri)
            info = lv2_describe(g, uri)
            if info['n_in'] == info['n_out'] and info['n_in'] in (1, 2):
                sp = lv2_make_spec(info, bundle, bdir)
                if sp.unsupported and not keep_unsupported:
                    stats['unsupported'].append(tr('scan_lv2.1') % (sp.name, ', '.join(sp.unsupported)))
                    continue
                base, k = sp.name, 2
                while sp.name in specs:
                    sp.name = '%s~%d' % (base, k)
                    k += 1
                specs[sp.name] = sp
            else:
                stats['skipped'] += 1
    if check and ff and not stats['no_filter']:
        def chk(item):
            return item[0], _lv2_probe(ff, item[1].lv2[0])
        with ThreadPoolExecutor(max_workers=4) as ex:
            for name, (ok, why) in list(ex.map(chk, list(specs.items()))):
                if not ok:
                    stats['failed'].append('%s (%s)' % (name, why[:80]))
                    del specs[name]
    stats['plugins'] = len(specs)
    return specs, stats


def load_specs(ff):
    items = list_audio_filters(ff)

    def one(it):
        name, tl, cmd, desc = it
        try:
            _, out = run([ff, '-hide_banner', '-h', 'filter=' + name])
            sp = parse_help(name, out, tl, cmd)
            sp.desc = desc or sp.desc
            # Число входов/выходов и «динамичность» берём из списка -filters (A->A: один вход, один выход):
            # это надёжнее, чем разбирать блоки Inputs/Outputs, формат которых меняется между версиями ffmpeg.
            sp.n_in = sp.n_out = 1
            sp.dynamic = False
            return sp
        except Exception as e:      # noqa: BLE001 — один плохой фильтр не должен ронять весь список
            load_specs.failed.append((name, '%s: %s' % (type(e).__name__, e)))
            return None

    load_specs.failed = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        specs = [x for x in ex.map(one, items) if x is not None]
    load_specs.listed = len(items)
    return {s.name: s for s in specs}


# ----------------------------------------------------------------------------
#  Цепочка: экземпляры фильтров, сборка и разбор строки -af
# ----------------------------------------------------------------------------
class Inst:
    def __init__(self, spec):
        self.spec = spec
        self.enabled = True
        self.values = {o.name: (o.default if o.default is not None else '') for o in spec.options}


def same_value(a, b):
    a, b = a.strip(), b.strip()
    if a == b:
        return True
    fa, fb = to_number(a), to_number(b)
    return fa is not None and fb is not None and math.isclose(fa, fb, rel_tol=1e-9, abs_tol=1e-12)


def quote_value(v, wrap_eq=True):
    """Значение параметра -> текст для строки фильтров. В ffmpeg два прохода разбора:
    1) граф (делит по , ; [ ] и снимает кавычки), 2) параметры (делит по : и снова снимает кавычки).
    Поэтому ':' и '\\' экранируются для 2-го прохода, а затем всё берётся в кавычки для 1-го."""
    x = v.replace('\\', '\\\\').replace("'", "\\'").replace(':', '\\:')
    if re.search(r"[,;\[\]\s'\\" + ("=" if wrap_eq else "") + "]", x):
        x = "'" + x.replace("\\'", "'\\\\\\''") + "'"
    return x


# Значения по умолчанию вида INT64_MAX / I64_MIN — это «параметр не задан». Записанные явно,
# они означают другое, поэтому в полном режиме такие параметры пропускаются.
SENTINEL_RE = re.compile(r'^[-+]?(?:U?INT64|I64|UINT64|U?INT|FLT|DBL)_(?:MAX|MIN)$|^[-+]?inf$', re.I)


def fmt_ladspa(inst, full=False):
    """ladspa=file=ПУТЬ.so:plugin=МЕТКА:controls=c0=..|c1=..  (путь полный — строка работает и вне скрипта)."""
    path, _base, label = inst.spec.ladspa
    ctl = []
    for o in inst.spec.options:
        v = str(inst.values.get(o.name, '')).strip()
        if not v and o.required:
            v = str(o.default)
        if not v:
            continue
        if not full and not o.required and o.default is not None and same_value(v, o.default):
            continue
        ctl.append('%s=%s' % (o.name, v))
    out = 'ladspa=file=%s:plugin=%s' % (quote_value(path), quote_value(label))
    if ctl:
        out += ':controls=' + quote_value('|'.join(ctl), wrap_eq=False)
    return out


def fmt_lv2(inst, full=False):
    """lv2=plugin=URI:controls=символ=значение|символ=значение  (имена контролов — символы портов)."""
    uri = inst.spec.lv2[0]
    ctl = []
    for o in inst.spec.options:
        v = str(inst.values.get(o.name, '')).strip()
        if not v:
            continue
        if not full and o.default is not None and same_value(v, o.default):
            continue
        ctl.append('%s=%s' % (o.name, v))
    out = 'lv2=plugin=%s' % quote_value(uri)
    if ctl:
        out += ':controls=' + quote_value('|'.join(ctl), wrap_eq=False)
    return out


def fmt_filter(inst, full=False):
    """full=True — писать ВСЕ параметры явно, в том числе равные значению по умолчанию."""
    if inst.spec.ladspa:
        return fmt_ladspa(inst, full)
    if inst.spec.lv2:
        return fmt_lv2(inst, full)
    parts = []
    for o in inst.spec.options:
        if o.hidden:
            continue
        v = str(inst.values.get(o.name, '')).strip()
        if not v:
            continue
        if not full and o.default is not None and same_value(v, o.default):
            continue
        if full and SENTINEL_RE.match(v):
            continue
        parts.append('%s=%s' % (o.name, quote_value(v)))
    return inst.spec.name + ('=' + ':'.join(parts) if parts else '')


def chain_string(insts, full=False, sep=','):
    return sep.join(fmt_filter(i, full) for i in insts if i.enabled)


def split_top(s, seps):
    """Делит строку по символам seps вне одинарных кавычек и после обратного слеша."""
    out, buf, q, i = [], [], False, 0
    while i < len(s):
        c = s[i]
        if q:
            buf.append(c)
            if c == "'":
                q = False
        elif c == '\\' and i + 1 < len(s):
            buf.append(c)
            buf.append(s[i + 1])
            i += 1
        elif c == "'":
            q = True
            buf.append(c)
        elif c in seps:
            out.append(''.join(buf))
            buf = []
        else:
            buf.append(c)
        i += 1
    out.append(''.join(buf))
    return out


def unquote(s):
    out, q, i = [], False, 0
    while i < len(s):
        c = s[i]
        if q:
            if c == "'":
                q = False
            else:
                out.append(c)
        elif c == "'":
            q = True
        elif c == '\\' and i + 1 < len(s):
            out.append(s[i + 1])
            i += 1
        else:
            out.append(c)
        i += 1
    return ''.join(out)


def split_kv(tok):
    q = False
    for i, c in enumerate(tok):
        if c == "'":
            q = not q
        elif c == '=' and not q:
            return tok[:i], tok[i + 1:]
    return None, tok


LADSPA_KEYS = {'f': 'file', 'file': 'file', 'p': 'plugin', 'plugin': 'plugin', 'c': 'controls', 'controls': 'controls'}


def parse_ladspa(args, specs, warns):
    """Аргументы фильтра ladspa (file/plugin/controls, в т.ч. позиционные) -> Inst или None."""
    got, pos = {}, 0
    order = ('file', 'plugin', 'controls')
    for el in split_top(unquote(args), ':') if args else []:
        if not el.strip():
            continue
        k, v = split_kv(el)
        if k is None:
            key = order[pos] if pos < len(order) else None
            pos += 1
        else:
            key = LADSPA_KEYS.get(unquote(k).strip())
        if key:
            got[key] = unquote(v)
    lib, label = got.get('file', ''), got.get('plugin', '')
    base = os.path.splitext(os.path.basename(lib))[0]
    spec = specs.get('ladspa:%s:%s' % (base, label))
    if spec is None:
        warns.append(tr('parse_ladspa.1')
                     % (base or '?', label or '?'))
        return None
    inst = Inst(spec)
    ctl = got.get('controls', '')
    pos = 0
    for part in ctl.split('|') if ctl and ctl.strip() != 'help' else []:
        part = part.strip()
        if not part:
            continue
        m = re.match(r'^c(\d+)\s*=\s*(.*)$', part)
        key = 'c' + m.group(1) if m else 'c%d' % pos
        pos += 1
        if spec.find(key) is None:
            warns.append(tr('parse_ladspa.2') % (spec.name, key))
            continue
        inst.values[key] = (m.group(2) if m else part).strip()
    return inst


LV2_KEYS = {'p': 'plugin', 'plugin': 'plugin', 'c': 'controls', 'controls': 'controls'}


def parse_lv2(args, specs, warns):
    """Аргументы фильтра lv2 (plugin/controls, в т.ч. позиционные) -> Inst или None."""
    got, pos = {}, 0
    order = ('plugin', 'controls', 'sample_rate', 'nb_samples', 'duration')
    for el in split_top(unquote(args), ':') if args else []:
        if not el.strip():
            continue
        k, v = split_kv(el)
        if k is None:
            key = order[pos] if pos < len(order) else None
            pos += 1
        else:
            key = LV2_KEYS.get(unquote(k).strip())
        if key:
            got[key] = unquote(v)
    uri = got.get('plugin', '').strip()
    spec = next((sp for sp in specs.values() if sp.lv2 and sp.lv2[0] == uri), None)
    if spec is None:
        warns.append(tr('parse_lv2.1') % (uri or '?'))
        return None
    inst = Inst(spec)
    ctl = got.get('controls', '')
    for part in ctl.split('|') if ctl and ctl.strip() != 'help' else []:
        part = part.strip()
        if not part:
            continue
        k, _, val = part.partition('=')
        k = k.strip()
        if not _ or spec.find(k) is None:
            warns.append(tr('parse_ladspa.2') % (spec.name, k))
            continue
        inst.values[k] = val.strip()
    return inst


def parse_chain(text, specs):
    """Строка -af -> (список Inst, список предупреждений)."""
    warns, insts = [], []
    text = re.sub(r'[\r\n]+', '', text).strip()        # переносы из вставки в чате
    text = re.sub(r'^-(?:af|filter:a)\s+', '', text)
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    if ';' in text and len(split_top(text, ';')) > 1:
        warns.append(tr('parse_chain.1'))
        text = split_top(text, ';')[0]
    for tok in split_top(text, ','):
        tok = tok.strip()
        if not tok:
            continue
        name, _, args = tok.partition('=')
        name = name.split('@')[0].strip()
        if name in ('ladspa', 'lv2'):
            inst = (parse_ladspa if name == 'ladspa' else parse_lv2)(args, specs, warns)
            if inst:
                insts.append(inst)
            continue
        spec = specs.get(name)
        if spec is None:
            warns.append(tr('parse_chain.2') % name)
            continue
        inst = Inst(spec)
        pos = 0
        args = unquote(args)                      # 1-й проход ffmpeg: кавычки графа
        for el in (split_top(args, ':') if args else []):
            if not el.strip():
                continue
            k, v = split_kv(el)
            if k is None:
                if pos >= len(spec.shorthand):
                    warns.append(tr('parse_chain.3') % (name, el))
                    continue
                opt = spec.shorthand[pos]
                pos += 1
            else:
                key = unquote(k).strip()
                opt = spec.find(key)
                if opt is None:
                    warns.append(tr('parse_chain.4') % (name, key))
                    continue
            inst.values[opt.name] = unquote(v)
        insts.append(inst)
    return insts, warns


# ----------------------------------------------------------------------------
#  Выбор виджета под параметр
# ----------------------------------------------------------------------------
def option_kind(o):
    if o.type == 'boolean':
        return 'bool'
    if o.consts and o.type != 'flags':
        return 'enum'
    if o.type in NUMERIC:
        return 'num'
    return 'text'


def slider_spec(o):
    """('lin'|'log', lo, hi) или None, если у параметра нет разумного диапазона."""
    if o.type not in NUMERIC or o.type == 'duration':
        return None
    lo, hi = o.lo, o.hi
    if lo is None or hi is None or abs(lo) >= 1e9 or abs(hi) >= 1e9 or hi <= lo:
        return None
    if o.log and lo > 0:
        return ('log', lo, hi)
    if lo > 0 and hi / lo >= 1000:
        return ('log', lo, hi)
    if lo == 0 and hi >= (1e4 if o.type in INTLIKE else 1e3):
        return ('log', 1.0, hi)
    return ('lin', lo, hi)


def nudge_text(text, direction, big, is_int, lo, hi):
    """Новое значение для клавиш ↑/↓ или None. Значения вида «-32dB» двигаются в дБ."""
    m = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*dB\s*', text, re.I)
    if m:
        return '%gdB' % (float(m.group(1)) + direction * (6 if big else 1))
    v = to_number(text)
    if v is None:
        return None
    step = 10 ** (math.floor(math.log10(abs(v))) - 1) if v else 0.1
    step *= 10 if big else 1
    if is_int:
        step = max(1, round(step))
    nv = v + direction * step
    if lo is not None and abs(lo) < 1e9:
        nv = max(nv, lo)
    if hi is not None and abs(hi) < 1e9:
        nv = min(nv, hi)
    return fmt_num(nv, is_int)


# ----------------------------------------------------------------------------
#  Воспроизведение (ffplay в цикле)
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
#  Запись с микрофона: короткий фрагмент во временный WAV, который дальше работает как обычный входной файл
# ----------------------------------------------------------------------------
def mic_sources():
    """[(код, подпись)]: ('', «по умолчанию») и входы PulseAudio/PipeWire (pactl), без «monitor»-источников (это выходы)."""
    out = [('', tr('mic.default'))]
    env = dict(os.environ, LC_ALL='C', LANG='C', LANGUAGE='C')      # вывод pactl переводится («Имя:», «Описание:») — просим английский

    def pactl(*args):
        try:
            p = subprocess.run(['pactl'] + list(args), capture_output=True, text=True, errors='replace', timeout=5, env=env)
        except (OSError, subprocess.SubprocessError):
            return ''
        return p.stdout if p.returncode == 0 else ''
    name, seen, mons = None, set(), []
    for ln in pactl('list', 'sources').splitlines():
        s = ln.strip()
        if s.startswith('Name:'):
            name = s[5:].strip()
        elif s.startswith('Description:') and name:
            if name not in seen:
                seen.add(name)
                desc = s[12:].strip() or name
                if name.endswith('.monitor'):          # «монитор» выхода: можно записать то, что играет на колонках
                    mons.append((name, tr('mic.monitor') % (desc[11:] if desc.startswith('Monitor of ') else desc)))
                else:
                    out.append((name, desc))
            name = None
    if len(out) == 1 and not mons:       # запасной разбор: короткий список «номер  имя  драйвер …» (не переводится)
        for ln in pactl('list', 'short', 'sources').splitlines():
            parts = ln.split('\t')
            if len(parts) >= 2 and parts[1] not in seen:
                seen.add(parts[1])
                (mons if parts[1].endswith('.monitor') else out).append(
                    (parts[1], tr('mic.monitor') % parts[1][:-8] if parts[1].endswith('.monitor') else parts[1]))
    return out + mons


class MicRecorder:
    """Запись микрофона через ffmpeg в WAV (16 бит, моно/как у источника). Без Tk: по окончании кладёт в очередь
    ('mic', (успех, сообщение, путь)). stop() завершает запись раньше срока — файл при этом дописывается корректно."""

    def __init__(self, ff, q):
        self.ff, self.q = ff, q
        self.proc = None
        self.stopping = False

    def running(self):
        return self.proc is not None

    def start(self, source, seconds, out):
        self.stopping = False
        self.proc = 'starting'
        threading.Thread(target=self._work, args=(source, seconds, out), daemon=True).start()

    def stop(self):
        self.stopping = True
        p = self.proc
        if p not in (None, 'starting'):
            try:
                p.stdin.write(b'q\n')                  # команда «q» — ffmpeg корректно закрывает файл и выходит
                p.stdin.flush()
            except (OSError, ValueError):
                pass
            threading.Timer(2.0, self._force, args=(p,)).start()      # не вышел за 2 с — прерываем сигналом

    @staticmethod
    def _force(p):
        if p.poll() is None:
            try:
                p.send_signal(signal.SIGINT if os.name != 'nt' else signal.CTRL_BREAK_EVENT)
            except (OSError, ValueError):
                p.terminate()

    def _work(self, source, seconds, out):
        ok, msg = False, ''
        try:
            for fmt, src in (('pulse', source or 'default'), ('alsa', source or 'default')):
                cmd = [self.ff, '-y', '-hide_banner', '-loglevel', 'error', '-f', fmt, '-i', src,
                       '-t', str(seconds), '-vn', '-c:a', 'pcm_s16le', out]
                try:
                    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                except OSError as e:
                    msg = str(e)
                    break
                self.proc = p
                if self.stopping:
                    self.stop()
                err = p.stderr.read().decode('utf-8', 'replace').strip()       # stdin остаётся открытым: по нему приходит «q»
                p.wait()
                done = os.path.isfile(out) and os.path.getsize(out) > 44
                if done and (p.returncode == 0 or self.stopping):
                    ok = True
                    break
                msg = '\n'.join(err.splitlines()[-4:]) or tr('mic.fail_rc') % p.returncode
                if self.stopping:
                    break
        finally:
            self.proc = None
            self.q.put(('mic', (ok, msg, out)))


class Player:
    def __init__(self, q):
        self.q = q
        self.proc = None
        self.gen = 0

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        self.gen += 1
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                p.kill()

    def start(self, args, followup=None):
        """Запускает args. Если задан followup — по естественному окончанию (без ошибок)
        сразу запускается он (так «доигрывается» хвост после перезапуска с середины)."""
        self.stop()
        self._spawn(args, followup)

    def _spawn(self, args, followup):
        try:
            p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, text=True, errors='replace')
        except OSError as e:
            self.q.put(('log', tr('spawn.1') % e))
            return
        self.proc = p
        gen = self.gen
        threading.Thread(target=self._watch, args=(p, gen, followup), daemon=True).start()

    def _watch(self, p, gen, followup):
        err = p.stderr.read()
        rc = p.wait()
        if gen != self.gen:
            return          # остановили мы сами (Стоп / перезапуск)
        if followup and rc == 0 and not err.strip():
            self._spawn(followup, None)     # хвост доигран — дальше обычный бесконечный цикл
            return
        # С -loop 0 ffplay сам не завершается. А при ошибке (плохая цепочка, нет звуковой
        # карты) он печатает причину и выходит с кодом 0 — поэтому код выхода не проверяем.
        lines = [l for l in err.strip().splitlines() if l.strip()]
        msg = '\n'.join(lines[-6:]) or tr('watch.1') % rc
        if 'audio open failed' in err:
            msg += tr('watch.2')
        self.q.put(('log', tr('watch.3') + msg))
        self.q.put(('status', tr('watch.4')))


# ----------------------------------------------------------------------------
#  Выравнивание громкости для сравнения «было / стало»
#  Обработанный звук почти всегда кажется «лучше», если он хоть чуть громче; поэтому перед прослушиванием
#  громкость оригинала и результата цепочки измеряется (EBU R128, LUFS) и более громкий вариант ослабляется.
#  Усиление не применяется — клиппинга нет. Поправка действует только на прослушивание (в -af и в файл не попадает).
# ----------------------------------------------------------------------------
LEVEL_SEC = 30.0            # измеряем не больше первых секунд файла (для длинных файлов — только начало; так правка не ждёт долго)
LEVEL_MIN_DIFF = 0.05       # разница меньше этого (дБ) — поправка не нужна
_LUFS_RE = re.compile(r'Integrated loudness:\s*\n\s*I:\s*(-?\d+(?:\.\d+)?|-inf)\s*LUFS')


def parse_lufs(text):
    """Интегральная громкость из итога фильтра ebur128 (последний из найденных итогов); None — не найдена или «-inf»."""
    found = _LUFS_RE.findall(text or '')
    if not found or found[-1] == '-inf':
        return None
    v = float(found[-1])
    return None if v <= -69.9 else v         # -70 — это абсолютный порог R128: ниже него звука для измерения нет


def measure_lufs(ff, src, chain='', tmpdir=None, seconds=LEVEL_SEC):
    """Интегральная громкость (LUFS) первых seconds секунд src после chain (пусто — сам src).
    Цепочку сначала прогоняем в 32-битный float WAV (так подойдёт любая строка -af, в том числе граф шаблона с метками,
    и ничего не обрезается), затем меряем результат. None — измерить не удалось (ошибка цепочки, тишина)."""
    import tempfile
    tmp = None
    target = src
    try:
        if chain:
            fd, tmp = tempfile.mkstemp(prefix='lvl_', suffix='.wav', dir=tmpdir)
            os.close(fd)
            rc, _msg = run([ff, '-y', '-hide_banner', '-loglevel', 'error', '-t', '%g' % seconds, '-i', src, '-vn',
                            '-af', chain, '-c:a', 'pcm_f32le', tmp], timeout=300)
            if rc != 0:
                return None
            target = tmp
        rc, out = run([ff, '-hide_banner', '-nostats', '-t', '%g' % seconds, '-i', target, '-vn',
                       '-af', 'ebur128=framelog=quiet', '-f', 'null', '-'], timeout=300)
        return parse_lufs(out) if rc == 0 else None
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass


def level_gain(lufs_orig, lufs_proc):
    """Поправки (дБ) для оригинала и обработанного звука: (для_оригинала, для_обработанного), обе ≤ 0.
    Ослабляется более громкий вариант. Если что-то не измерено (None) — поправок нет."""
    if lufs_orig is None or lufs_proc is None:
        return 0.0, 0.0
    d = lufs_proc - lufs_orig
    if abs(d) < LEVEL_MIN_DIFF:
        return 0.0, 0.0
    return (0.0, -d) if d > 0 else (d, 0.0)


def apply_gain(af, gain_db):
    """Поправка к громкости для ffplay: (строка -af, дополнительные аргументы).
    Обычная цепочка — точный фильтр volume в конец; граф с метками (режим «Шаблон») дописать нельзя, поэтому там ffplay -volume
    (целые проценты, только ослабление — как раз наш случай; точность хуже, около 0,1 дБ)."""
    if not gain_db or gain_db >= 0:
        return af, []
    if ';' not in af and '[' not in af:
        vol = 'volume=%.3fdB' % gain_db
        return (af + ',' + vol if af else vol), []
    pct = max(0, min(100, int(round(100.0 * 10.0 ** (gain_db / 20.0)))))
    return af, ['-volume', str(pct)]


# ----------------------------------------------------------------------------
#  ABX-тест: «слепое» сравнение оригинала (A) и обработанного (B)
#  Слушатель знает, что такое A и B, а X — один из них, выбранный случайно (системный генератор). Задача — сказать, чем был X.
#  По итогам серии считается вероятность набрать столько же верных ответов или больше простым угадыванием (p = 0,5 на пробу).
# ----------------------------------------------------------------------------
ABX_TRIALS = (8, 10, 12, 16, 20, 30)
ABX_DEFAULT = 12


def abx_pvalue(correct, n):
    """Вероятность угадать не меньше correct из n проб, если на каждой пробе шанс 50 % (односторонний биномиальный критерий)."""
    if n <= 0 or correct <= 0:
        return 1.0
    correct = min(correct, n)
    return sum(math.comb(n, k) for k in range(correct, n + 1)) / float(2 ** n)


def abx_verdict_key(p):
    """Ключ перевода с выводом по вероятности случайного угадывания."""
    return 'abx.v3' if p < 0.01 else 'abx.v2' if p < 0.05 else 'abx.v1' if p < 0.10 else 'abx.v0'


class AbxSession:
    """Серия из n проб. На каждой пробе X — случайно A или B (независимо). Ответ запоминается; итог известен после n ответов."""

    def __init__(self, n, rng=None):
        import random
        self.n = max(1, int(n))
        self.rng = rng or random.SystemRandom()
        self.xs = [self.rng.choice('AB') for _ in range(self.n)]
        self.answers = []

    @property
    def index(self):
        return len(self.answers)

    @property
    def done(self):
        return len(self.answers) >= self.n

    def x(self):
        """Чем является X на текущей пробе ('A' или 'B'); после конца серии — None."""
        return None if self.done else self.xs[self.index]

    def answer(self, choice):
        if self.done or choice not in ('A', 'B'):
            return False
        self.answers.append(choice)
        return True

    def correct(self):
        return sum(1 for a, x in zip(self.answers, self.xs) if a == x)

    def pvalue(self):
        return abx_pvalue(self.correct(), len(self.answers))


def abx_play_args(fp, src, full, which, gains):
    """Аргументы ffplay для варианта which ('A' — оригинал, 'B' — обработанное, с цикличным повтором с начала).
    gains = (поправка оригинала, поправка обработанного) в дБ — выравнивание громкости, как в основном окне."""
    go, gp = gains or (0.0, 0.0)
    af, extra = apply_gain(full if which == 'B' else '', gp if which == 'B' else go)
    return [fp, '-hide_banner', '-loglevel', 'error', '-nodisp'] + extra + ['-loop', '0'] + (['-af', af] if af else []) + ['-i', src]


# ----------------------------------------------------------------------------
#  GUI
# ----------------------------------------------------------------------------
class ScrollFrame:
    """Прокручиваемая область. Помещать в контейнер нужно self.outer, наполнять self.inner."""

    def __init__(self, parent):
        self.outer = ttk.Frame(parent)
        self.canvas = tk.Canvas(self.outer, height=40, highlightthickness=0, borderwidth=0)
        self.vsb = ttk.Scrollbar(self.outer, orient='vertical', command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', lambda e: self._fit_region())
        self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.vsb.pack(side='right', fill='y')
        self.outer.bind('<Enter>', self._bind_wheel)
        self.outer.bind('<Leave>', self._unbind_wheel)

    def _fit_region(self):
        """Прокрутка ограничена значимым содержимым: нижний край — низ самого нижнего виджета (а не размер контейнера)."""
        try:
            kids = [w for w in self.inner.winfo_children() if w.winfo_ismapped()]
            h = max([w.winfo_y() + w.winfo_height() for w in kids] or [0]) + 4
            self.canvas.configure(scrollregion=(0, 0, max(1, self.inner.winfo_width()), max(1, h)))
        except Exception:       # noqa: BLE001
            self.canvas.configure(scrollregion=self.canvas.bbox('all'))

    def _bind_wheel(self, _e):
        c = self.canvas
        def wheel(n):               # прокрутка только если содержимое не помещается (иначе Tk двигает пустое поле)
            if c.yview() != (0.0, 1.0):
                c.yview_scroll(n, 'units')
        c.bind_all('<Button-4>', lambda e: wheel(-3))
        c.bind_all('<Button-5>', lambda e: wheel(3))
        c.bind_all('<MouseWheel>', lambda e: wheel(-3 if e.delta > 0 else 3))

    def _unbind_wheel(self, _e):
        for ev in ('<Button-4>', '<Button-5>', '<MouseWheel>'):
            self.canvas.unbind_all(ev)

    def clear(self):
        for w in self.inner.winfo_children():
            w.destroy()
        self.canvas.yview_moveto(0)


# ----------------------------------------------------------------------------
#  ВИРТУАЛЬНЫЙ СИГНАЛ: как цепочка обрабатывает искусственный сигнал (шум, тон) — без звука.
#  Ядро расчётов (не зависит от tkinter): сигнал делает сам ffmpeg, анализ — на чистом Python
#  (если установлен numpy — используется он, это просто быстрее).
# ----------------------------------------------------------------------------
try:
    import numpy as _np
except Exception:       # noqa: BLE001
    _np = None

VS_RATE = 44100
VS_MODES = [('freq', 'vsmode.freq'), ('noise', 'vsmode.noise'), ('nwave', 'vsmode.nwave'),
            ('tone', 'vsmode.tone'), ('wave', 'vsmode.wave'), ('dyn', 'vsmode.dyn'),
            ('spec', 'vsmode.spec'), ('fall', 'vsmode.fall')]      # (код режима, ключ перевода)
VS_SPEC_MODES = {'spec', 'fall'}        # спектрограмма и «водопад»: спектр во времени
VS_NEED_FREQ = {'tone', 'wave', 'dyn'}


GAUSS_EDGE = '#3a8fd9'      # ободок кнопки «Гаусс», когда она включена
NOISE_COLORS = ('white', 'pink', 'brown', 'blue', 'violet', 'velvet')      # все цвета, которые умеет anoisesrc
VS_NEED_NOISE = {'freq', 'noise', 'nwave', 'spec', 'fall'}
GAUSS_N = 12        # столько независимых источников суммируется для нормального распределения


def noise_source(color, level, gauss, rate=VS_RATE, dur=6):
    """lavfi-источник шума. Равномерное распределение — сам anoisesrc; нормальное — сумма GAUSS_N независимых
    источников (центральная предельная теорема), амплитуда каждого уменьшена так, что мощность та же, что у одного."""
    color = color if color in NOISE_COLORS else 'white'
    amp = 10 ** (level / 20.0)
    if not gauss:
        return 'anoisesrc=color=%s:sample_rate=%d:amplitude=%.5f:duration=%d:seed=7' % (color, rate, amp, dur)
    parts = ['anoisesrc=color=%s:sample_rate=%d:amplitude=%.5f:duration=%d:seed=%d[n%d]'
             % (color, rate, amp / math.sqrt(GAUSS_N), dur, 7 + 13 * i, i) for i in range(GAUSS_N)]
    return ';'.join(parts) + ';' + ''.join('[n%d]' % i for i in range(GAUSS_N)) + 'amix=inputs=%d:normalize=0' % GAUSS_N


def noise_label(color, gauss):
    """Подпись шума: «белый» или «белый, нормальное распределение»."""
    return tr('noise.' + (color if color in NOISE_COLORS else 'white')) + (', ' + tr('noise.gauss') if gauss else '')


def vs_source(mode, freq, level, color='white', gauss=False, src='noise'):
    """(lavfi-источник, длительность с) для режима. level — пиковый уровень в дБFS.
    src для спектрограммы/«водопада»: 'noise' (выбранный шум) или 'sweep' (логарифмический свип 20 Гц … 20 кГц за 6 с)."""
    r = VS_RATE
    if mode in VS_SPEC_MODES and src == 'sweep':
        expr = "sin(2*PI*20*6/log(1000)*(pow(1000,t/6)-1))*pow(10,%g/20)" % level
        return "aevalsrc='%s':sample_rate=%d:duration=6" % (expr, r), 6.0
    if mode in VS_NEED_NOISE:
        return noise_source(color, level, gauss, r, 6), 6.0
    if mode == 'dyn':       # тихо – средне – тихо – громко – тихо: видно порог, атаку и восстановление
        q, m, lo = level - 40, level - 12, level
        expr = ("sin(2*PI*%g*t)*pow(10,if(lt(t,0.5),%g,if(lt(t,1.5),%g,if(lt(t,2.3),%g,if(lt(t,3.3),%g,%g))))/20)"
                % (freq, q, m, q, lo, q))
        return "aevalsrc='%s':sample_rate=%d:duration=4.3" % (expr, r), 4.3
    d = 3.0 if mode == 'tone' else 1.6
    return 'sine=frequency=%g:sample_rate=%d:duration=%g,volume=%.3fdB' % (freq, r, d, level + 18.0618), d


def vs_slope(pts, f_lo=100.0, f_hi=10000.0):
    """Наклон спектра в дБ на октаву (линейная регрессия по точкам (частота, дБ) между f_lo и f_hi)."""
    q = [(math.log2(f), v) for f, v in pts if f_lo <= f <= f_hi]
    if len(q) < 3:
        return 0.0
    mx, my = sum(a for a, _ in q) / len(q), sum(b for _, b in q) / len(q)
    den = sum((a - mx) ** 2 for a, _ in q)
    return sum((a - mx) * (b - my) for a, b in q) / den if den else 0.0


def vs_peak_counts(w):
    """(положительных пиков, отрицательных впадин): локальные максимумы выше нуля и минимумы ниже нуля."""
    pos = sum(1 for i in range(1, len(w) - 1) if w[i] > w[i - 1] and w[i] >= w[i + 1] and w[i] > 0)
    neg = sum(1 for i in range(1, len(w) - 1) if w[i] < w[i - 1] and w[i] <= w[i + 1] and w[i] < 0)
    return pos, neg


def vs_render(ff, source, chain, timeout=90):
    """Прогоняет источник через цепочку -> (список/массив отсчётов моно 44100 Гц, текст ошибки)."""
    cmd = [ff, '-hide_banner', '-v', 'error', '-f', 'lavfi', '-i', source]
    if chain:
        cmd += ['-af', chain]
    cmd += ['-ac', '1', '-ar', str(VS_RATE), '-f', 'f32le', '-']
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    if p.returncode != 0 or not p.stdout:
        err = [ln for ln in p.stderr.decode('utf-8', 'replace').splitlines() if ln.strip()]
        return None, '\n'.join(err[-4:]) or tr('vs_render.1') % p.returncode
    import array
    a = array.array('f')
    a.frombytes(p.stdout[:len(p.stdout) // 4 * 4])
    if sys.byteorder == 'big':
        a.byteswap()
    return a, ''


def _fft(a):
    """Комплексное БПФ (радикс-2, на месте). len(a) — степень двойки."""
    n = len(a)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    length = 2
    while length <= n:
        half = length // 2
        tw = [complex(math.cos(-2 * math.pi * k / length), math.sin(-2 * math.pi * k / length)) for k in range(half)]
        for i in range(0, n, length):
            for k in range(half):
                u = a[i + k]
                v = a[i + k + half] * tw[k]
                a[i + k] = u + v
                a[i + k + half] = u - v
        length <<= 1
    return a


def _vs_window(nfft, kind):
    if kind == 'flattop':       # точная амплитуда синусоиды при любой частоте (нет «потерь на скалывание»)
        a = (0.21557895, 0.41663158, 0.277263158, 0.083578947, 0.006947368)
        return [sum(((-1) ** k) * a[k] * math.cos(2 * math.pi * k * i / nfft) for k in range(5)) for i in range(nfft)]
    return [0.5 - 0.5 * math.cos(2 * math.pi * i / nfft) for i in range(nfft)]


def vs_spectra(x, y, nfft, starts, window='hann'):
    """Средние спектры мощности |X|², |Y|² по окнам ('hann' или 'flattop') с началами starts.
    -> (px, py, сумма окна): списки длиной nfft/2+1."""
    if _np is not None:
        w = _np.array(_vs_window(nfft, window))
        wsum = float(w.sum())
        xa, ya = _np.asarray(x, dtype=_np.float64), _np.asarray(y, dtype=_np.float64)
        px = _np.zeros(nfft // 2 + 1)
        py = _np.zeros(nfft // 2 + 1)
        for s in starts:
            px += _np.abs(_np.fft.rfft(xa[s:s + nfft] * w)) ** 2
            py += _np.abs(_np.fft.rfft(ya[s:s + nfft] * w)) ** 2
        return (px / len(starts)).tolist(), (py / len(starts)).tolist(), wsum
    w = _vs_window(nfft, window)
    wsum = sum(w)
    px = [0.0] * (nfft // 2 + 1)
    py = [0.0] * (nfft // 2 + 1)
    for s in starts:
        z = _fft([complex(x[s + i] * w[i], y[s + i] * w[i]) for i in range(nfft)])      # два сигнала в одном БПФ
        for k in range(nfft // 2 + 1):
            zk, zc = z[k], z[(nfft - k) % nfft].conjugate()
            xk, yk = (zk + zc) / 2, (zk - zc) / 2j
            px[k] += xk.real ** 2 + xk.imag ** 2
            py[k] += yk.real ** 2 + yk.imag ** 2
    n = float(len(starts))
    return [v / n for v in px], [v / n for v in py], wsum


def vs_log_bands(p, nfft, n=260, width_oct=1 / 6, peak=False, f_lo=20.0, f_hi=20000.0):
    """Значения по бинам -> [(частота, значение)] на логарифмической сетке (среднее или максимум в полосе)."""
    binhz = VS_RATE / float(nfft)
    f_hi = min(f_hi, VS_RATE / 2.0 - binhz)
    cs = [0.0]
    for v in p:
        cs.append(cs[-1] + v)
    out = []
    for i in range(n):
        f = f_lo * (f_hi / f_lo) ** (i / float(n - 1))
        lo = f * 2 ** (-width_oct / 2) / binhz
        hi = f * 2 ** (width_oct / 2) / binhz
        i0, i1 = int(math.floor(lo)), int(math.ceil(hi))
        i1 = min(max(i1, i0), len(p) - 1)
        i0 = max(0, min(i0, i1))
        if peak:
            out.append((f, max(p[i0:i1 + 1])))
        else:
            out.append((f, (cs[i1 + 1] - cs[i0]) / (i1 - i0 + 1)))
    return out


def vs_envelope(x, win=0.02, hop=0.005):
    """Уровень (RMS, дБFS) во времени: [(t, дБ)]."""
    import itertools
    sq = [0.0] + list(itertools.accumulate(float(v) * float(v) for v in x))
    w, h = int(win * VS_RATE), int(hop * VS_RATE)
    out = []
    for s in range(0, len(x) - w, h):
        m = (sq[s + w] - sq[s]) / w
        out.append(((s + w / 2.0) / VS_RATE, 10 * math.log10(m + 1e-12)))
    return out


SPEC_ROWS, FALL_ROWS, SPEC_RANGE = 170, 150, 66      # строк по частоте и динамический диапазон (дБ)


def vs_stft(x, y, n, rows):
    """Короткое БПФ входа и выхода: спектр во времени на логарифмической шкале частот.
    -> {'frames_in', 'frames_out': [[дБ по rows полосам] на кадр], 'times': [с], 'dur', 'rows', 'lo', 'hi'} (lo/hi — границы шкалы, дБ)."""
    nfft = 2048
    hop = 1024 if _np is not None else 4096        # без numpy БПФ медленный: меньше кадров
    starts = list(range(0, n - nfft, hop))
    norm = nfft * 3.0 / 8.0
    fin, fout = [], []
    for s0 in starts:
        px, py, _ = vs_spectra(x, y, nfft, [s0])
        for p, dst in ((px, fin), (py, fout)):
            dst.append([10 * math.log10(v / norm + 1e-20) for _f, v in vs_log_bands(p, nfft, n=rows, width_oct=1 / 8)])
    top = max(max(max(f) for f in fin), max(max(f) for f in fout))
    hi = math.ceil((top + 3) / 6.0) * 6
    return {'frames_in': fin, 'frames_out': fout, 'times': [(s0 + nfft / 2.0) / VS_RATE for s0 in starts],
            'dur': n / float(VS_RATE), 'rows': rows, 'lo': hi - SPEC_RANGE, 'hi': hi}


def vs_compute(ff, mode, freq, level, chain, ref_cache=None, color='white', gauss=False, src='noise'):
    """Главная функция: -> словарь данных для рисования (или {'error': текст})."""
    srcs, dur = vs_source(mode, freq, level, color, gauss, src)
    key = (srcs,)
    if ref_cache is not None and key in ref_cache:
        x, ex = ref_cache[key], ''
    else:
        x, ex = vs_render(ff, srcs, '')
        if x is not None and ref_cache is not None:
            ref_cache.clear()
            ref_cache[key] = x
    if x is None:
        return {'error': tr('vs_compute.1') + ex}
    y, ey = vs_render(ff, srcs, chain)
    if y is None:
        return {'error': tr('vs_compute.2') + ey}
    n = min(len(x), len(y))
    if n < 4096:
        return {'error': tr('vs_compute.3') % len(y)}
    res = {'mode': mode, 'freq': freq, 'level': level, 'color': color, 'gauss': bool(gauss), 'peak_in': max(abs(min(x)), abs(max(x))),
           'peak_out': max(abs(min(y)), abs(max(y)))}
    if mode == 'freq':
        nfft = 8192 if _np is not None else 4096
        segs = list(range(int(0.5 * VS_RATE), n - nfft, nfft // 2))        # без первых 0.5 с (переходные процессы)
        if _np is None:
            segs = segs[:40]
        px, py, _ = vs_spectra(x, y, nfft, segs)
        bx, by = vs_log_bands(px, nfft), vs_log_bands(py, nfft)
        eps = 1e-20
        res['gain'] = [(f, 10 * math.log10((b + eps) / (a + eps))) for (f, a), (_f, b) in zip(bx, by)]
        res['in_db'] = [(f, 10 * math.log10(v + eps)) for f, v in bx]
        res['out_db'] = [(f, 10 * math.log10(v + eps)) for f, v in by]
        res['segments'] = len(segs)
    elif mode == 'noise':
        nfft = 4096
        segs = list(range(int(0.5 * VS_RATE), n - nfft, nfft))[:10]            # мало усреднений: шум остаётся «живым»
        px, py, _ = vs_spectra(x, y, nfft, segs)
        norm = nfft * 3.0 / 8.0                                                # Σw² окна Ханна: белый шум -> ровная линия
        db = lambda p: 10 * math.log10(p / norm + 1e-20)                       # noqa: E731
        res['in_db'] = [(f, db(v)) for f, v in vs_log_bands(px, nfft, n=320, width_oct=1 / 16)]
        res['out_db'] = [(f, db(v)) for f, v in vs_log_bands(py, nfft, n=320, width_oct=1 / 16)]
        res['segments'] = len(segs)
        res['slope'] = vs_slope(res['in_db'])
    elif mode == 'nwave':
        s0, m = int(1.0 * VS_RATE), int(0.02 * VS_RATE)
        res['span'] = 0.02
        res['in_wave'] = [(i / VS_RATE, float(x[s0 + i])) for i in range(m)]
        res['out_wave'] = [(i / VS_RATE, float(y[s0 + i])) for i in range(m)]
        res['peaks_in'] = vs_peak_counts([v for _, v in res['in_wave']])
        res['peaks_out'] = vs_peak_counts([v for _, v in res['out_wave']])
    elif mode in VS_SPEC_MODES:
        res.update(vs_stft(x, y, n, SPEC_ROWS if mode == 'spec' else FALL_ROWS))
        res['src'] = src
    elif mode == 'tone':
        nfft = 16384 if _np is not None else 8192
        start = min(int(1.0 * VS_RATE), n - nfft)
        px, py, wsum = vs_spectra(x, y, nfft, [start], 'flattop')
        amp = lambda p: [20 * math.log10(math.sqrt(v) / (wsum / 2.0) + 1e-9) for v in p]    # noqa: E731
        res['in_spec'] = vs_log_bands(amp(px), nfft, n=700, width_oct=1 / 24, peak=True)
        res['out_spec'] = vs_log_bands(amp(py), nfft, n=700, width_oct=1 / 24, peak=True)
        # гармоники: уровень на 2f..6f относительно основной (по пику в ±3% от кратной частоты)
        binhz = VS_RATE / float(nfft)

        def peak_at(p, f):
            k = int(round(f / binhz))
            w = max(2, int(f * 0.03 / binhz))
            return max(p[max(0, k - w):k + w + 1])
        base = peak_at(py, freq)
        res['harm'] = [(m, 10 * math.log10(peak_at(py, freq * m) / (base + 1e-30) + 1e-30))
                       for m in range(2, 8) if freq * m < VS_RATE / 2 - 200]
        res['fund_db'] = (20 * math.log10(math.sqrt(base) / (wsum / 2.0) + 1e-9))
    elif mode == 'wave':
        span = min(0.06, max(0.004, 4.0 / freq))
        s0 = int(1.0 * VS_RATE)
        m = max(8, int(span * VS_RATE))
        res['span'] = span
        res['in_wave'] = [(i / VS_RATE, float(x[s0 + i])) for i in range(m)]
        res['out_wave'] = [(i / VS_RATE, float(y[s0 + i])) for i in range(m)]
    else:
        res['in_env'] = vs_envelope(x[:n])
        res['out_env'] = vs_envelope(y[:n])
        res['dur'] = n / float(VS_RATE)
    return res


# ---- рисование: «примитивы» (холст tkinter и SVG для тестов рисуют одно и то же) ----------


def _nice_step(span, max_ticks=9):
    for st in (1, 2, 3, 5, 6, 10, 12, 20, 30, 50, 100):
        if span / st <= max_ticks:
            return st
    return 100


def _freq_label(f):
    return ('%gk' % (f / 1000.0)) if f >= 1000 else '%g' % f


class Chart:
    def __init__(self, w, h, px, xmin, xmax, ymin, ymax, xlog=False):
        self.w, self.h, self.px = w, h, px
        self.l, self.r, self.t, self.b = int(px * 4.6), int(px * 1.2), int(px * 2.3), int(px * 3.2)
        self.xmin, self.xmax, self.ymin, self.ymax, self.xlog = xmin, xmax, ymin, ymax, xlog
        self.prims = [('rect', 0, 0, w, h, VS_BG, '')]
        self.prims.append(('rect', self.l, self.t, w - self.r, h - self.b, '', VS_AXIS))

    def gx(self, x):
        pw = max(1, self.w - self.l - self.r)
        f = (math.log(max(x, 1e-9) / self.xmin) / math.log(self.xmax / self.xmin)) if self.xlog else (x - self.xmin) / float(self.xmax - self.xmin)
        return self.l + f * pw

    def gy(self, y):
        ph = max(1, self.h - self.t - self.b)
        return self.t + (1 - (y - self.ymin) / float(self.ymax - self.ymin)) * ph

    def grid(self, xticks, yticks, xlabel, ylabel, xfmt, yfmt='%g', zero=None):
        for x in xticks:
            gx = self.gx(x)
            self.prims.append(('line', [gx, self.t, gx, self.h - self.b], VS_GRID, GRAPH_GRID_W, None))
            self.prims.append(('text', gx, self.h - self.b + self.px * 0.4, xfmt(x), VS_TEXT, 'n', self.px, False))
        for y in yticks:
            gy = self.gy(y)
            self.prims.append(('line', [self.l, gy, self.w - self.r, gy], VS_AXIS if y == zero else VS_GRID, GRAPH_GRID_W, None))
            self.prims.append(('text', self.l - self.px * 0.4, gy, yfmt % y, VS_TEXT, 'e', self.px, False))
        self.prims.append(('text', (self.l + self.w - self.r) / 2.0, self.h - self.px * 0.2, xlabel, VS_TEXT, 's', self.px, True))
        self.prims.append(('text', self.px * 0.4, self.t - self.px * 0.5, ylabel, VS_TEXT, 'sw', self.px, True))

    def series(self, pts, color, width=None):
        if width is None:
            width = GRAPH_OUT_W if color == VS_OUT else GRAPH_IN_W
        run = []
        for x, y in list(pts) + [(None, None)]:
            if x is not None and y > self.ymin:
                run += [self.gx(x), self.gy(min(self.ymax, y))]
                continue
            if len(run) >= 4:
                self.prims.append(('line', run, color, width, None))
            run = []

    def legend(self, items):
        x = self.l + self.px * 0.8
        y = self.t + self.px * 0.8
        for color, text in items:
            self.prims.append(('line', [x, y, x + self.px * 2, y], color, max(3, GRAPH_OUT_W + 1), None))
            self.prims.append(('text', x + self.px * 2.5, y, text, VS_TEXT, 'w', self.px, False))
            y += self.px * 1.5

    def note(self, lines, color=None):
        color = color or VS_TEXT
        x = self.w - self.r - self.px * 0.8
        y = self.t + self.px * 0.8
        for ln in lines:
            self.prims.append(('text', x, y, ln, color, 'e', self.px, False))
            y += self.px * 1.5


def vs_error_prims(w, h, px, text, color=None):
    color = color or VS_WARN
    prims = [('rect', 0, 0, w, h, VS_BG, '')]
    y = h / 2.0 - px * len(text.splitlines())
    for ln in text.splitlines()[:8]:
        prims.append(('text', w / 2.0, y, ln[:120], color, 'center', px * 1.1, False))
        y += px * 1.7
    return prims


def vs_prims(res, w, h, px):
    """Данные расчёта -> список примитивов для размера w×h пикселей (px — высота шрифта в пикселях)."""
    if 'error' in res:
        return vs_error_prims(w, h, px, res['error'])
    mode = res['mode']
    if mode in VS_SPEC_MODES:
        return vs_spec_prims(res, w, h, px) if mode == 'spec' else vs_fall_prims(res, w, h, px)
    xticks_f = [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]
    if mode == 'freq':
        g = [v for _, v in res['gain']]
        lo, hi = min(g), max(g)
        ymin = math.floor((lo - 2) / 6.0) * 6
        ymax = math.ceil((hi + 2) / 6.0) * 6
        if ymax - ymin < 18:
            mid = (ymax + ymin) / 2.0
            ymin, ymax = math.floor((mid - 9) / 6.0) * 6, math.ceil((mid + 9) / 6.0) * 6
        ymax, ymin = min(ymax, 60), max(ymin, -120)
        st = _nice_step(ymax - ymin)
        yt = [v for v in range(int(math.ceil(ymin / st) * st), int(ymax) + 1, st)]
        c = Chart(w, h, px, 20, 20000, ymin, ymax, xlog=True)
        c.grid(xticks_f, yt, tr('vs_prims.1'), tr('vs_prims.2'), _freq_label, '%d', zero=0)
        c.series(res['gain'], VS_OUT)
        c.legend([(VS_OUT, tr('vs_prims.3') % noise_label(res.get('color'), res.get('gauss')))])
        return c.prims
    if mode == 'noise':
        vals = [v for _, v in res['in_db'] + res['out_db']]
        ymax = math.ceil((max(vals) + 3) / 6.0) * 6
        ymin = max(ymax - 72, math.floor((min(res['out_db'][i][1] for i in range(len(res['out_db']))) - 3) / 6.0) * 6)
        if ymax - ymin < 24:
            ymin = ymax - 24
        st = _nice_step(ymax - ymin)
        c = Chart(w, h, px, 20, 20000, ymin, ymax, xlog=True)
        c.grid(xticks_f, list(range(int(math.ceil(ymin / st) * st), int(ymax) + 1, st)), tr('vs_prims.1'),
               tr('vs_prims.4'), _freq_label, '%d')
        c.series(res['in_db'], VS_IN)
        c.series(res['out_db'], VS_OUT)
        c.legend([(VS_IN, tr('vs_prims.5') % noise_label(res.get('color'), res.get('gauss'))), (VS_OUT, tr('vs_prims.6'))])
        return c.prims
    if mode == 'tone':
        top = max(v for _, v in res['out_spec'] + res['in_spec'])
        ymax = min(24, math.ceil((top + 4) / 10.0) * 10)
        ymin = ymax - 110
        c = Chart(w, h, px, 20, 20000, ymin, ymax, xlog=True)
        c.grid(xticks_f, list(range(int(ymin), int(ymax) + 1, 10)), tr('vs_prims.1'), tr('vs_prims.7'), _freq_label, '%d', zero=0)
        c.series(res['in_spec'], VS_IN)
        c.series(res['out_spec'], VS_OUT)
        c.legend([(VS_IN, tr('vs_prims.8') % (res['freq'], res['level'])), (VS_OUT, tr('vs_prims.6'))])
        return c.prims
    if mode in ('wave', 'nwave'):
        span = res['span']
        amp = max(max(abs(v) for _, v in res['in_wave']), max(abs(v) for _, v in res['out_wave']), 1e-4) * 1.05
        ystep = next(st for st in (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 50)
                     if amp / st <= 4.01)
        amp = math.ceil(amp / ystep) * ystep
        c = Chart(w, h, px, 0, span * 1000.0, -amp, amp)
        st = _nice_step(span * 1000.0, 10)
        xt = [v for v in range(0, int(span * 1000) + 1, max(1, st if span * 1000 > 10 else 1))]
        if span * 1000 <= 10:
            xt = [i * 0.5 for i in range(0, int(span * 2000) + 1)]
        ys = [k * ystep for k in range(-int(round(amp / ystep)), int(round(amp / ystep)) + 1)]
        c.grid(xt, ys, tr('vs_prims.9'), tr('vs_prims.10'), lambda v: '%g' % v, '%g', zero=0)
        c.series([(t * 1000.0, v) for t, v in res['in_wave']], VS_IN)
        c.series([(t * 1000.0, v) for t, v in res['out_wave']], VS_OUT)
        c.legend([(VS_IN, tr('vs_prims.11') + (tr('vs_prims.12') % noise_label(res.get('color'), res.get('gauss')) if mode == 'nwave' else tr('vs_prims.13') % res['freq'])),
                  (VS_OUT, tr('vs_prims.6'))])
        return c.prims
    top = max(v for _, v in res['in_env'] + res['out_env'])
    ymax = math.ceil((top + 3) / 6.0) * 6
    ymin = ymax - 78
    c = Chart(w, h, px, 0, res['dur'], ymin, ymax)
    st = 0.5 if res['dur'] <= 6 else 1.0
    c.grid([i * st for i in range(0, int(res['dur'] / st) + 1)], list(range(int(ymin), int(ymax) + 1, 6)),
           tr('vs_prims.14'), tr('vs_prims.15'), lambda v: '%g' % v, '%d')
    c.series(res['in_env'], VS_IN)
    c.series(res['out_env'], VS_OUT)
    c.legend([(VS_IN, tr('vs_prims.16') % res['freq']), (VS_OUT, tr('vs_prims.6'))])
    return c.prims


def _lerp_rgb(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


_HEAT_STOPS = [(0.0, (4, 4, 20)), (0.2, (60, 14, 110)), (0.45, (170, 40, 100)), (0.7, (240, 110, 30)), (0.88, (252, 200, 60)), (1.0, (255, 255, 200))]
# цветовые гаммы спектрограммы / «водопада» (кнопки D R G B BW в окне графиков): ключ -> опорные точки (уровень 0..1, RGB)
HEAT_SCHEMES = {
    'D': _HEAT_STOPS,
    'R': [(0.0, (12, 0, 0)), (0.35, (100, 0, 6)), (0.7, (225, 30, 20)), (0.9, (255, 140, 100)), (1.0, (255, 225, 210))],
    'G': [(0.0, (0, 10, 2)), (0.35, (0, 90, 24)), (0.7, (30, 200, 60)), (0.9, (150, 245, 120)), (1.0, (225, 255, 215))],
    'B': [(0.0, (0, 6, 20)), (0.35, (0, 40, 100)), (0.7, (0, 120, 200)), (0.9, (110, 200, 245)), (1.0, (220, 245, 255))],
    'BW': [(0.0, (0, 0, 0)), (1.0, (255, 255, 255))],
}
HEAT_ORDER = ['D', 'R', 'G', 'B', 'BW']
HEAT_EDGE = {'D': '#8e44ad', 'R': '#e03131', 'G': '#2fb344', 'B': '#0b5fa5', 'BW': '#ffffff'}       # ободок включённой кнопки гаммы


def _heat_lut(stops=None):
    lut = []
    for i in range(256):
        t = i / 255.0
        for (t0, c0), (t1, c1) in zip(stops or _HEAT_STOPS, (stops or _HEAT_STOPS)[1:]):
            if t <= t1:
                lut.append(bytes(_lerp_rgb(c0, c1, (t - t0) / (t1 - t0))))
                break
    return lut


_HEAT = _heat_lut()
HEAT_NOW, HEAT_BRIGHT, HEAT_HAZE = 'D', 100, False


def set_heat(key=None, bright=None, haze=None):
    """Цветовая гамма (key), яркость в % (bright, 20..100) и режим «Дымка» (haze) спектрограммы и «водопада». Таблица цветов
    пересобирается на месте (все ссылки на _HEAT остаются верными); яркость < 100 % — затемнение или, при «Дымке», смешивание с
    фоном графика."""
    global HEAT_NOW, HEAT_BRIGHT, HEAT_HAZE
    if key in HEAT_SCHEMES:
        HEAT_NOW = key
    if bright is not None:
        HEAT_BRIGHT = max(20, min(100, int(bright)))
    if haze is not None:
        HEAT_HAZE = bool(haze)
    lut = _heat_lut(HEAT_SCHEMES[HEAT_NOW])
    try:
        bg = _hex(VS_BG) if HEAT_HAZE else (0, 0, 0)
    except (ValueError, TypeError):
        bg = (255, 255, 255) if HEAT_HAZE else (0, 0, 0)
    if HEAT_HAZE:        # «Дымка»: всегда подмешивается часть фона (по умолчанию 10 %, настройка heat_haze_strength 5..50 %)
        s = max(5, min(50, int(CFG.get('heat_haze_strength', 10)))) / 100.0
        lut = [bytes(int(round(c[i] * (1 - s) + bg[i] * s)) for i in range(3)) for c in lut]
    k = HEAT_BRIGHT / 100.0
    if k < 1.0:
        lut = [bytes(int(round(c[i] * k + bg[i] * (1 - k))) for i in range(3)) for c in lut]
    _HEAT[:] = lut


def png_rgb(w, h, rows, level=6):
    """RGB-картинка w×h (rows — список байтовых строк по 3*w байт) -> PNG."""
    raw = b''.join(b'\x00' + r for r in rows)

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw, level)) + chunk(b'IEND', b''))


_HEAT_IDX = []        # кэш «номеров цвета» (0..255) для каждого пикселя: [(frames, lo, hi, w, h, строки)]


def _heat_index(frames, lo, hi, w, h):
    """Для каждой строки картинки — байты с номером цвета (0..255) каждого пикселя. Не зависит от гаммы и яркости, поэтому
    считается один раз на размер картинки и результат, а смена гаммы / яркости только подставляет цвета."""
    for c in _HEAT_IDX:
        if c[0] is frames and c[1:5] == (lo, hi, w, h):
            return c[5]
    nf, nr = len(frames), len(frames[0])
    span = float(hi - lo)
    cols = [min(nf - 1, int(x * nf / float(w))) for x in range(w)]
    by_r, rows = {}, []
    for y in range(h):
        r = min(nr - 1, int((h - 1 - y) * nr / float(h)))
        if r not in by_r:                                  # строки спектра повторяются на соседних пикселях
            by_r[r] = bytes(max(0, min(255, int((frames[c][r] - lo) / span * 255))) for c in cols)
        rows.append(by_r[r])
    del _HEAT_IDX[3:]                                      # вход и выход (+ запас на смену размера)
    _HEAT_IDX.insert(0, (frames, lo, hi, w, h, rows))
    return rows


def heat_png(frames, lo, hi, w, h):
    """frames[кадр][строка 0=низкие частоты] (дБ) -> PNG w×h: время слева направо, частота снизу вверх."""
    rows = _heat_index(frames, lo, hi, w, h)
    tabs = [bytes(_HEAT[i][c] for i in range(256)) for c in range(3)]
    done, out = {}, []
    for r in rows:
        o = done.get(r)
        if o is None:                                      # одинаковые строки красятся один раз
            b = bytearray(3 * w)
            b[0::3], b[1::3], b[2::3] = r.translate(tabs[0]), r.translate(tabs[1]), r.translate(tabs[2])
            o = done[r] = bytes(b)
        out.append(o)
    return png_rgb(w, h, out, 1)


def _rgb_hex(c):
    return '#%02x%02x%02x' % tuple(c)


def vs_spec_prims(res, w, h, px):
    """Спектрограммы входа (сверху) и выхода (снизу): ось X — время, Y — частота (лог.), цвет — уровень."""
    px = float(px)
    l, r, t, b = int(px * 4.6), int(px * 6.2), int(px * 0.6), int(px * 3.2)
    lab, gap = int(px * 1.5), int(px * 0.6)
    ph = (h - t - b - 2 * lab - gap) / 2.0
    prims = [('rect', 0, 0, w, h, VS_BG, '')]
    pw = int(w - l - r)
    if ph < 20 or pw < 40:
        return prims
    lo, hi, dur = res['lo'], res['hi'], res['dur']
    fticks = [50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]
    lg = math.log(20000.0 / 20.0)
    y0 = t
    for k, (key, name) in enumerate((('frames_in', tr('vs2.in')), ('frames_out', tr('vs2.out')))):
        y0 = t + k * (ph + lab + gap) + lab
        x0, y1 = l, y0 + ph
        prims.append(('text', x0 + pw, y0 - px * 0.2, name, VS_TEXT, 'se', px, True))
        prims.append(('image', x0, y0, x0 + pw, int(y1), heat_png(res[key], lo, hi, pw, int(y1) - int(y0))))
        prims.append(('rect', x0, y0, x0 + pw, int(y1), '', VS_AXIS))
        for f in fticks:
            gy = int(y1) - (math.log(f / 20.0) / lg) * (int(y1) - int(y0))
            prims.append(('line', [x0 - px * 0.4, gy, x0, gy], VS_AXIS, 1, None))
            prims.append(('text', x0 - px * 0.6, gy, _freq_label(f), VS_TEXT, 'e', px, False))
    yb = y0 + ph
    st = 0.5 if dur <= 4 else 1.0
    for i in range(0, int(dur / st) + 1):
        gx = l + (i * st / dur) * pw
        prims.append(('line', [gx, yb, gx, yb + px * 0.4], VS_AXIS, 1, None))
        prims.append(('text', gx, yb + px * 0.5, '%g' % (i * st), VS_TEXT, 'n', px, False))
    prims.append(('text', l + pw / 2.0, h - px * 0.1, tr('vs_prims.14'), VS_TEXT, 's', px, True))
    prims.append(('text', px * 0.3, t + px * 0.8, tr('vs_prims.1'), VS_TEXT, 'w', px, True))
    # шкала цвета
    cx0, cx1 = w - r + px * 1.0, w - r + px * 2.2
    cy0, cy1 = t + lab, y0 + ph
    ch = max(8, int(cy1 - cy0))
    bar = png_rgb(2, ch, [bytes(_HEAT[255 - int(i * 255 / max(1, ch - 1))]) * 2 for i in range(ch)])
    prims.append(('image', cx0, cy0, cx1, cy0 + ch, bar))
    prims.append(('rect', cx0, cy0, cx1, cy0 + ch, '', VS_AXIS))
    step = _nice_step(hi - lo, 7)
    step = max(6, step)
    v = int(math.ceil(lo / step) * step)
    while v <= hi:
        gy = cy0 + (1 - (v - lo) / float(hi - lo)) * ch
        prims.append(('text', cx1 + px * 0.3, gy, '%d' % v, VS_TEXT, 'w', px, False))
        v += step
    prims.append(('text', cx0, cy0 - px * 0.2, tr('vs2.db'), VS_TEXT, 'sw', px, True))
    return prims


def vs_fall_prims(res, w, h, px):
    """«Водопад»: спектры выхода во времени, друг за другом (дальше — раньше), ближние закрывают дальние."""
    px = float(px)
    l, r, t, b = int(px * 3.0), int(px * 5.0), int(px * 1.2), int(px * 3.2)
    prims = [('rect', 0, 0, w, h, VS_BG, '')]
    pw, ph = w - l - r, h - t - b
    if pw < 80 or ph < 60:
        return prims
    frames, times = res['frames_out'], res['times']
    nsl = 80
    idx = [int(round(i * (len(frames) - 1) / float(max(1, nsl - 1)))) for i in range(nsl)]
    dx, dy = pw * 0.2, ph * 0.45                 # сдвиг самого дальнего среза относительно ближнего
    cw, chh = pw - dx, ph - dy                   # размеры одного среза
    lo, hi, rows = res['lo'], res['hi'], res['rows']
    base = _hex_rgb(VS_BG) if VS_BG.startswith('#') and len(VS_BG) == 7 else (255, 255, 255)
    flo = max(lo, hi - 54)                       # высота среза — 54 дБ: глубже уже «пол»
    K = 10                                       # ступеней цвета по высоте: цвет зависит от высоты, как на спектрограмме
    sp = dy / float(nsl - 1) + 1                 # заливка до следующего среза: без «щелей» между ними
    amp = chh * 0.8
    for k in range(nsl - 1, -1, -1):             # от дальнего (раннее время) к ближнему
        fr = frames[idx[k]]
        z = k / float(max(1, nsl - 1))           # 0 — ближний … 1 — дальний
        ox, oy = l + dx * z, t + dy * (1 - z)
        yb = oy + chh
        xs = [ox + cw * i / float(rows - 1) for i in range(rows)]
        hs = [max(0.0, min(1.0, (v - flo) / (hi - flo))) for v in fr]
        fade = 0.5 * z

        def col(q):
            return _rgb_hex(_lerp_rgb(tuple(_HEAT[int((0.08 + 0.92 * q) * 255)]), base, fade))
        prims.append(('poly', [xs[0], yb + sp] + [c for i in range(rows) for c in (xs[i], yb - hs[i] * amp)] + [xs[-1], yb + sp],
                      col(0.0), '', 0))
        for j in range(1, K + 1):                # слой j: часть области выше уровня j/K, цвет — этого уровня
            q = j / float(K)
            if max(hs) <= q - 1.0 / K:
                break
            top = [c for i in range(rows) for c in (xs[i], yb - max(hs[i], q - 1.0 / K) * amp)]
            bot = [c for i in range(rows - 1, -1, -1) for c in (xs[i], yb - (q - 1.0 / K) * amp)]
            prims.append(('poly', top + bot, col(q - 0.5 / K), '', 0))
        prims.append(('line', [c for i in range(rows) for c in (xs[i], yb - hs[i] * amp)],
                      _rgb_hex(_lerp_rgb(tuple(_HEAT[int((0.2 + 0.4 * max(hs)) * 255)]), base, fade + 0.15)), 1, None))
    # ось частоты у ближнего среза и ось времени вдоль глубины
    for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
        gx = l + math.log(f / 20.0) / math.log(1000.0) * cw
        prims.append(('line', [gx, t + chh + dy, gx, t + chh + dy + px * 0.4], VS_AXIS, 1, None))
        prims.append(('text', gx, t + chh + dy + px * 0.5, _freq_label(f), VS_TEXT, 'n', px, False))
    prims.append(('line', [l, t + chh + dy, l + cw, t + chh + dy], VS_AXIS, 1, None))
    prims.append(('text', l + cw / 2.0, h - px * 0.1, tr('vs_prims.1'), VS_TEXT, 's', px, True))
    for k in (0, nsl // 2, nsl - 1):
        z = k / float(max(1, nsl - 1))
        prims.append(('text', l + cw + dx * z + px * 0.4, t + dy * (1 - z) + chh, '%.1f %s' % (times[idx[k]], tr('vs2.sec')), VS_TEXT, 'w', px, False))
    prims.append(('text', px * 0.3, t + px * 0.3, tr('vs2.fall_axis') % (hi - flo), VS_TEXT, 'nw', px, False))
    return prims


def vs_notes(res):
    """Текст под рисунком: (строка, предупреждение?)."""
    if 'error' in res:
        return '', False
    m = res['mode']
    if m == 'freq':
        return (tr('vs_notes.1') % res['level']), False
    if m in VS_SPEC_MODES:
        return tr('vs2.note_' + m) + tr('vs2.src_' + res.get('src', 'noise')), False
    if m == 'noise':
        t = tr('vs_notes.2') + tr('vs_notes.12') % res.get('slope', 0.0)
        if res.get('color') in ('blue', 'violet') and res.get('slope', 0.0) < 1.5:
            t += tr('vs_notes.13')
        return t, False
    if m == 'nwave':
        txt = tr('vs_notes.3') % (20 * math.log10(res['peak_out'] + 1e-9), tr('vs_notes.4') if res['peak_out'] >= 0.999 else '')
        if res.get('peaks_in'):
            txt += tr('vs_notes.11') % (res['peaks_in'] + res['peaks_out'])
        return txt, res['peak_out'] >= 0.999
    if m == 'tone':
        t = tr('vs_notes.5') % res['fund_db']
        if res['harm']:
            t += tr('vs_notes.6') + ', '.join('%d×: %.0f' % (k, d) for k, d in res['harm'][:6]) + \
                 tr('vs_notes.7')
        return t, False
    if m == 'wave':
        clip = res['peak_out'] >= 0.999
        return (tr('vs_notes.8')
                % (20 * math.log10(res['peak_out'] + 1e-9), tr('vs_notes.9') if clip else '')), clip

    def at(env, t):
        return min(env, key=lambda p: abs(p[0] - t))[1]
    qi, qo = at(res['in_env'], 0.3), at(res['out_env'], 0.3)
    mi, mo = at(res['in_env'], 1.2), at(res['out_env'], 1.2)
    li, lo = at(res['in_env'], 2.9), at(res['out_env'], 2.9)
    return (tr('vs_notes.10')
            % (qi, qo, mi, mo, li, lo)), False


def vs_svg(prims, w, h):
    """Те же примитивы -> SVG (для проверки рисунка вне tkinter)."""
    from xml.sax.saxutils import escape
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" font-family="DejaVu Sans, sans-serif">' % (w, h)]
    anchors = {'n': ('middle', 'hanging'), 's': ('middle', 'auto'), 'e': ('end', 'middle'), 'w': ('start', 'middle'),
               'sw': ('start', 'auto'), 'nw': ('start', 'hanging'), 'se': ('end', 'auto'), 'center': ('middle', 'middle')}
    for p in prims:
        if p[0] == 'rect':
            _, x0, y0, x1, y1, fill, outline = p
            out.append('<rect x="%g" y="%g" width="%g" height="%g" fill="%s" stroke="%s"/>' % (
                x0, y0, x1 - x0, y1 - y0, fill or 'none', outline or 'none'))
        elif p[0] == 'image':
            _, x0, y0, x1, y1, png = p
            out.append('<image x="%g" y="%g" width="%g" height="%g" preserveAspectRatio="none" href="data:image/png;base64,%s"/>' % (
                x0, y0, x1 - x0, y1 - y0, base64.b64encode(png).decode('ascii')))
        elif p[0] == 'poly':
            _, pts, fill, outline, width = p
            out.append('<polygon fill="%s" stroke="%s" stroke-width="%g" points="%s"/>' % (
                fill, outline, width, ' '.join('%.1f,%.1f' % (pts[i], pts[i + 1]) for i in range(0, len(pts), 2))))
        elif p[0] == 'line':
            _, pts, color, width, _d = p
            out.append('<polyline fill="none" stroke="%s" stroke-width="%g" stroke-linejoin="round" points="%s"/>' % (
                color, width, ' '.join('%.1f,%.1f' % (pts[i], pts[i + 1]) for i in range(0, len(pts), 2))))
        else:
            _, x, y, s, color, anc, size, bold = p
            ta, bl = anchors.get(anc, ('start', 'middle'))
            out.append('<text x="%.1f" y="%.1f" fill="%s" font-size="%g" text-anchor="%s" dominant-baseline="%s"%s>%s</text>' % (
                x, y, color, size, ta, bl, ' font-weight="bold"' if bold else '', escape(s)))
    out.append('</svg>')
    return '\n'.join(out)


# ----------------------------------------------------------------------------
#  ПИКТОГРАММЫ на кнопках + всплывающие подсказки. Значки рисуются кодом (векторно, со сглаживанием)
#  и передаются в Tk как PNG: без шрифтов, эмодзи и внешних файлов. Не получилось (старый Tk) — остаётся текст.
# ----------------------------------------------------------------------------
import base64
import struct
import zlib

ICON_DARK, ICON_BLUE, ICON_GREEN, ICON_RED, ICON_AMBER, ICON_GRAY = '#37474f', '#2e86de', '#2f9e44', '#e03131', '#f0a30a', '#7b8794'
ICON_ORANGE, ICON_WHITE, ICON_LIGHT = '#e8590c', '#ffffff', '#e8eef5'


def _hex(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _in_poly(x, y, pts):
    inside, j = False, len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _seg_dist(x, y, a, b):
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / float(dx * dx + dy * dy)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


# Примитивы в системе координат 24×24: каждый — (функция «точка внутри?», рамка (x0,y0,x1,y1))
def P_poly(*pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (lambda x, y: _in_poly(x, y, pts)), (min(xs), min(ys), max(xs), max(ys))


def P_rect(x0, y0, x1, y1, r=0.0):
    def f(x, y):
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return False
        if r <= 0:
            return True
        cx, cy = min(max(x, x0 + r), x1 - r), min(max(y, y0 + r), y1 - r)
        return math.hypot(x - cx, y - cy) <= r
    return f, (x0, y0, x1, y1)


def P_line(pts, w):
    h = w / 2.0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return ((lambda x, y: any(_seg_dist(x, y, pts[i], pts[i + 1]) <= h for i in range(len(pts) - 1))),
            (min(xs) - h, min(ys) - h, max(xs) + h, max(ys) + h))


def P_circle(cx, cy, r):
    return (lambda x, y: math.hypot(x - cx, y - cy) <= r), (cx - r, cy - r, cx + r, cy + r)


def P_ring(cx, cy, r, w, a0=0.0, a1=360.0):
    """Дуга от угла a0 до a1 (градусы, против часовой на экране = от оси X вверх)."""
    h = w / 2.0
    span = (a1 - a0) % 360.0 or 360.0

    def f(x, y):
        d = math.hypot(x - cx, y - cy)
        if abs(d - r) > h:
            return False
        if span >= 360.0:
            return True
        ang = (a0 - math.degrees(math.atan2(-(y - cy), x - cx))) % 360.0
        return ang <= span
    return f, (cx - r - h, cy - r - h, cx + r + h, cy + r + h)


def _arc_end(cx, cy, r, ang):
    a = math.radians(ang)
    return cx + r * math.cos(a), cy - r * math.sin(a)


def _sine_pts(x0, x1, cy, amp, periods, n=40):
    return [(x0 + (x1 - x0) * i / n, cy - amp * math.sin(2 * math.pi * periods * i / n)) for i in range(n + 1)]


def _arrow(tip, tail, w=2.2, head=5.0, color=ICON_DARK):
    """Стрелка: линия + треугольная головка."""
    dx, dy = tip[0] - tail[0], tip[1] - tail[1]
    L = math.hypot(dx, dy) or 1.0
    ux, uy = dx / L, dy / L
    bx, by = tip[0] - ux * head, tip[1] - uy * head
    nx, ny = -uy, ux
    return [(P_line([tail, (bx, by)], w), color),
            (P_poly(tip, (bx + nx * head * 0.62, by + ny * head * 0.62), (bx - nx * head * 0.62, by - ny * head * 0.62)), color)]


def _graph_glyph():
    """Пиктограмма ветвления: один вход, две ветви, снова вместе."""
    return [(P_line([(2, 9), (7, 9)], 1.8), ICON_DARK), (P_line([(7, 9), (11, 4.5), (17, 4.5)], 1.8), ICON_DARK),
            (P_line([(7, 9), (11, 13.5), (17, 13.5)], 1.8), ICON_DARK), (P_line([(17, 4.5), (20.5, 9), (17, 13.5)], 1.8), ICON_DARK),
            (P_circle(2.6, 9, 1.8), ICON_DARK), (P_circle(21, 9, 1.8), ICON_DARK)]


def _doc(color_edge=ICON_DARK):
    return [(P_poly((5, 2), (14, 2), (19, 7), (19, 22), (5, 22)), color_edge),
            (P_poly((6.6, 3.6), (13, 3.6), (17.4, 8), (17.4, 20.4), (6.6, 20.4)), ICON_WHITE),
            (P_poly((13, 3.6), (13, 8), (17.4, 8)), ICON_LIGHT)]


def _star(cx, cy, ro, ri, n=5):
    pts = []
    for k in range(2 * n):
        r, a = (ro if k % 2 == 0 else ri), -math.pi / 2 + k * math.pi / n
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _icon_defs():
    return {
        'star': [(P_poly(*_star(12, 13.2, 10.8, 4.6)), ICON_AMBER)],
        'presets': [(P_rect(4, 2.5, 20, 21.5, 1.8), ICON_DARK), (P_rect(5.8, 4.3, 18.2, 19.7, 0.6), ICON_WHITE),
                    (P_line([(7.5, 7.5), (11, 7.5)], 1.3), ICON_GRAY), (P_line([(7.5, 12.8), (16.5, 12.8)], 1.3), ICON_GRAY),
                    (P_line([(7.5, 16.6), (16.5, 16.6)], 1.3), ICON_GRAY),
                    (P_poly((13, 2.5), (18, 2.5), (18, 11), (15.5, 9), (13, 11)), ICON_RED)],
        'play': [(P_poly((7, 4), (7, 20), (20, 12)), ICON_GREEN)],
        'mic': [(P_rect(9, 2.5, 15, 13.5, 3.0), ICON_RED), (P_line([(5.8, 10), (5.8, 12), (8.2, 15.4), (12, 16.8), (15.8, 15.4), (18.2, 12), (18.2, 10)], 1.7), ICON_DARK),
                (P_line([(12, 16.8), (12, 21)], 1.7), ICON_DARK), (P_line([(8.5, 21), (15.5, 21)], 1.7), ICON_DARK)],
        'stop': [(P_rect(5, 5, 19, 19, 2.5), ICON_RED)],
        'open': [(P_poly((2, 6), (9.5, 6), (11.5, 8.5), (22, 8.5), (22, 20), (2, 20)), ICON_AMBER),
                 (P_poly((2, 11), (24, 11), (21, 20), (2, 20)), '#f7c04a')],
        'wave': [(P_line([(2, 12), (22, 12)], 1.0), '#b8c4d0'), (P_line(_sine_pts(2.5, 21.5, 12, 6.5, 1.5), 2.4), ICON_BLUE)],
        'save': [(P_rect(3, 3, 21, 21, 2.0), '#2e6fb5'), (P_rect(7, 3, 17, 9.5), ICON_LIGHT), (P_rect(13.5, 4.3, 15.5, 8.2), '#2e6fb5'),
                 (P_rect(6, 13, 18, 21), ICON_WHITE), (P_line([(8, 16), (16, 16)], 1.0), '#9aa5b1'), (P_line([(8, 18.6), (16, 18.6)], 1.0), '#9aa5b1')],
        'refresh': [(P_ring(12, 12, 7.5, 2.6, 40, 320), ICON_BLUE),
                    (P_poly((19.5, 3.0), (20.5, 11.2), (12.5, 8.2)), ICON_BLUE)],
        'help': [(P_circle(12, 12, 10.6), ICON_BLUE), (P_ring(12, 9.4, 3.9, 2.3, 180, 70), ICON_WHITE),
                 (P_line([(14.9, 12.3), (12, 14.4), (12, 15.8)], 2.3), ICON_WHITE), (P_circle(12, 19.1, 1.45), ICON_WHITE)],
        'settings': [(P_ring(12, 12, 5.6, 3.2), ICON_DARK)] + [
            (P_line([(12 + 7.4 * math.cos(a * math.pi / 4), 12 + 7.4 * math.sin(a * math.pi / 4)),
                     (12 + 10.2 * math.cos(a * math.pi / 4), 12 + 10.2 * math.sin(a * math.pi / 4))], 3.4), ICON_DARK)
            for a in range(8)],
        'reset': [(P_ring(12, 12, 7.5, 2.6, 220, 500), ICON_ORANGE),
                  (P_poly((4.5, 3.0), (3.5, 11.2), (11.5, 8.2)), ICON_ORANGE)],
        'copy': [(P_rect(8.5, 2.5, 21, 16.5, 1.8), ICON_DARK), (P_rect(10.1, 4.1, 19.4, 14.9, 0.8), ICON_WHITE),
                 (P_rect(3, 7.5, 15.5, 21.5, 1.8), ICON_DARK), (P_rect(4.6, 9.1, 13.9, 19.9, 0.8), ICON_LIGHT),
                 (P_line([(6.5, 12.5), (12, 12.5)], 1.1), ICON_GRAY), (P_line([(6.5, 15.5), (12, 15.5)], 1.1), ICON_GRAY)],
        'terminal': [(P_rect(2, 4, 22, 20, 2.5), '#263238'), (P_line([(6, 8.5), (10.5, 12), (6, 15.5)], 2.0), '#69db7c'),
                     (P_line([(12.5, 16), (18, 16)], 2.0), '#69db7c')],
        'log': _doc() + [(P_line([(8, 10.5), (16, 10.5)], 1.3), ICON_GRAY), (P_line([(8, 13.5), (16, 13.5)], 1.3), ICON_GRAY),
                         (P_line([(8, 16.5), (13, 16.5)], 1.3), ICON_GRAY), (P_circle(17.5, 18.5, 3.4), ICON_ORANGE),
                         (P_line([(17.5, 16.6), (17.5, 18.9)], 1.4), ICON_WHITE), (P_circle(17.5, 20.5, 0.8), ICON_WHITE)],
        'graph_save': _graph_glyph() + _arrow((22, 20.5), (13, 20.5), 1.8, 4.2, ICON_BLUE),
        'graph_load': _graph_glyph() + _arrow((13, 20.5), (22, 20.5), 1.8, 4.2, ICON_GREEN),
        'save_chain': _doc() + _arrow((12, 20.5), (12, 9.5), 2.4, 5.5, ICON_BLUE),
        'load_chain': _doc() + _arrow((12, 9.5), (12, 20), 2.4, 5.5, ICON_GREEN),
        'add': [(P_circle(12, 12, 10), ICON_GREEN), (P_line([(12, 6.5), (12, 17.5)], 2.6), ICON_WHITE),
                (P_line([(6.5, 12), (17.5, 12)], 2.6), ICON_WHITE)],
        'replace': _arrow((21, 8), (4, 8), 2.2, 5.0, ICON_BLUE) + _arrow((3, 16.5), (20, 16.5), 2.2, 5.0, ICON_ORANGE),
        'append': [(P_line([(3, 5.5), (17, 5.5)], 2.2), ICON_GRAY), (P_line([(3, 10.5), (17, 10.5)], 2.2), ICON_GRAY),
                   (P_circle(16.5, 17, 6.2), ICON_GREEN), (P_line([(16.5, 13.7), (16.5, 20.3)], 2.0), ICON_WHITE),
                   (P_line([(13.2, 17), (19.8, 17)], 2.0), ICON_WHITE)],
        'denoise': [(P_line([(2, 12), (4, 6), (6, 18), (8, 7), (10, 17), (12, 9.5), (13.5, 12)], 1.6), ICON_GRAY),
                    (P_line([(13.5, 12), (22, 12)], 2.4), ICON_BLUE)],
        'limiter': [(P_line([(2, 6.5), (22, 6.5)], 1.6), ICON_RED),
                    (P_line([(2.5 + 19 * i / 40, max(6.5, 15 - 12 * math.sin(2 * math.pi * 1.5 * i / 40))) for i in range(41)], 2.2), ICON_BLUE)],
        'loudnorm': [(P_rect(3, 9, 7, 20, 0.8), ICON_GREEN), (P_rect(10, 9, 14, 20, 0.8), ICON_GREEN), (P_rect(17, 9, 21, 20, 0.8), ICON_GREEN),
                     (P_line([(2, 7), (22, 7)], 1.4), ICON_ORANGE)],
        'up': _arrow((12, 3), (12, 20), 3.0, 8.0, ICON_DARK),
        'down': _arrow((12, 21), (12, 4), 3.0, 8.0, ICON_DARK),
        'toggle': [(P_ring(12, 13.2, 7.2, 2.6, 125, 415), ICON_DARK), (P_line([(12, 3), (12, 12)], 2.8), ICON_DARK)],
        'delete': [(P_line([(5, 5), (19, 19)], 3.0), ICON_RED), (P_line([(19, 5), (5, 19)], 3.0), ICON_RED)],
        'clear': [(P_rect(5, 7.5, 19, 21.5, 1.6), ICON_DARK), (P_rect(3, 4.5, 21, 7), ICON_DARK), (P_rect(9, 2, 15, 4.6), ICON_DARK),
                  (P_line([(9, 11), (9, 18)], 1.5), ICON_WHITE), (P_line([(12, 11), (12, 18)], 1.5), ICON_WHITE),
                  (P_line([(15, 11), (15, 18)], 1.5), ICON_WHITE)],
    }


def icon_png(name, size, defs=None, ss=3, scalable=False):
    """PNG (байты, RGBA) значка name размера size×size пикселей. Сначала смотрится файл icons/<name>.png: если его размер подходит
    (или scalable=True — вызывающий сам промасштабирует), берётся он, так что любой значок можно заменить своим файлом. Нет файла —
    значок рисуется, и файл создаётся."""
    path = os.path.join(ICONS_DIR, name + '.png') if defs is None else None
    if path:
        try:
            with open(path, 'rb') as f:
                data = f.read()
            if data[:8] == b'\x89PNG\r\n\x1a\n' and (struct.unpack('>I', data[16:20])[0] == size or scalable):
                return data
            have = True
        except OSError:
            have = False
        png = _render_icon_png(name, size, defs, ss)
        if not have:
            try:
                with open(path, 'wb') as f:
                    f.write(png)
            except OSError:
                pass
        return png
    return _render_icon_png(name, size, defs, ss)


def _render_icon_png(name, size, defs=None, ss=3):
    shapes = (defs or _icon_defs())[name]
    k = size / 24.0
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            r = g = b = a = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    x = (px + (sx + 0.5) / ss) / k
                    y = (py + (sy + 0.5) / ss) / k
                    for (fn, bb), col in reversed(shapes):          # сверху вниз: берём самый верхний слой
                        if bb[0] <= x <= bb[2] and bb[1] <= y <= bb[3] and fn(x, y):
                            cr, cg, cb = _hex(col)
                            r, g, b, a = r + cr, g + cg, b + cb, a + 1
                            break
            n = float(ss * ss)
            if a:
                row += bytes((int(round(r / a)), int(round(g / a)), int(round(b / a)), int(round(255 * a / n))))
            else:
                row += b'\x00\x00\x00\x00'
        rows.append(bytes(row))
    raw = b''.join(b'\x00' + r for r in rows)

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


_ICON_CACHE = {}


def icon_image(name):
    """tk.PhotoImage со значком или None (если Tk не умеет PNG — тогда на кнопке останется текст)."""
    if name in _ICON_CACHE:
        return _ICON_CACHE[name]
    try:
        size = max(16, fs(13))
        img = tk.PhotoImage(data=base64.b64encode(icon_png(name, size)).decode('ascii'))
    except Exception:       # noqa: BLE001
        img = None
    _ICON_CACHE[name] = img
    return img


# ----------------------------------------------------------------------------
# Журнал сообщений. Окна журнала в главном окне нет: вместо него кнопка, цвет которой показывает важность ПОСЛЕДНЕГО сообщения
# (зелёный — всё нормально, жёлтый — обратить внимание, красный — ошибка); по нажатию открывается окно журнала.
LOG_BG = {'ok': '#9be09b', 'warn': '#f5dc6e', 'err': '#f5a5a5'}         # фон кнопки журнала по важности
LOG_EDGE = {'ok': '#2fb344', 'warn': '#f0b400', 'err': '#e03131'}          # ободок кнопки журнала по важности
PLAY_EDGE = '#38e060'                                                      # светящийся ободок кнопки «Играть» во время воспроизведения
LOG_WARN_COLOR = '#a66a00'                                                # цвет строк «обратить внимание» в окне журнала


class LogBook:
    """Список сообщений (время, важность, текст). Чистая логика, без Tk/Qt: общая для обеих версий интерфейса."""

    def __init__(self):
        self.items = []

    @staticmethod
    def classify(text, info=False, level=None):
        if level in LOG_BG:
            return level
        if info:
            return 'ok'
        return 'warn' if str(text).lstrip().startswith('\u26a0') else 'err'

    def add(self, text, info=False, level=None):
        it = (time.strftime('%H:%M:%S'), self.classify(text, info, level), str(text))
        self.items.append(it)
        del self.items[:-2000]                  # не растём бесконечно
        return it

    def clear(self):
        self.items = []

    def last_level(self):
        return self.items[-1][1] if self.items else 'ok'

    def as_text(self):
        return '\n'.join('[%s] %s' % (t, x.replace('\n', '\n           ')) for t, _l, x in self.items) + ('\n' if self.items else '')

    def tip(self):
        """Подсказка кнопки журнала: состояние и последнее сообщение."""
        lvl = self.last_level()
        head = tr('log.state_' + lvl)
        if not self.items:
            return head + '\n' + tr('log.btn_tip')
        last = self.items[-1][2].strip().split('\n')[0]
        return '%s\n%s\n%s' % (head, last if len(last) <= 160 else last[:157] + '...', tr('log.btn_tip'))


class Tooltip:
    """Всплывающая подсказка у виджета: появляется через ~0,4 с после наведения."""

    def __init__(self, widget, text, delay=400):
        self.w, self.text, self.delay, self.tw, self._id = widget, text, delay, None, None
        widget.bind('<Enter>', self._enter, add='+')
        widget.bind('<Leave>', self._hide, add='+')
        widget.bind('<ButtonPress>', self._hide, add='+')
        widget.bind('<Destroy>', self._hide, add='+')

    def _enter(self, _e=None):
        self._cancel()
        self._id = self.w.after(self.delay, self._show)

    def _cancel(self):
        if self._id:
            try:
                self.w.after_cancel(self._id)
            except Exception:       # noqa: BLE001
                pass
            self._id = None

    def _show(self):
        self._id = None
        if self.tw is not None:
            return
        try:
            x = self.w.winfo_rootx() + 4
            y = self.w.winfo_rooty() + self.w.winfo_height() + 6
            self.tw = tk.Toplevel(self.w)
            self.tw.wm_overrideredirect(True)
            self.tw.wm_geometry('+%d+%d' % (x, y))
            tk.Label(self.tw, text=self.text, justify='left', background=CFG['tooltip_background'], foreground=CFG['tooltip_color'],
                     relief='solid', borderwidth=1, padx=6, pady=3, wraplength=fs(320),
                     font=ui_font(CFG['tooltip_size'])).pack()
            try:
                self.tw.attributes('-topmost', True)
            except Exception:       # noqa: BLE001
                pass
        except Exception:       # noqa: BLE001
            self.tw = None

    def _hide(self, _e=None):
        self._cancel()
        if self.tw is not None:
            try:
                self.tw.destroy()
            except Exception:       # noqa: BLE001
                pass
            self.tw = None


def icon_button(parent, icon, tip, command, fallback='', **kw):
    """Кнопка-пиктограмма с подсказкой; без значка (старый Tk) — обычная кнопка с текстом fallback."""
    img = icon_image(icon)
    if img is not None:
        b = ttk.Button(parent, image=img, command=command, **kw)
        b.image = img
    else:
        b = ttk.Button(parent, text=fallback or tip, command=command, **kw)
    b.tooltip = Tooltip(b, tip)
    return b



class SignalWindow:
    """Плавающее окно «виртуальный сигнал»: что цепочка делает с тестовым шумом/тоном (без звука)."""

    def __init__(self, app):
        self.app = app
        self.alive = True
        self.gen = 0
        self.res = None
        self.cache = {}
        self._after = None
        self.q = queue.Queue()          # свои очереди и опрос: окно не зависит от главного цикла _poll
        self.n_req = self.n_done = 0
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('init__.1'))
        self.top.geometry('%dx%d' % (fs(520), fs(340)))
        self.top.minsize(fs(300), fs(200))
        self.top.protocol('WM_DELETE_WINDOW', self.close)
        bar = ttk.Frame(self.top, padding=(6, 4))
        bar.pack(fill='x')
        self.mode = tk.StringVar(value=tr(VS_MODES[0][1]))
        cmb = ttk.Combobox(bar, textvariable=self.mode, values=[tr(m[1]) for m in VS_MODES], state='readonly', width=26)
        cmb.pack(side='left')
        cmb.bind('<<ComboboxSelected>>', lambda _e: self._on_mode())
        icon_button(bar, 'refresh', tr('init__.2'), lambda: self.request(0), tr('init__.3')).pack(side='left', padx=6)
        self.topmost = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text=tr('init__.4'), variable=self.topmost, command=self._apply_topmost).pack(side='left')
        # цветовая гамма спектрограммы и «водопада»: D (по умолчанию) R G B BW; включённая кнопка подсвечена ободком своего цвета
        set_heat(CFG['heat_scheme'], CFG['heat_brightness'], CFG['heat_haze'])     # гамма, яркость и дымка прошлого раза (из файла настроек)
        self.heat_bg = ttk.Style().lookup('TFrame', 'background') or self.top.cget('background')
        self.heat_edges, self.heat_btns = {}, []
        for n, k in enumerate(HEAT_ORDER):
            edge = tk.Frame(bar, background=self.heat_bg, padx=2, pady=2, highlightthickness=1, highlightbackground=self.heat_bg)
            edge.pack(side='left', padx=(10, 0) if n == 0 else 0)
            hb = ttk.Button(edge, text=k, width=3 if len(k) > 1 else 2, command=lambda k=k: self._set_heat(k))
            hb.pack()
            hb.tooltip = Tooltip(hb, tr('vsw.heat_' + k))
            self.heat_edges[k] = edge
            self.heat_btns.append(hb)
        self._heat_sync()
        bar4 = ttk.Frame(self.top, padding=(6, 0))            # яркость спектрограммы: ползунок и «Дымка»
        bar4.pack(fill='x')
        self.bright_title = ttk.Label(bar4, text=tr('vsw.bright'))
        self.bright_title.pack(side='left')
        self.bright = tk.DoubleVar(value=HEAT_BRIGHT)
        self.bright_lbl = ttk.Label(bar4, text='%d%%' % HEAT_BRIGHT, width=5)
        self._heat_after = None
        self.bright_sc = sc = ttk.Scale(bar4, from_=20, to=100, orient='horizontal', variable=self.bright, length=fs(150), command=self._on_bright)
        sc.pack(side='left', padx=6)
        sc.tooltip = Tooltip(sc, tr('vsw.bright_tip'))
        self.bright_lbl.pack(side='left')
        self.haze = tk.BooleanVar(value=bool(HEAT_HAZE))
        self.haze_cb = hz = ttk.Checkbutton(bar4, text=tr('vsw.haze'), variable=self.haze, command=self._heat_apply)
        hz.pack(side='left', padx=(10, 0))
        hz.tooltip = Tooltip(hz, tr('vsw.haze_tip'))
        bar2 = ttk.Frame(self.top, padding=(6, 0))
        bar2.pack(fill='x')
        ttk.Label(bar2, text=tr('init__.5')).pack(side='left')
        self.freq = tk.StringVar(value='1000')
        self.freq_entry = ttk.Entry(bar2, width=6, textvariable=self.freq)
        self.freq_entry.pack(side='left', padx=(2, 8))
        ttk.Label(bar2, text=tr('init__.6')).pack(side='left')
        self.level = tk.StringVar(value='-12')
        ttk.Entry(bar2, width=5, textvariable=self.level).pack(side='left', padx=(2, 8))
        bar3 = ttk.Frame(self.top, padding=(6, 2))             # третья строка: цвет шума и его распределение
        bar3.pack(fill='x')
        ttk.Label(bar3, text=tr('vsw.color')).pack(side='left')
        self.color = tk.StringVar(value=tr('noise.white'))
        self.color_cmb = ttk.Combobox(bar3, textvariable=self.color, values=[tr('noise.' + c) for c in NOISE_COLORS],
                                      state='readonly', width=14)
        self.color_cmb.pack(side='left', padx=(2, 8))
        self.color_cmb.bind('<<ComboboxSelected>>', lambda _e: self.request(50))
        self.gauss = tk.BooleanVar(value=False)
        self.gauss_edge = tk.Frame(bar3, background=self.heat_bg, padx=2, pady=2)     # обычная кнопка; «включено» — подсвеченный ободок
        self.gauss_edge.pack(side='left')
        self.gauss_btn = ttk.Button(self.gauss_edge, text=tr('vsw.gauss'), command=self._toggle_gauss)
        self.gauss_btn.pack()
        self.gauss_btn.tooltip = Tooltip(self.gauss_btn, tr('vsw.gauss_tip'))
        ttk.Label(bar3, text=tr('vsw.src')).pack(side='left', padx=(10, 0))
        self.src = tk.StringVar(value=tr('vs2.src_noise_n'))
        self.src_cmb = ttk.Combobox(bar3, textvariable=self.src, values=[tr('vs2.src_noise_n'), tr('vs2.src_sweep_n')],
                                    state='readonly', width=16)
        self.src_cmb.pack(side='left', padx=(2, 0))
        self.src_cmb.bind('<<ComboboxSelected>>', lambda _e: self.request(50))
        self.scope = tk.StringVar(value='chain')
        ttk.Radiobutton(bar2, text=tr('init__.7'), variable=self.scope, value='chain', command=self.request).pack(side='left')
        ttk.Radiobutton(bar2, text=tr('init__.8'), variable=self.scope, value='sel',
                        command=self.request).pack(side='left', padx=(6, 0))
        for v in (self.freq, self.level):
            v.trace_add('write', lambda *_: self.request(700))
        self.canvas = tk.Canvas(self.top, bg=VS_BG, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True, padx=4, pady=(4, 0))
        self.canvas.bind('<Configure>', lambda _e: self.redraw())
        self.note = tk.StringVar(value='')
        self.note_lbl = ttk.Label(self.top, textvariable=self.note, wraplength=fs(500), anchor='w', justify='left')
        self.note_lbl.pack(fill='x', padx=8, pady=(2, 0))
        self.status = tk.StringVar(value='')
        ttk.Label(self.top, textvariable=self.status, foreground=HINT_COLOR, anchor='w',
                  font=ui_font(6)).pack(fill='x', padx=8, pady=(0, 4))
        self.top.bind('<Configure>', lambda e: self.note_lbl.configure(wraplength=max(100, getattr(e, 'width', 600) - 20)), add='+')
        self._apply_topmost()
        self._tick()
        self._on_mode()

    def _tick(self):
        """Забирает готовые результаты из очереди окна (в основном потоке Tk)."""
        if not self.alive:
            return
        try:
            while True:
                try:
                    item = self.q.get_nowait()
                except queue.Empty:
                    break
                self.on_result(*item)
        except Exception as e:      # noqa: BLE001
            import traceback
            self.status.set(tr('tick.1') % e)
            try:
                self.app.log(tr('tick.2') % (e, traceback.format_exc()))
            except Exception:       # noqa: BLE001
                pass
        finally:
            if self.alive:
                self.top.after(100, self._tick)

    # -- управление
    def _apply_topmost(self):
        try:
            self.top.attributes('-topmost', bool(self.topmost.get()))
        except Exception:       # noqa: BLE001 — не все оконные менеджеры это умеют
            pass

    def mode_key(self):
        label = self.mode.get()
        return next((k for k, t in VS_MODES if tr(t) == label), VS_MODES[0][0])

    def color_key(self):
        label = self.color.get()
        return next((c for c in NOISE_COLORS if tr('noise.' + c) == label), 'white')

    def src_key(self):
        return 'sweep' if self.src.get() == tr('vs2.src_sweep_n') else 'noise'

    def _heat_sync(self):
        for k, edge in self.heat_edges.items():
            on = HEAT_NOW == k
            edge.configure(background=HEAT_EDGE[k] if on else self.heat_bg,
                           highlightbackground=('#555555' if k == 'BW' else HEAT_EDGE[k]) if on else self.heat_bg)

    def _set_heat(self, key):
        """Выбор цветовой гаммы: нажатие на уже включённую кнопку ничего не делает, остальные выключаются."""
        if key == HEAT_NOW:
            return
        set_heat(key)
        self._heat_sync()
        self.redraw()
        CFG['heat_scheme'] = key
        self._heat_save()

    def _on_bright(self, _v=None):
        self.bright_lbl.configure(text='%d%%' % int(round(self.bright.get())))
        if self._heat_after:
            self.top.after_cancel(self._heat_after)
        self._heat_after = self.top.after(80, self._heat_apply)          # не перерисовывать на каждый пиксель движения ползунка

    def _heat_apply(self):
        self._heat_after = None
        b = int(round(self.bright.get()))
        set_heat(bright=b, haze=self.haze.get())
        self.redraw()
        CFG['heat_brightness'], CFG['heat_haze'] = b, 1 if self.haze.get() else 0
        self._heat_save()

    def _heat_save(self):
        try:
            save_settings()
        except OSError as e:
            self.app.log(tr('lang.save_failed') % e)

    def _toggle_gauss(self):
        self.gauss.set(not self.gauss.get())
        self._gauss_sync()
        self.request(50)

    def _gauss_sync(self):
        self.gauss_edge.configure(background=GAUSS_EDGE if self.gauss.get() else self.heat_bg)

    def _on_mode(self):
        try:
            spec = 'normal' if self.mode_key() in VS_SPEC_MODES else 'disabled'     # палитра и яркость нужны только графикам спектра во времени
            for hb in self.heat_btns:
                hb.configure(state=spec)
            self.bright_sc.configure(state=spec)
            self.haze_cb.configure(state=spec)
            self.bright_lbl.configure(state=spec)
            self.bright_title.configure(state=spec)
            self.freq_entry.configure(state='normal' if self.mode_key() in VS_NEED_FREQ else 'disabled')
            st = 'readonly' if self.mode_key() in VS_NEED_NOISE else 'disabled'
            self.color_cmb.configure(state=st)
            self.gauss_btn.configure(state='normal' if st == 'readonly' else 'disabled')
            self._gauss_sync()
            self.src_cmb.configure(state='readonly' if self.mode_key() in VS_SPEC_MODES else 'disabled')
        except Exception:       # noqa: BLE001
            pass
        self.request(50)

    def close(self):
        self.alive = False
        if self._after:
            try:
                self.app.root.after_cancel(self._after)
            except Exception:       # noqa: BLE001
                pass
        try:
            self.top.destroy()
        except Exception:       # noqa: BLE001
            pass

    def chain(self):
        app = self.app
        if self.scope.get() == 'sel':
            i = app.selected_index()
            if i is not None and i < len(app.chain):
                return fmt_filter(app.chain[i])
        return app.chain_string()

    def request(self, delay=450):
        """Пересчитать (с задержкой, чтобы не считать на каждое движение ползунка)."""
        if not self.alive:
            return
        if self._after:
            try:
                self.app.root.after_cancel(self._after)
            except Exception:       # noqa: BLE001
                pass
        self._after = self.app.root.after(delay, self._run)

    def _run(self):
        self._after = None
        if not self.alive or not self.app.ff:
            return
        mode = self.mode_key()
        freq = to_number(self.freq.get())
        level = to_number(self.level.get())
        freq = min(20000.0, max(20.0, freq)) if freq else 1000.0
        level = min(0.0, max(-80.0, level)) if level is not None else -12.0
        self.gen += 1
        self.n_req += 1
        self.status.set(tr('run.1') % self.n_req)
        threading.Thread(target=self._work, args=(self.gen, mode, freq, level, self.chain(), self.color_key(), bool(self.gauss.get()), self.src_key()),
                         daemon=True).start()

    def _work(self, gen, mode, freq, level, chain, color='white', gauss=False, src='noise'):
        t0 = time.time()
        try:
            res = vs_compute(self.app.ff, mode, freq, level, chain, self.cache, color, gauss, src)
        except BaseException as e:      # noqa: BLE001
            res = {'error': tr('vs_work.1') % (type(e).__name__, e)}
        self.q.put((gen, res, chain, time.time() - t0))

    def on_result(self, gen, res, chain, dt):
        if gen != self.gen or not self.alive:
            return          # пришёл устаревший результат
        self.res = res
        self.n_done += 1
        self.redraw()
        text, warn = vs_notes(res)
        self.note.set(text)
        try:
            self.note_lbl.configure(foreground=VS_WARN if warn else (TEXT_COLOR or ''))
        except Exception:       # noqa: BLE001
            pass
        shown = chain if len(chain) <= 140 else chain[:137] + '…'
        self.status.set(tr('on_result.1') % (self.n_done, dt, shown or tr('on_result.2')))

    # -- рисование
    def redraw(self):
        if not self.alive or self.res is None:
            return
        try:
            w, h = int(self.canvas.winfo_width()), int(self.canvas.winfo_height())
        except (TypeError, ValueError):
            return
        if w < 80 or h < 60:
            return
        draw_prims(self.canvas, vs_prims(self.res, w, h, max(9, fs(CFG['graph_font_size']))))


def draw_prims(canvas, prims):
    """Примитивы (см. vs_prims) -> холст tkinter."""
    canvas.delete('all')
    keep = canvas._images = []          # PhotoImage надо держать, иначе Tk их выбросит
    for p in prims:
        if p[0] == 'rect':
            _, x0, y0, x1, y1, fill, outline = p
            canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline)
        elif p[0] == 'image':
            _, x0, y0, x1, y1, png = p
            try:
                img = tk.PhotoImage(data=base64.b64encode(png).decode('ascii'))
                keep.append(img)
                canvas.create_image(int(x0), int(y0), image=img, anchor='nw')
            except Exception:       # noqa: BLE001 — Tk без PNG: серая заливка
                canvas.create_rectangle(x0, y0, x1, y1, fill='#444444', outline='')
        elif p[0] == 'poly':
            _, pts, fill, outline, width = p
            canvas.create_polygon(*pts, fill=fill, outline=outline, width=width)
        elif p[0] == 'line':
            _, pts, color, width, dash = p
            canvas.create_line(*pts, fill=color, width=width, joinstyle='round')
        else:
            _, x, y, text, color, anchor, size, bold = p
            canvas.create_text(x, y, text=text, fill=color, anchor=anchor,
                               font=(GRAPH_FAMILY, -int(round(size)), 'bold' if bold else 'normal'))


SETTINGS_FIELDS = [
    ('settings.g.ui', [('scale', 'float'), ('font_family', 'font'), ('font_size', 'num'), ('text_color', 'color'),
                       ('param_name_size', 'num'), ('param_name_color', 'color'), ('heading_size', 'num'),
                       ('title_size', 'num'), ('hint_size', 'num'), ('hint_color', 'color'), ('status_color', 'color'),
                       ('error_color', 'color'), ('info_color', 'color'), ('tooltip_size', 'num'),
                       ('tooltip_background', 'color'), ('tooltip_color', 'color'), ('selected_color', 'color'),
                       ('slider_color', 'color'), ('slider_trough_color', 'color'), ('mic_seconds', 'num')]),
    ('settings.g.graph', [('graph_font_family', 'font'), ('graph_font_size', 'num'), ('graph_text_color', 'color'),
                          ('graph_background', 'color'), ('graph_grid_color', 'color'), ('graph_axis_color', 'color'),
                          ('graph_input_color', 'color'), ('graph_output_color', 'color'), ('graph_warn_color', 'color'),
                          ('graph_input_width', 'float'), ('graph_output_width', 'float'), ('graph_grid_width', 'float'),
                          ('heat_haze_strength', 'num')]),
]


class SettingsDialog:
    """Окно настроек: шрифты, цвета, толщина линий. «Применить» — записывает файл настроек и перезапускает программу."""

    def __init__(self, app):
        self.app = app
        self.vars, self.swatches = {}, {}
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('settings.title'))
        self.top.geometry('%dx%d' % (min(fs(560), app.root.winfo_screenwidth() - 40),
                                     min(fs(620), app.root.winfo_screenheight() - 80)))
        self.top.transient(app.root)
        nb = ttk.Notebook(self.top)
        nb.pack(fill='both', expand=True, padx=6, pady=6)
        try:
            families = sorted(set(tkfont.families()))
        except Exception:       # noqa: BLE001
            families = []
        for gkey, fields in SETTINGS_FIELDS:
            sf = ScrollFrame(nb)
            nb.add(sf.outer, text=tr(gkey))
            sf.inner.columnconfigure(0, weight=1)
            for r, (key, kind) in enumerate(fields):
                ttk.Label(sf.inner, text=tr('set.' + key), anchor='w').grid(row=r, column=0, sticky='w', padx=(8, 6), pady=2)
                var = tk.StringVar(value=str(CFG.get(key, DEFAULT_SETTINGS[key])))
                self.vars[key] = var
                if kind == 'font':
                    w = ttk.Combobox(sf.inner, textvariable=var, values=[''] + families, width=22)
                else:
                    w = ttk.Entry(sf.inner, textvariable=var, width=10 if kind != 'color' else 11)
                w.grid(row=r, column=1, sticky='e', pady=2)
                if kind == 'color':
                    sw = tk.Label(sf.inner, width=3, relief='solid', borderwidth=1)
                    sw.grid(row=r, column=2, padx=4, pady=2)
                    self.swatches[key] = sw
                    var.trace_add('write', lambda *_a, k=key: self._paint(k))
                    self._paint(key)
                    b = ttk.Button(sf.inner, text=tr('settings.pick_short'), command=lambda k=key: self._pick(k))
                    b.grid(row=r, column=3, padx=(0, 8), pady=2)
        ttk.Label(self.top, text=tr('settings.hint'), wraplength=fs(520), foreground=HINT_COLOR,
                  justify='left').pack(fill='x', padx=10)
        self.msg = tk.StringVar(value='')
        ttk.Label(self.top, textvariable=self.msg, foreground=ERROR_COLOR).pack(fill='x', padx=10)
        bar = ttk.Frame(self.top, padding=8)
        bar.pack(fill='x')
        ttk.Button(bar, text=tr('settings.apply'), command=self.apply).pack(side='left')
        ttk.Button(bar, text=tr('settings.reset'), command=self.reset).pack(side='left', padx=8)
        ttk.Button(bar, text=tr('settings.cancel'), command=self.top.destroy).pack(side='right')
        self.top.bind('<Escape>', lambda _e: self.top.destroy())

    def _paint(self, key):
        v = self.vars[key].get().strip()
        try:
            c = v or {'graph_background': VS_BG, 'graph_grid_color': VS_GRID, 'graph_axis_color': VS_AXIS,
                      'graph_text_color': VS_TEXT}.get(key) or self.top.cget('background')
            self.swatches[key].configure(background=c)
        except Exception:       # noqa: BLE001 — неверное имя цвета: образец не меняется
            pass

    def _pick(self, key):
        try:
            from tkinter import colorchooser
            cur = self.vars[key].get().strip() or None
            rgb, hx = colorchooser.askcolor(color=cur, parent=self.top, title=tr('set.' + key))
        except Exception:       # noqa: BLE001
            return
        if hx:
            self.vars[key].set(str(hx))

    def reset(self):
        for k, v in self.vars.items():
            v.set(str(DEFAULT_SETTINGS[k]))

    def apply(self):
        cfg = dict(CFG)
        for k, v in self.vars.items():
            try:
                cfg[k] = coerce_setting(k, v.get())
            except (TypeError, ValueError):
                self.msg.set(tr('settings.bad') % ('%s = %s' % (tr('set.' + k), v.get())))
                return
        if float(cfg['scale']) < 0.5:
            self.msg.set(tr('settings.bad') % ('%s = %s' % (tr('set.scale'), cfg['scale'])))
            return
        self.app.save_and_restart(cfg)


# ----------------------------------------------------------------------------
# Пресеты. Пресет = цепочка + алиас (обязателен) + описание (необязателен). У каждого пресета ровно одно место:
# банк (без номера), одна из 4 кнопок патронташа (A–D) или одна из 12 ячеек избранного. В одном месте — один пресет.
BELT_SIZE, FAV_SIZE, FAV_COLS = 4, 12, 4
BELT_LETTERS = 'ABCD'
BELT_ON_BG, REC_BG = '#9be09b', '#f5b5b5'       # фон включённой кнопки патронташа и кнопки записи
# Банк: 10 страниц (категорий) по 12 пресетов (2 ряда по 6). Номер страницы хранится в slot пресета с kind == 'bank'.
BANK_PAGES, PAGE_COLS, PAGE_CAP = 16, 6, 12
# Пресеты шаблонов (режим «Шаблон»): своё избранное (10 ячеек, 2 ряда по 5) и свой банк (6 страниц по 10 пресетов, 2 ряда по 5).
TPL_PAGES, TPL_PAGE_COLS, TPL_CAP, TPL_FAV_SIZE, TPL_FAV_COLS = 6, 5, 10, 10, 5
PAGE_COLORS = ['#e8647c', '#f29b38', '#e9c43c', '#93c248', '#41b06c',
               '#35b7aa', '#4592d8', '#7b82da', '#a666cb', '#d762b2',
               '#a9744f', '#8a98a6', '#d4d94e', '#e3a0b8', '#5ac8f0', '#4d5a7a']     # цвет кнопки страницы 1..16


class PresetStore:
    """Файл пресетов (JSON рядом со скриптом, создаётся при первой записи). Чистая логика, без Tk."""
    def __init__(self, path, tpl=False):
        """tpl=True — хранилище шаблонов: пресет несёт не цепочку, а граф (поле 'graph' = ffmpeg_filter_lab_graph.model_to_json);
        свои размеры избранного и банка. Логика мест (банк / патронташ A–D / избранное) та же."""
        self.tpl = tpl
        if tpl:
            self.n_pages, self.pcols, self.cap, self.fav_size, self.fav_cols = TPL_PAGES, TPL_PAGE_COLS, TPL_CAP, TPL_FAV_SIZE, TPL_FAV_COLS
        else:
            self.n_pages, self.pcols, self.cap, self.fav_size, self.fav_cols = BANK_PAGES, PAGE_COLS, PAGE_CAP, FAV_SIZE, FAV_COLS
        self.SIZES = {'belt': BELT_SIZE, 'fav': self.fav_size}
        self.path = path
        self.items = {}              # id -> {'alias', 'desc', 'items': [{'f': строка фильтра, 'on': bool}], 'kind', 'slot'}
        self.next_id = 1
        self.legacy_tbelt = None     # ячейки шаблонов из прежней версии файла (переносятся в хранилище шаблонов при запуске)
        self.pages = {}              # страница банка (0..15) -> {'name': подпись, 'color': #rrggbb}; пусто = стандартные
        self.listeners = []          # вызываются после любого изменения
        self.error = None            # (причина, куда переименован испорченный файл) — для журнала
        self.save_error = ''
        self.last_deleted = None    # алиас пресета, удалённого последним вытеснением (его не было в банке)
        self.load()

    # ---- чтение и запись -----------------------------------------------------
    def load(self):
        import json
        self.items, self.next_id, self.error, self.pages = {}, 1, None, {}
        self.legacy_tbelt = None
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
            raw = data['presets']
            if not isinstance(raw, dict):
                raise ValueError('presets')
            for k, p in raw.items():
                pid = int(k)
                graph = None
                if self.tpl:
                    graph = p.get('graph')
                    if not isinstance(graph, dict):
                        continue                          # запись без графа в хранилище шаблонов пропускается
                items = [{'f': str(it['f']).strip(), 'on': bool(it.get('on', True))}
                         for it in p.get('items', []) if str(it.get('f', '')).strip()]
                kind, slot = p.get('kind', 'bank'), int(p.get('slot', 0))
                page = int(p.get('page', slot if kind == 'bank' else 0))
                page = page if 0 <= page < self.n_pages else 0
                if kind not in ('bank', 'belt', 'fav') or (kind != 'bank' and not 0 <= slot < self.SIZES[kind]) \
                        or self.at(kind, slot) is not None:
                    kind, slot = 'bank', page            # неверное или занятое место -> банк (на прежнюю страницу)
                if kind == 'bank':
                    slot = page = slot if 0 <= slot < self.n_pages else page
                self.items[pid] = {'alias': str(p.get('alias', '')).strip() or '#%d' % pid, 'desc': str(p.get('desc', '')).strip(),
                                   'items': items, 'kind': kind, 'slot': slot, 'page': page, 'wrap': self.clean_wrap(p.get('wrap')),
                                   'home': kind == 'bank' or bool(p.get('home', True))}
                if graph is not None:
                    self.items[pid]['graph'] = graph
            self.next_id = max([int(data.get('next_id', 1))] + [i + 1 for i in self.items])
            if not self.tpl and isinstance(data.get('tbelt'), list):
                self.legacy_tbelt = [c if isinstance(c, dict) and isinstance(c.get('graph'), dict) and str(c.get('alias', '')).strip() else None
                                     for c in data['tbelt'][:BELT_SIZE]]
            for k, v in (data.get('pages') or {}).items():
                n = int(k)
                if 0 <= n < self.n_pages and isinstance(v, dict):
                    name, col = str(v.get('name', '')).strip(), str(v.get('color', '')).strip()
                    col = col.lower() if re.fullmatch(r'#[0-9a-fA-F]{6}', col) else ''
                    if name or col:
                        self.pages[n] = {'name': name, 'color': col}
            self._fit_pages()
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            self.items, self.next_id = {}, 1
            bad = self.path + '.bad'
            try:
                os.replace(self.path, bad)
            except OSError:
                bad = ''
            self.error = (str(e), bad)

    def save(self):
        import json
        data = {'_help': 'ffmpeg Filter Lab presets. Edit with the program; kind = bank | belt (slot 0-3 = A-D) | fav (slot 0-11).',
                'next_id': self.next_id,
                'pages': {str(n): v for n, v in sorted(self.pages.items())},
                'presets': {str(i): p for i, p in sorted(self.items.items())}}
        tmp = self.path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write('\n')
        os.replace(tmp, self.path)

    def _changed(self):
        self.save_error = ''
        try:
            self.save()
        except OSError as e:
            self.save_error = str(e)
        for cb in list(self.listeners):
            cb()

    def _fit_pages(self):
        """Страница банка вмещает PAGE_CAP пресетов; лишние (из старого файла) переезжают на ближайшую свободную."""
        for pg in range(self.n_pages):
            for pid in self.page_ids(pg)[self.cap:]:
                self._to_free_page(pid)

    # ---- вид страниц банка (подпись и цвет кнопки можно менять) -----------------------------------
    def page_name(self, n):
        return loc(self.pages.get(n, {}).get('name')) or self.page_default(n)

    def page_default(self, n):
        return tr(('gt.page.%d' if self.tpl else 'pre.page.%d') % (n + 1))

    def page_color(self, n):
        return self.pages.get(n, {}).get('color') or PAGE_COLORS[n]

    def set_page_look(self, n, name, color):
        """Задаёт подпись и цвет страницы n; пустое значение = стандартное. Цвет — #rrggbb, иначе ValueError."""
        name, color = str(name).strip(), str(color).strip().lower()
        if color and not re.fullmatch(r'#[0-9a-f]{6}', color):
            raise ValueError(color)
        if name == self.page_default(n):
            name = ''
        elif name == loc(self.pages.get(n, {}).get('name')):
            name = self.pages[n]['name']                 # показанный перевод не менялся: хранится оригинал
        if color == PAGE_COLORS[n]:
            color = ''
        if name or color:
            self.pages[n] = {'name': name, 'color': color}
        else:
            self.pages.pop(n, None)
        self._changed()

    # ---- запросы ---------------------------------------------------------------
    def ids(self):
        return sorted(self.items)

    def page_ids(self, page):
        """Пресеты, лежащие в банке на странице page (0..9), по возрастанию номера."""
        return [i for i in sorted(self.items) if self.items[i]['kind'] == 'bank' and self.items[i]['slot'] == page]

    def free_page(self, pref=0):
        """Страница со свободным местом: сначала pref, затем остальные по порядку; None — весь банк заполнен."""
        for pg in [pref] + [x for x in range(self.n_pages) if x != pref]:
            if len(self.page_ids(pg)) < self.cap:
                return pg
        return None

    def _to_free_page(self, pid):
        pg = self.items[pid].get('page', 0)
        fp = self.free_page(pg)
        pg = pg if fp is None else fp                   # банк переполнен — пресет остаётся (виден в списке окна)
        self.items[pid].update(kind='bank', slot=pg, page=pg, home=True)

    def at(self, kind, slot):
        if kind == 'bank':
            return None
        for pid, p in self.items.items():
            if p['kind'] == kind and p['slot'] == slot:
                return pid
        return None

    def place(self, pid):
        p = self.items[pid]
        return p['kind'], p['slot']

    # ---- изменения ---------------------------------------------------------------
    @staticmethod
    def clean_wrap(w):
        """Состояние трёх кнопок (шумоподавление / нормализация / лимитер) в пресете: {'pre': 0|1|2, 'norm': bool, 'lim': bool} или None.
        pre: 0 — выключено, 1 и 2 — номер включённого варианта шумоподавления."""
        if not isinstance(w, dict):
            return None
        try:
            pre = int(w.get('pre', 0))
        except (TypeError, ValueError):
            pre = 0
        return {'pre': pre if pre in (0, 1, 2) else 0, 'norm': bool(w.get('norm')), 'lim': bool(w.get('lim'))}

    def add(self, alias, desc, items, kind='bank', slot=0, wrap=None, graph=None):
        """kind == 'bank': slot — желаемая страница (если полна — ближайшая свободная; ValueError('full'), если весь банк занят)."""
        alias = (alias or '').strip()
        if not alias:
            raise ValueError('alias')
        page = 0
        if kind == 'bank':
            page = self.free_page(slot if 0 <= slot < self.n_pages else 0)
            if page is None:
                raise ValueError('full')
        pid, self.next_id = self.next_id, self.next_id + 1
        self.items[pid] = {'alias': alias, 'desc': (desc or '').strip(), 'items': [dict(i) for i in items],
                           'kind': 'bank', 'slot': page, 'page': page, 'wrap': self.clean_wrap(wrap), 'home': True}
        if self.tpl:
            self.items[pid]['graph'] = graph if isinstance(graph, dict) else {}
        if kind != 'bank':
            self.items[pid]['slot'] = 0
            self._place(pid, kind, slot)
            self.items[pid]['home'] = False             # записан сразу на место, в банке его не было: при освобождении места удаляется
        self._changed()
        return pid

    def edit(self, pid, alias=None, desc=None):
        p = self.items[pid]
        if alias is not None:
            alias = alias.strip()
            if not alias:
                raise ValueError('alias')
            p['alias'] = alias
        if desc is not None and desc.strip() != loc(p['desc']):    # показанный перевод не менялся: хранится оригинал
            p['desc'] = desc.strip()
        self._changed()

    def set_items(self, pid, items, wrap=False, graph=None):
        """Заменяет цепочку пресета. wrap: False — состояние трёх кнопок не менять; None или словарь — записать."""
        self.items[pid]['items'] = [dict(i) for i in items]
        if graph is not None:
            self.items[pid]['graph'] = graph
        if wrap is not False:
            self.items[pid]['wrap'] = self.clean_wrap(wrap)
        self._changed()

    def remove(self, pid):
        del self.items[pid]
        self._changed()

    def _place(self, pid, kind, slot):
        """Ставит пресет на место; прежний жилец места уходит в банк. -> id вытесненного пресета или None.
        kind == 'bank': slot — номер страницы; ValueError('full'), если на ней уже PAGE_CAP других пресетов."""
        p = self.items[pid]
        if kind == 'bank':
            if not 0 <= slot < self.n_pages:
                raise ValueError('slot')
            if not (p['kind'] == 'bank' and p['slot'] == slot) and len(self.page_ids(slot)) >= self.cap:
                raise ValueError('full')
            p.update(kind='bank', slot=slot, page=slot, home=True)
            return None
        if not 0 <= slot < self.SIZES[kind]:
            raise ValueError('slot')
        old = self.at(kind, slot)
        displaced = old if old not in (None, pid) else None
        if p['kind'] == 'bank':
            p['page'] = p['slot']                       # страница запоминается: оттуда пресет вернётся в банк
        self.last_deleted = None
        if displaced is not None:
            if self.items[displaced].get('home', True):
                self._to_free_page(displaced)               # пресет из банка вернётся в банк
            else:                                           # в банке его не было — удаляется
                self.last_deleted = self.items[displaced]['alias']
                del self.items[displaced]
                displaced = None
        p.update(kind=kind, slot=slot)
        return displaced

    def assign(self, pid, kind, slot=0):
        displaced = self._place(pid, kind, slot)
        self._changed()
        return displaced

    def to_bank(self, pid, page=None):
        """Вернуть пресет в банк: на прежнюю (или указанную) страницу, а если она полна — на ближайшую свободную."""
        p = self.items[pid]
        if page is None:
            if p['kind'] == 'bank':
                return
            page = p.get('page', 0)
        fp = self.free_page(page)
        if fp is None:
            raise ValueError('full')
        self.assign(pid, 'bank', fp)


def chain_items(insts):
    """Цепочка -> список для файла пресетов (все параметры явно, выключенные фильтры сохраняются)."""
    return [{'f': fmt_filter(i, True), 'on': bool(i.enabled)} for i in insts]


def items_insts(items, specs):
    """Список из файла пресетов -> (список Inst, предупреждения). Отсутствующие фильтры пропускаются с замечанием."""
    out, warns = [], []
    for it in items:
        insts, w = parse_chain(it['f'], specs)
        warns += w
        if insts:
            insts[0].enabled = bool(it.get('on', True))
            out.append(insts[0])
    return out, warns


def insts_sig(insts):
    """Сравнимое представление цепочки (для «рабочая цепочка совпадает с пресетом»)."""
    return tuple((fmt_filter(i, True), bool(i.enabled)) for i in insts)


def place_name(kind, slot):
    if kind == 'belt':
        return tr('pre.place.belt') % BELT_LETTERS[slot]
    if kind == 'fav':
        return tr('pre.place.fav') % (slot + 1)
    return tr('pre.place.bank') % (slot + 1)


def _hex_rgb(col):
    col = col.lstrip('#')
    return tuple(int(col[i:i + 2], 16) for i in (0, 2, 4))


def lighten(col, k=0.55):
    """Смешать цвет с белым (k — доля белого)."""
    return '#%02x%02x%02x' % tuple(int(c + (255 - c) * k) for c in _hex_rgb(col))


def text_on(col):
    """Чёрный или белый текст — что читается на фоне col."""
    r, g, b = _hex_rgb(col)
    return '#111111' if 0.299 * r + 0.587 * g + 0.114 * b > 140 else '#ffffff'


def bind_right(widget, func):
    """Правый щелчок мыши (на macOS — ещё средняя кнопка и Ctrl+щелчок)."""
    for seq in ('<Button-3>',) + (('<Button-2>', '<Control-Button-1>') if sys.platform == 'darwin' else ()):
        widget.bind(seq, func)


class ManualWindow:
    """Руководство: оглавление слева, текст справа, поиск. Текст берётся из файла переводов на выбранном языке.
    Разметка текста: пустая строка — абзац; строка с «• » или «1. » — пункт; строка с отступом в 4 пробела — код."""

    def __init__(self, app, prefix='manual'):
        self.app = app
        self.pre = prefix                   # 'manual' — руководство, 'ref' — справка по пресетам банка (ключи ref.NN.h / ref.NN.t)
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('ref.title' if prefix == 'ref' else 'manual.title'))
        self.top.geometry('%dx%d' % (min(fs(980), app.root.winfo_screenwidth() - 40),
                                     min(fs(680), app.root.winfo_screenheight() - 80)))
        self.top.minsize(fs(420), fs(260))
        self.top.bind('<Escape>', lambda _e: self.top.destroy())
        self.secs = []                      # номера разделов, найденные в файле переводов (manual.01.h, manual.02.h …)
        while '%s.%02d.h' % (self.pre, len(self.secs) + 1) in _TR:
            self.secs.append(len(self.secs) + 1)
        bar = ttk.Frame(self.top, padding=(6, 6, 6, 2))
        bar.pack(fill='x')
        ttk.Label(bar, text=tr('manual.find')).pack(side='left')
        self.q = tk.StringVar()
        ent = ttk.Entry(bar, textvariable=self.q, width=28)
        ent.pack(side='left', padx=(4, 6))
        self.msg = tk.StringVar()
        ttk.Label(bar, textvariable=self.msg, foreground=ERROR_COLOR).pack(side='left')
        ttk.Button(bar, text=tr('manual.close'), command=self.top.destroy).pack(side='right')
        if prefix == 'ref':
            ttk.Label(self.top, text=tr('ref.note'), foreground=HINT_COLOR, wraplength=fs(900), justify='left').pack(anchor='w', padx=8)
        ent.bind('<Return>', lambda _e: self.find(True))
        ent.bind('<Shift-Return>', lambda _e: self.find(False))
        self.q.trace_add('write', lambda *_: self.find(True, restart=True))

        pw = ttk.PanedWindow(self.top, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=6, pady=(2, 6))
        left = ttk.Frame(pw)
        pw.add(left, weight=1)
        ttk.Label(left, text=tr('manual.toc'), font=ui_font(CFG['heading_size'], True)).pack(anchor='w')
        self.toc = tk.Listbox(left, width=24, exportselection=False, activestyle='none')
        self.toc.pack(fill='both', expand=True, pady=(2, 0))
        right = ttk.Frame(pw)
        pw.add(right, weight=4)
        body = (UI_FAMILY, max(6, fs(CFG['font_size'] or 10)))
        self.text = tk.Text(right, wrap='word', padx=fs(10), pady=fs(8), font=body, relief='flat', borderwidth=0,
                            cursor='arrow', spacing1=2, spacing3=2)
        sb = ttk.Scrollbar(right, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.text.pack(side='left', fill='both', expand=True)
        fg = TEXT_COLOR or None
        if fg:
            self.text.configure(foreground=fg)
        tw = tkfont.Font(font=body)
        ind = tw.measure('•  ')
        self.text.tag_configure('h', font=(UI_FAMILY, max(6, fs((CFG['title_size'] or 13) - 1)), 'bold'),
                                spacing1=fs(14), spacing3=fs(4), foreground=SELECTED_COLOR)
        self.text.tag_configure('p', spacing3=fs(2))
        self.text.tag_configure('sh', font=(UI_FAMILY, max(6, fs(CFG['font_size'] or 10)), 'bold'), spacing1=fs(4), spacing3=0)
        self.text.tag_configure('b', lmargin1=ind // 2, lmargin2=ind // 2 + ind, spacing3=fs(2))
        self.text.tag_configure('gap', font=(UI_FAMILY, 4), spacing1=0, spacing3=0)
        try:
            mono = tkfont.nametofont('TkFixedFont').actual('family')
        except Exception:       # noqa: BLE001
            mono = 'Courier'
        self.text.tag_configure('code', font=(mono, max(6, fs(CFG['font_size'] or 10))), lmargin1=fs(24), lmargin2=fs(24),
                                background=CFG.get('tooltip_background') or '#f3f3c9', foreground=CFG.get('tooltip_color') or '#000000')
        self.text.tag_configure('hit', background='#ffd54f', foreground='#000000')
        self.text.tag_raise('hit')
        for n, i in enumerate(self.secs):
            head = tr('%s.%02d.h' % (self.pre, i))
            self.toc.insert('end', '%d. %s' % (n + 1, head))
            self.text.mark_set('sec%d' % n, 'end-1c')          # начало заголовка; метка слева от вставляемого текста
            self.text.mark_gravity('sec%d' % n, 'left')
            self.text.insert('end', '%d. %s\n' % (n + 1, head), 'h')
            self._body(tr('%s.%02d.t' % (self.pre, i)))
        self.text.configure(state='disabled')
        self.toc.bind('<<ListboxSelect>>', self._pick)
        self.text.bind('<Button-1>', lambda _e: self.text.focus_set())
        self._last = '1.0'
        ent.focus_set()

    def _body(self, src):
        for para in src.split('\n\n'):
            for ln in para.split('\n'):
                if ln.startswith('    '):
                    self.text.insert('end', ln[4:] + '\n', 'code')
                elif ln.startswith('## '):
                    self.text.insert('end', ln[3:] + '\n', 'sh')
                elif ln.startswith('• ') or re.match(r'\d+\. ', ln):
                    self.text.insert('end', ln + '\n', 'b')
                else:
                    self.text.insert('end', ln + '\n', 'p')
            self.text.insert('end', '\n', 'gap')

    def _pick(self, _e=None):
        sel = self.toc.curselection()
        if sel:
            self.text.yview_moveto(0)
            self.text.yview(self.text.index('sec%d' % sel[0]))

    def find(self, forward=True, restart=False):
        self.text.tag_remove('hit', '1.0', 'end')
        s = self.q.get().strip()
        self.msg.set('')
        if not s:
            return
        start = '1.0' if restart else (self._last if forward else self._last)
        if forward:
            pos = self.text.search(s, start if restart else self._after(start), 'end', nocase=True) or self.text.search(s, '1.0', 'end', nocase=True)
        else:
            pos = self.text.search(s, start, '1.0', backwards=True, nocase=True) or self.text.search(s, 'end', '1.0', backwards=True, nocase=True)
        if not pos:
            self.msg.set(tr('manual.find_none'))
            return
        end = '%s+%dc' % (pos, len(s))
        self.text.tag_add('hit', pos, end)
        self.text.see(pos)
        self._last = pos

    def _after(self, pos):
        return self.text.index('%s+1c' % pos)


class PageDialog:
    """Подпись и цвет страницы банка. После закрытия .result = (подпись, цвет) или None. Цвет цифры подбирается сам."""

    def __init__(self, app, n):
        self.result = None
        st = app.store
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('pre.page_dlg_title') % (n + 1))
        try:
            self.top.transient(app.root)
            self.top.geometry('+%d+%d' % (app.root.winfo_rootx() + fs(80), app.root.winfo_rooty() + fs(80)))
        except Exception:       # noqa: BLE001
            pass
        f = ttk.Frame(self.top, padding=10)
        f.pack(fill='both', expand=True)
        ttk.Label(f, text=tr('pre.page_dlg_name')).pack(anchor='w')
        self.name = tk.StringVar(value=st.page_name(n))
        self.ent = ttk.Entry(f, textvariable=self.name, width=44)
        self.ent.pack(fill='x', pady=(2, 8))
        ttk.Label(f, text=tr('pre.page_dlg_color')).pack(anchor='w')
        row = ttk.Frame(f)
        row.pack(fill='x', pady=(2, 4))
        self.color = tk.StringVar(value=st.page_color(n))
        ttk.Entry(row, textvariable=self.color, width=12).pack(side='left')
        self.sw = tk.Label(row, text=str(n + 1), width=5, relief='raised', borderwidth=3)
        self.sw.pack(side='left', padx=6)
        ttk.Button(row, text=tr('pre.page_dlg_pick'), command=self.pick).pack(side='left')
        self.color.trace_add('write', lambda *_a: self.paint())
        self.paint()
        self.err = tk.StringVar()
        ttk.Label(f, textvariable=self.err, foreground=ERROR_COLOR).pack(anchor='w')
        bb = ttk.Frame(f)
        bb.pack(fill='x', pady=(6, 0))
        ttk.Button(bb, text=tr('pre.cancel'), command=self.top.destroy).pack(side='right')
        ttk.Button(bb, text=tr('pre.ok'), command=self.ok).pack(side='right', padx=6)
        self.ent.bind('<Return>', lambda _e: self.ok())
        self.top.bind('<Escape>', lambda _e: self.top.destroy())
        try:
            self.top.grab_set()
        except Exception:       # noqa: BLE001
            pass
        self.ent.focus_set()
        app.root.wait_window(self.top)

    def paint(self):
        c = self.color.get().strip()
        if re.fullmatch(r'#[0-9a-fA-F]{6}', c):
            self.sw.configure(background=c, foreground=text_on(c))

    def pick(self):
        try:
            from tkinter import colorchooser
            _rgb, hx = colorchooser.askcolor(color=self.color.get().strip() or None, parent=self.top)
        except Exception:       # noqa: BLE001
            return
        if hx:
            self.color.set(str(hx))

    def ok(self):
        c = self.color.get().strip()
        if c and not re.fullmatch(r'#[0-9a-fA-F]{6}', c):
            self.err.set(tr('pre.page_dlg_bad_color'))
            return
        self.result = (self.name.get().strip(), c)
        self.top.destroy()


class BankPicker:
    """Модальное окно «Назначить пресет из банка»: ряд цветных кнопок страниц и под ним пресеты выбранной страницы
    (не больше st.cap). После закрытия .result = id выбранного пресета или None."""

    def __init__(self, app, st, page, title):
        self.result, self.st = None, st
        self.page = page if 0 <= page < st.n_pages else 0
        self.top = tk.Toplevel(app.root)
        self.top.title(title)
        try:
            self.top.transient(app.root)
            self.top.geometry('+%d+%d' % (app.root.winfo_rootx() + fs(80), app.root.winfo_rooty() + fs(80)))
        except Exception:       # noqa: BLE001
            pass
        bg = self.top.cget('background')
        f = ttk.Frame(self.top, padding=8)
        f.pack(fill='both', expand=True)
        self.lbl = tk.StringVar()
        ttk.Label(f, textvariable=self.lbl, font=ui_font(CFG['heading_size'], True)).pack(anchor='w')
        box = ttk.Frame(f)
        box.pack(anchor='w', pady=(4, 6))
        sq = fs(40)
        self.pframes, self.pbtns = [], []
        for n in range(st.n_pages):
            col = st.page_color(n)
            cell = tk.Frame(box, width=sq * 3 // 4, height=sq, highlightthickness=2, highlightbackground=bg)
            cell.grid(row=0, column=n, padx=1)
            cell.pack_propagate(False)
            b = tk.Button(cell, text=str(n + 1), background=col, activebackground=lighten(col, 0.25), foreground=text_on(col),
                          activeforeground=text_on(col), borderwidth=2, highlightthickness=0, command=lambda n=n: self.set_page(n))
            b.pack(fill='both', expand=True)
            b.tip = Tooltip(b, '%d. %s' % (n + 1, st.page_name(n)))
            self.pframes.append(cell)
            self.pbtns.append(b)
        gf = ttk.Frame(f)
        gf.pack(fill='x')
        self.cells = []
        for i in range(st.cap):
            b = tk.Button(gf, width=12, height=2, wraplength=fs(110), command=lambda i=i: self.pick(i))
            b.grid(row=i // st.pcols, column=i % st.pcols, padx=3, pady=3, sticky='ew')
            b.tip = Tooltip(b, '')
            self.cells.append(b)
        for c in range(st.pcols):
            gf.columnconfigure(c, weight=1)
        self._cell_bg = self.cells[0].cget('background')
        ttk.Button(f, text=tr('pre.cancel'), command=self.top.destroy).pack(anchor='e', pady=(6, 0))
        self.top.bind('<Escape>', lambda _e: self.top.destroy())
        self.set_page(self.page)
        try:
            self.top.grab_set()
        except Exception:       # noqa: BLE001
            pass
        app.root.wait_window(self.top)

    def set_page(self, n):
        self.page, st = n, self.st
        bg = self.top.cget('background')
        for i, b in enumerate(self.pbtns):
            b.configure(relief='sunken' if i == n else 'raised')
            self.pframes[i].configure(highlightbackground='#202020' if i == n else bg)
        self.lbl.set(tr('pre.page_title') % (n + 1, st.page_name(n)))
        col = st.page_color(n)
        self.ids = st.page_ids(n)[:st.cap]
        for i, b in enumerate(self.cells):
            if i < len(self.ids):
                p = st.items[self.ids[i]]
                b.configure(text=p['alias'], state='normal', background=lighten(col, 0.55), activebackground=lighten(col, 0.3),
                            foreground='#111111')
                b.tip.text = p['alias'] + ('\n' + loc(p['desc']) if p['desc'] else '')
            else:
                b.configure(text='', state='disabled', background=self._cell_bg)
                b.tip.text = ''

    def pick(self, i):
        if i < len(self.ids):
            self.result = self.ids[i]
            self.top.destroy()


class PresetDialog:
    """Модальное окно «алиас (обязателен) + описание». После закрытия .result = (алиас, описание) или None."""

    def __init__(self, app, title, alias='', desc=''):
        self.result = None
        self.top = tk.Toplevel(app.root)
        self.top.title(title)
        try:
            self.top.transient(app.root)
            self.top.geometry('+%d+%d' % (app.root.winfo_rootx() + fs(80), app.root.winfo_rooty() + fs(80)))
        except Exception:       # noqa: BLE001
            pass
        f = ttk.Frame(self.top, padding=10)
        f.pack(fill='both', expand=True)
        ttk.Label(f, text=tr('pre.dlg_alias')).pack(anchor='w')
        self.alias = tk.StringVar(value=alias)
        self.ent = ttk.Entry(f, textvariable=self.alias, width=44)
        self.ent.pack(fill='x', pady=(2, 8))
        ttk.Label(f, text=tr('pre.dlg_desc')).pack(anchor='w')
        self.desc = tk.Text(f, width=44, height=4, wrap='word')
        self.desc.pack(fill='both', expand=True, pady=(2, 4))
        self.desc.insert('1.0', desc)
        self.err = tk.StringVar()
        ttk.Label(f, textvariable=self.err, foreground=ERROR_COLOR).pack(anchor='w')
        bb = ttk.Frame(f)
        bb.pack(fill='x', pady=(6, 0))
        ttk.Button(bb, text=tr('pre.cancel'), command=self.top.destroy).pack(side='right')
        ttk.Button(bb, text=tr('pre.ok'), command=self.ok).pack(side='right', padx=6)
        self.ent.bind('<Return>', lambda _e: self.ok())
        self.top.bind('<Escape>', lambda _e: self.top.destroy())
        try:
            self.top.grab_set()
        except Exception:       # noqa: BLE001
            pass
        self.ent.focus_set()
        app.root.wait_window(self.top)

    def ok(self):
        a = self.alias.get().strip()
        if not a:
            self.err.set(tr('pre.dlg_need_alias'))
            return
        self.result = (a, self.desc.get('1.0', 'end').strip())
        self.top.destroy()


def preset_text(p):
    """Читаемое содержимое пресета: цепочка (по фильтру на строку) или шаблон (тип, параметры, дорожки)."""
    g = p.get('graph')
    if g is None:
        return ',\n'.join(('' if it['on'] else '# ') + it['f'] for it in p['items'])
    lines = []
    try:
        import ffmpeg_filter_lab_graph as _g
        lines.append('%s' % _g.template_label(g.get('template') or g.get('mode') or 'ms'))
    except ImportError:
        pass
    pr = g.get('params') or {}
    if pr:
        lines.append(', '.join('%s=%s' % (k, v) for k, v in pr.items()))
    for k, items in (g.get('lanes') or {}).items():
        if items:
            lines.append('%s: %s' % (k, ', '.join(('' if it.get('on', True) else '# ') + str(it.get('f', '')) for it in items)))
    return '\n'.join(lines)


class AbxWindow:
    """ABX-тест: A — оригинал, B — обработанное, X — одно из них (случайно). Громкость вариантов выровнена. Ответ — «X = A» или «X = B»."""

    def __init__(self, app):
        self.app = app
        self.alive = True
        self.sess = None                 # текущая серия (AbxSession) или None
        self.snap = None                 # (источник, цепочка) на момент начала серии
        self.gains = (0.0, 0.0)
        self.heard_x = False
        self.pressed = set()             # что уже нажато на текущей пробе (для подсветки следующей кнопки)
        self.warn = ''
        self.edges = {}
        self._token = 0
        self.player = Player(app.q)
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('abx.title'))
        self.top.geometry('%dx%d' % (fs(520), fs(420)))
        self.top.minsize(fs(400), fs(300))
        self.top.protocol('WM_DELETE_WINDOW', self.close)
        self.top.bind('<Escape>', lambda _e: self.close())
        body = ttk.Frame(self.top, padding=8)
        body.pack(fill='both', expand=True)
        hint = ttk.Label(body, text=tr('abx.hint'), wraplength=fs(480), justify='left')
        hint.pack(anchor='w')
        top = ttk.Frame(body)
        top.pack(fill='x', pady=6)
        ttk.Label(top, text=tr('abx.trials')).pack(side='left')
        self.n_var = tk.StringVar(value=str(ABX_DEFAULT))
        self.n_cmb = ttk.Combobox(top, textvariable=self.n_var, values=[str(n) for n in ABX_TRIALS], state='readonly', width=4)
        self.n_cmb.pack(side='left', padx=(4, 8))
        self.start_btn = ttk.Button(top, text=tr('abx.start'), command=self.start)
        self.start_btn.pack(side='left')
        self.prog = ttk.Label(body, text='', font=ui_font(CFG['heading_size'], bold=True))
        self.prog.pack(anchor='w', pady=(2, 4))
        row = ttk.Frame(body)
        row.pack(fill='x')
        self.btn = {}
        for k, key in (('A', 'abx.a'), ('B', 'abx.b'), ('X', 'abx.x')):
            b = self._edged(row, k, lambda par, k=k, key=key: ttk.Button(par, text=tr(key), command=lambda: self.play_variant(k)))
            self.btn[k] = b
        ttk.Button(row, text=tr('abx.stop'), command=self.player.stop).pack(side='left')
        row2 = ttk.Frame(body)
        row2.pack(fill='x', pady=6)
        self.ans = {}
        for k, key in (('A', 'abx.is_a'), ('B', 'abx.is_b')):
            b = self._edged(row2, 'ans_' + k, lambda par, k=k, key=key: ttk.Button(par, text=tr(key), command=lambda: self.answer(k)))
            self.ans[k] = b
        self.note = ttk.Label(body, text='', wraplength=fs(480), justify='left')
        self.note.pack(anchor='w')
        tb = ttk.Frame(body)
        tb.pack(fill='both', expand=True, pady=(6, 0))
        self.result = tk.Text(tb, wrap='word', state='disabled', width=20, height=6)
        self.result.tag_configure('ok', foreground=INFO_COLOR)
        self.result.tag_configure('err', foreground=ERROR_COLOR)
        sb = ttk.Scrollbar(tb, orient='vertical', command=self.result.yview)
        self.result.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.result.pack(side='left', fill='both', expand=True)
        self._sync()

    def _edged(self, parent, key, make):
        """Кнопка в рамке-подсветке (как у кнопки «Играть»): ободок загорается у кнопки, нажатия которой ждёт тест."""
        fr = tk.Frame(parent, background=self.app._edge_off, padx=2, pady=2)
        fr.pack(side='left', padx=(0, 2))
        b = make(fr)
        b.pack()
        self.edges[key] = fr
        return b

    def _glow(self, active):
        """Порядок пробы: «Оригинал», «Обработанное», «Неизвестно» — потом загораются оба ответа."""
        want = set()
        if active:
            if self.heard_x:
                want = {'ans_A', 'ans_B'}
            else:
                for k in 'ABX':
                    if k not in self.pressed:
                        want = {k}
                        break
        for k, fr in self.edges.items():
            fr.configure(background=PLAY_EDGE if k in want else self.app._edge_off)

    def _set_result(self, lines):
        """lines — список строк; строка — текст или список пар (текст, тег) (теги ok / err задают цвет)."""
        self.result.configure(state='normal')
        self.result.delete('1.0', 'end')
        for ln in lines:
            for text, tag in ([(ln, None)] if isinstance(ln, str) else ln):
                self.result.insert('end', text, tag or ())
            self.result.insert('end', '\n')
        self.result.configure(state='disabled')

    def _sync(self):
        s = self.sess
        active = s is not None and not s.done
        self._glow(active)
        for b in self.btn.values():
            b.configure(state='normal' if active else 'disabled')
        for b in self.ans.values():
            b.configure(state='normal' if (active and self.heard_x) else 'disabled')
        self.n_cmb.configure(state='readonly' if (s is None or s.done) else 'disabled')
        if active:
            self.prog.configure(text=tr('abx.progress') % (s.index + 1, s.n))
        elif s is None:
            self.prog.configure(text='')

    def start(self):
        app = self.app
        self.player.stop()
        self.sess = None
        self._set_result([])
        self.note.configure(text='')
        if not app.input:
            self.note.configure(text=tr('play.1'))
            return
        if not app.fp:
            self.note.configure(text=tr('play.2'))
            return
        if app.gpanel and not app.gpanel.allow_run():
            return
        src = app.prepare_source()
        full = app.chain_string()
        if not src:
            return
        if not full:
            self.note.configure(text=tr('abx.nochain'))
            return
        app.player.stop()
        self.snap = (src, full)
        self._token += 1
        self.prog.configure(text=tr('lvl.measuring'))
        self.start_btn.configure(state='disabled')
        for b in list(self.btn.values()) + list(self.ans.values()):
            b.configure(state='disabled')
        self._wait(self._token)

    def _wait(self, token):
        """Ждём измерения громкости (оно идёт в фоне), затем серия начинается."""
        if not self.alive or token != self._token:
            return
        src, full = self.snap
        g = self.app.level_gains(src, full)
        if g is None:
            self.top.after(250, lambda: self._wait(token))
            return
        ko, kp = self.app._lvl_keys(src, full)
        self.gains = g
        self.start_btn.configure(state='normal')
        try:
            n = int(self.n_var.get())
        except ValueError:
            n = ABX_DEFAULT
        self.sess = AbxSession(n)
        self.heard_x = False
        self.pressed = set()
        ok = self.app._lvl.get(ko) is not None and self.app._lvl.get(kp) is not None
        self.warn = '' if ok else tr('abx.nolvl')
        self.note.configure(text=tr('abx.ready') + ('\n' + self.warn if self.warn else ''))
        self._sync()

    def play_variant(self, which):
        s = self.sess
        if s is None or s.done:
            return
        src, full = self.snap
        if self.app.chain_string() != full:                 # цепочку правили во время серии: честного сравнения уже нет
            self.player.stop()
            self.sess = None
            self.heard_x = False
            self.note.configure(text=tr('abx.changed'))
            self.prog.configure(text='')
            self._sync()
            return
        self.app.player.stop()
        self.note.configure(text=self.warn)                  # подсказка «серия готова» после первого нажатия не нужна
        self.pressed.add(which)
        if which == 'X':
            self.heard_x = True
            which = s.x()
        self.player.start(abx_play_args(self.app.fp, src, full, which, self.gains))
        self._sync()

    def answer(self, choice):
        s = self.sess
        if s is None or s.done or not self.heard_x:
            return
        self.player.stop()
        s.answer(choice)
        self.heard_x = False
        self.pressed = set()
        if s.done:
            try:
                self.finish()
            except Exception as e:      # noqa: BLE001 — итог не должен пропадать молча: причина попадает в журнал
                import traceback
                self.app.log('ABX: %s\n%s' % (e, traceback.format_exc()))
        self._sync()

    def finish(self):
        s = self.sess
        p = s.pvalue()
        name = {'A': tr('abx.orig'), 'B': tr('abx.proc')}
        lines = [tr('abx.result') % (s.correct(), s.n, ('%.1f' % (p * 100) if p >= 0.1 else '%.2f' % (p * 100))),
                 tr(abx_verdict_key(p)), '']
        for i, (x, a) in enumerate(zip(s.xs, s.answers)):
            head, _sep, tail = (tr('abx.reveal') % (i + 1, name[x], name[a], '@@')).partition('@@')
            lines.append([(head, None), ('✓', 'ok') if x == a else ('✗', 'err'), (tail, None)])
        self._set_result(lines)
        self.prog.configure(text=tr('abx.finished'))

    def close(self):
        self.alive = False
        self._token += 1
        self.player.stop()
        if self.app.abx is self:
            self.app.abx = None
            self.app.abx_refresh()
        self.top.destroy()


class LogWindow:
    """Окно журнала: прокручиваемый список сообщений, «Сохранить в файл», «Очистить». Новые сообщения появляются сразу."""

    def __init__(self, app):
        self.app = app
        self.alive = True
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('log.title'))
        self.top.geometry('%dx%d' % (fs(760), fs(360)))
        self.top.minsize(fs(360), fs(160))
        self.top.protocol('WM_DELETE_WINDOW', self.close)
        self.top.bind('<Escape>', lambda _e: self.close())
        bar = ttk.Frame(self.top)
        bar.pack(side='top', fill='x', padx=6, pady=(6, 2))
        icon_button(bar, 'save', tr('log.save_tip'), self.save, tr('log.save')).pack(side='left')
        icon_button(bar, 'clear', tr('log.clear_tip'), self.clear, tr('log.clear')).pack(side='left', padx=6)
        self.count = ttk.Label(bar, text='', foreground=HINT_COLOR)
        self.count.pack(side='left', padx=8)
        body = ttk.Frame(self.top)
        body.pack(side='top', fill='both', expand=True, padx=6, pady=(0, 6))
        self.text = tk.Text(body, wrap='word', state='disabled', width=20, height=6)
        sb = ttk.Scrollbar(body, orient='vertical', command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.text.pack(side='left', fill='both', expand=True)
        self.text.tag_configure('ok', foreground=INFO_COLOR)
        self.text.tag_configure('warn', foreground=LOG_WARN_COLOR)
        self.text.tag_configure('err', foreground=ERROR_COLOR)
        self.text.tag_configure('time', foreground=HINT_COLOR)
        self.fill()

    def _put(self, it):
        t, lvl, x = it
        self.text.insert('end', '[%s] ' % t, 'time')
        self.text.insert('end', x + '\n', lvl)

    def fill(self):
        self.text.configure(state='normal')
        self.text.delete('1.0', 'end')
        for it in self.app.logbook.items:
            self._put(it)
        self.text.configure(state='disabled')
        self.text.see('end')
        self._count()

    def append(self, it):
        self.text.configure(state='normal')
        self._put(it)
        self.text.configure(state='disabled')
        self.text.see('end')
        self._count()

    def _count(self):
        self.count.configure(text=tr('log.count') % len(self.app.logbook.items))

    def save(self):
        book = self.app.logbook
        if not book.items:
            self.app.status.set(tr('log.empty'))
            return
        path = filedialog.asksaveasfilename(parent=self.top, defaultextension='.txt', initialfile='ffmpeg_filter_lab.log.txt',
                                            filetypes=[(tr('save_chain_file.2'), '*.txt'), (tr('open_file.2'), '*.*')])
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(book.as_text())
        except OSError as e:
            self.app.status.set(tr('log.save_fail') % e)
            return
        self.app.status.set(tr('log.saved') + path)

    def clear(self):
        self.app.log_clear()
        self.fill()

    def close(self):
        self.alive = False
        if self.app.logwin is self:
            self.app.logwin = None
        self.top.destroy()


class FavoritesPanel:
    """Небольшая панель «Избранное»: для цепочек 12 мест (3 строки по 4), для шаблонов 10 (2 строки по 5) — по режиму «Цепочка» / «Шаблон».
    Левый щелчок — выбрать пресет, правый — назначить."""

    def __init__(self, app):
        self.app = app
        self.alive = True
        self.st = app.store                       # хранилище режима, в котором панель открыта
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('pre.fav_title') + (' — ' + tr('gt.mode_tpl') if self.st.tpl else ''))
        self.top.resizable(False, False)
        try:
            self.top.transient(app.root)
            b = app.fav_btn
            self.top.geometry('+%d+%d' % (b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 4))
        except Exception:       # noqa: BLE001
            pass
        self.top.protocol('WM_DELETE_WINDOW', self.close)
        self.top.bind('<Escape>', lambda _e: self.close())
        self.btns = []
        for i in range(self.st.fav_size):
            b = tk.Button(self.top, width=16, height=2, wraplength=fs(120), command=lambda i=i: self.pick(i))
            b.grid(row=i // self.st.fav_cols, column=i % self.st.fav_cols, padx=3, pady=3)
            bind_right(b, lambda e, i=i: app.slot_menu('fav', i, e))
            b.tip = Tooltip(b, '')
            self.btns.append(b)
        ttk.Label(self.top, text=tr('pre.fav_hint'), foreground=HINT_COLOR).grid(
            row=self.st.fav_size // self.st.fav_cols, column=0, columnspan=self.st.fav_cols, sticky='w', padx=6, pady=(0, 4))
        self.refresh()

    def refresh(self):
        st = self.st
        for i, b in enumerate(self.btns):
            pid = st.at('fav', i)
            if pid:
                p = st.items[pid]
                b.configure(text='%d. %s' % (i + 1, p['alias']), foreground=TEXT_COLOR or '#000000')
                b.tip.text = p['alias'] + ('\n' + loc(p['desc']) if p['desc'] else '') + '\n' + tr('pre.fav_hint')
            else:
                b.configure(text='%d. %s' % (i + 1, tr('pre.fav_empty')), foreground=HINT_COLOR)
                b.tip.text = tr('pre.fav_tip_empty')

    def pick(self, i):
        pid = self.st.at('fav', i)
        if pid is None:
            self.app.status.set(tr('pre.slot_empty') % place_name('fav', i))
            return
        self.close()
        self.app.load_preset(pid)

    def close(self):
        self.alive = False
        try:
            self.top.destroy()
        except Exception:       # noqa: BLE001
            pass
        if self.app.fav is self:
            self.app.fav = None


class PresetsWindow:
    """Окно пресетов: банк и все места (патронташ, избранное). Здесь же алиасы, описания и назначение мест."""

    def __init__(self, app):
        self.app = app
        self.alive = True
        self.st = app.store                       # хранилище режима, в котором окно открыто (цепочки или шаблоны)
        self.places = [('bank', i) for i in range(self.st.n_pages)] + [('belt', i) for i in range(BELT_SIZE)] + \
                      [('fav', i) for i in range(self.st.fav_size)]
        self.top = tk.Toplevel(app.root)
        self.top.title(tr('pre.win_title') + (' — ' + tr('gt.mode_tpl') if self.st.tpl else ''))
        self.top.geometry('%dx%d' % (min(fs(960), app.root.winfo_screenwidth() - 40), min(fs(700), app.root.winfo_screenheight() - 80)))
        self.top.minsize(fs(780), fs(360))
        self.top.protocol('WM_DELETE_WINDOW', self.close)
        self.top.bind('<Escape>', lambda _e: self.close())
        self.sf = ScrollFrame(self.top)                  # всё содержимое прокручивается: форма внизу достижима при любой высоте окна
        self.sf.outer.pack(fill='both', expand=True)
        self.body = self.sf.inner
        self.page = app.bank_page                       # при запуске программы — страница 1; дальше помнится
        self._build_pages()
        bar = ttk.Frame(self.body, padding=(6, 6, 6, 2))
        bar.pack(fill='x')
        ttk.Label(bar, text=tr('pre.search')).pack(side='left')
        self.q = tk.StringVar()
        self.q.trace_add('write', lambda *_: self.refresh())
        ttk.Entry(bar, textvariable=self.q, width=28).pack(side='left', padx=6)
        self.count = tk.StringVar()
        ttk.Label(bar, textvariable=self.count, foreground=HINT_COLOR).pack(side='left', padx=6)

        mid = ttk.Frame(self.body, padding=(6, 2))
        self.tree = ttk.Treeview(mid, columns=('id', 'alias', 'place', 'desc'), show='headings', selectmode='browse', height=4)
        for c, k, w, st in (('id', 'pre.col_id', 44, False), ('alias', 'pre.col_alias', fs(150), False),
                            ('place', 'pre.col_place', fs(130), False), ('desc', 'pre.col_desc', fs(300), True)):
            self.tree.heading(c, text=tr(k))
            self.tree.column(c, width=w, stretch=st, anchor='center' if c == 'id' else 'w')
        sb = ttk.Scrollbar(mid, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', self.on_select)
        self.tree.bind('<Double-Button-1>', lambda _e: self.apply())
        bind_right(self.tree, self.on_right)

        d = ttk.Frame(self.body, padding=(6, 4, 6, 6))
        mid.pack(fill='x')
        d.pack(fill='x')
        d.columnconfigure(1, weight=1)
        ttk.Label(d, text=tr('pre.f_alias')).grid(row=0, column=0, sticky='w')
        self.alias = tk.StringVar()
        ttk.Entry(d, textvariable=self.alias).grid(row=0, column=1, sticky='ew', padx=6, pady=2)
        ttk.Label(d, text=tr('pre.f_desc')).grid(row=1, column=0, sticky='nw')
        self.desc = tk.Text(d, height=2, width=30, wrap='word')
        self.desc.grid(row=1, column=1, sticky='ew', padx=6, pady=2)
        ttk.Label(d, text=tr('gt.f_tpl') if self.st.tpl else tr('pre.f_chain')).grid(row=2, column=0, sticky='nw')
        self.chain = tk.Text(d, height=2, width=30, wrap='word', state='disabled')
        self.chain.grid(row=2, column=1, sticky='ew', padx=6, pady=2)
        ttk.Label(d, text=tr('pre.f_place')).grid(row=3, column=0, sticky='w')
        pf = ttk.Frame(d)
        pf.grid(row=3, column=1, sticky='w', padx=6, pady=2)
        self.place = tk.StringVar()
        ttk.Combobox(pf, textvariable=self.place, values=[place_name(k, s) for k, s in self.places],
                     state='readonly', width=22).pack(side='left')
        ttk.Button(pf, text=tr('pre.b_assign'), command=self.assign).pack(side='left', padx=6)
        self.msg = tk.StringVar()
        ttk.Label(d, textvariable=self.msg, foreground=ERROR_COLOR).grid(row=4, column=1, sticky='w', padx=6)
        bb = ttk.Frame(d)
        bb.grid(row=5, column=0, columnspan=2, sticky='ew', pady=(6, 0))
        for k, cmd in (('pre.b_apply', self.apply), ('pre.b_save_text', self.save_text), ('pre.b_update', self.update_chain),
                       ('pre.b_new', self.new), ('pre.b_delete', self.delete)):
            ttk.Button(bb, text=tr(k), command=cmd).pack(side='left', padx=(0, 6))
        ttk.Button(bb, text=tr('ref.button'), command=self.app.open_reference).pack(side='right')
        self._cb = self.refresh
        self.st.listeners.append(self._cb)
        self.refresh()

    # ---- страницы банка: два ряда по пять квадратных цветных кнопок и сетка 4x4 ----------------------
    def _build_pages(self):
        bg = self.top.cget('background')
        top = ttk.Frame(self.body, padding=(8, 8, 8, 0))
        top.pack(fill='x')
        self.page_lbl = tk.StringVar()                       # описание страницы и пояснение — над кнопками выбора страницы
        ttk.Label(top, textvariable=self.page_lbl, font=ui_font(CFG['heading_size'], True)).pack(anchor='w')
        ttk.Label(top, text=tr('pre.page_hint'), foreground=HINT_COLOR, wraplength=fs(900), justify='left').pack(anchor='w', pady=(2, 6))
        sq = fs(60)
        big = ui_font(max(12, int(CFG['heading_size'] or 11) + 5), True)
        self.pframes, self.pbtns = [], []
        box = ttk.Frame(top)                                  # все кнопки страниц — в одну строку
        box.pack(anchor='w')
        for n in range(self.st.n_pages):
            col = self.st.page_color(n)
            cell = tk.Frame(box, width=sq * 3 // 4, height=sq, highlightthickness=3, highlightbackground=bg)
            cell.grid(row=0, column=n, padx=2, pady=3)
            cell.pack_propagate(False)
            b = tk.Button(cell, text=str(n + 1), font=big, background=col, activebackground=lighten(col, 0.25),
                          foreground=text_on(col), activeforeground=text_on(col), relief='raised', borderwidth=3,
                          highlightthickness=0, command=lambda n=n: self.set_page(n))
            b.pack(fill='both', expand=True)
            b.tip = Tooltip(b, '')
            bind_right(b, lambda e, n=n: self.edit_page(n))
            self.pframes.append(cell)
            self.pbtns.append(b)
        gf = ttk.Frame(self.body, padding=(8, 4, 8, 2))
        gf.pack(fill='x')
        self.cells, self.cell_ids = [], [None] * self.st.cap
        for i in range(self.st.cap):
            b = tk.Button(gf, width=10, height=2, wraplength=fs(100), command=lambda i=i: self.cell_pick(i))
            b.grid(row=i // self.st.pcols, column=i % self.st.pcols, padx=3, pady=3, sticky='ew')
            bind_right(b, lambda e, i=i: self.cell_menu(i, e))
            b.tip = Tooltip(b, '')
            self.cells.append(b)
        for c in range(self.st.pcols):
            gf.columnconfigure(c, weight=1)
        self._cell_bg = self.cells[0].cget('background')
        self.set_page(self.page, remember=False)

    def set_page(self, n, remember=True):
        self.page = n
        if remember:
            self.app.bank_page = n
        bg = self.top.cget('background')
        st = self.st
        for i, b in enumerate(self.pbtns):
            on, col = i == n, st.page_color(i)
            b.configure(relief='sunken' if on else 'raised', background=col, activebackground=lighten(col, 0.25),
                        foreground=text_on(col), activeforeground=text_on(col))
            b.tip.text = '%d. %s\n%s' % (i + 1, st.page_name(i), tr('pre.page_edit_hint'))
            self.pframes[i].configure(highlightbackground='#202020' if on else bg)
        self.page_lbl.set(tr('pre.page_title') % (n + 1, st.page_name(n)))
        self.refresh_page()

    def edit_page(self, n):
        dlg = PageDialog(self.app, n)
        if dlg.result is not None:
            self.st.set_page_look(n, *dlg.result)       # окно обновится через слушателя store

    def refresh_page(self):
        st = self.st
        col = st.page_color(self.page)
        ids = st.page_ids(self.page)[:st.cap]
        self.cell_ids = ids + [None] * (st.cap - len(ids))
        for i, b in enumerate(self.cells):
            pid = self.cell_ids[i]
            if pid:
                p = st.items[pid]
                b.configure(text=p['alias'], background=lighten(col, 0.55), activebackground=lighten(col, 0.3),
                            foreground='#111111')
                b.tip.text = p['alias'] + ('\n' + loc(p['desc']) if p['desc'] else '') + '\n' + tr('pre.fav_hint')
            else:
                b.configure(text=tr('pre.fav_empty'), background=self._cell_bg, activebackground=self._cell_bg, foreground=HINT_COLOR)
                b.tip.text = tr('pre.cell_tip_empty')

    def cell_pick(self, i):
        pid = self.cell_ids[i]
        if pid is None:
            self.app.status.set(tr('pre.cell_empty') % (self.page + 1))
            return
        if self.tree.exists(str(pid)):
            self.tree.selection_set(str(pid))
        self.app.load_preset(pid)

    def cell_menu(self, i, e):
        pid = self.cell_ids[i]
        if pid:
            if self.tree.exists(str(pid)):
                self.tree.selection_set(str(pid))
            self.app.preset_menu(pid, e)
        else:
            self.app.page_menu(self.page, e)

    def close(self):
        self.alive = False
        try:
            self.st.listeners.remove(self._cb)
        except ValueError:
            pass
        try:
            self.top.destroy()
        except Exception:       # noqa: BLE001
            pass
        if self.app.pwin is self:
            self.app.pwin = None

    def cur(self):
        s = self.tree.selection()
        try:
            pid = int(s[0]) if s else None
        except ValueError:
            pid = None
        return pid if pid in self.st.items else None

    def refresh(self):
        st = self.st
        keep = self.cur()
        q = self.q.get().strip().lower()
        self.tree.delete(*self.tree.get_children())
        for pid in st.ids():
            p = st.items[pid]
            pl = place_name(p['kind'], p['slot'])
            if q and q not in (p['alias'] + ' ' + loc(p['desc']) + ' ' + pl).lower():
                continue
            self.tree.insert('', 'end', iid=str(pid), values=(pid, p['alias'], pl, loc(p['desc']).replace('\n', ' ')))
        self.count.set(tr('pre.count') % len(st.items))
        self.set_page(self.page, remember=False)
        if keep in st.items and self.tree.exists(str(keep)):
            self.tree.selection_set(str(keep))
        else:
            self.on_select()

    def on_select(self, _e=None):
        pid = self.cur()
        self.msg.set('')
        p = self.st.items.get(pid)
        self.alias.set(p['alias'] if p else '')
        self.desc.delete('1.0', 'end')
        self.chain.configure(state='normal')
        self.chain.delete('1.0', 'end')
        if p:
            self.desc.insert('1.0', loc(p['desc']))
            self.chain.insert('1.0', preset_text(p))
            self.place.set(place_name(p['kind'], p['slot']))
        else:
            self.place.set('')
        self.chain.configure(state='disabled')

    def on_right(self, e):
        iid = self.tree.identify_row(e.y)
        if iid:
            self.tree.selection_set(iid)
            self.app.preset_menu(int(iid), e)

    def apply(self):
        pid = self.cur()
        if pid:
            self.app.load_preset(pid)

    def save_text(self):
        pid = self.cur()
        if not pid:
            return
        if not self.alias.get().strip():
            self.msg.set(tr('pre.dlg_need_alias'))
            return
        self.st.edit(pid, self.alias.get(), self.desc.get('1.0', 'end'))

    def assign(self):
        pid = self.cur()
        names = [place_name(k, s) for k, s in self.places]
        if pid and self.place.get() in names:
            kind, slot = self.places[names.index(self.place.get())]
            self.app.assign_preset(pid, kind, slot)

    def update_chain(self):
        pid = self.cur()
        if pid:
            self.app.update_preset_chain(pid)

    def new(self):
        self.app.new_preset_from_chain()

    def delete(self):
        pid = self.cur()
        if pid:
            self.app.delete_preset(pid)


class App:
    def __init__(self, root, input_file=None):
        self.root = root
        t = TOOLS or resolve_tools()
        self.ff, self.fp, self.probe, self.tool_errors = t.ff, t.fp, t.probe, t.errors
        self.ver_text = ''
        self.specs, self.names = {}, []
        self._chain = []
        self.logbook = LogBook()     # журнал сообщений (окно журнала открывается кнопкой справа от кнопок цепочки)
        self.logwin = None
        # Два рабочих состояния: «Цепочка» (обычная линейная) и «Шаблон» (Mid/Side, L/R, …); кнопки режима переключают, ничего не стирая.
        self.G, self.gpanel, self.models, self.mode = None, None, {}, 'chain'
        self.lane_sel = {'chain': 'main', 'tpl': 'pre'}
        self.tcell_on = None         # ячейка патронташа «Шаблон», с которой загружен/в которую записан текущий шаблон
        self._tsig = None            # подпись шаблона в тот момент (изменился — подсветка гаснет)
        self.graph_btns = []
        try:
            import ffmpeg_filter_lab_graph as _g
            self.G = _g
            self.models = {'chain': _g.GraphModel('stereo'), 'tpl': _g.GraphModel('ms')}
        except ImportError:                  # модуля нет рядом — работает обычная линейная цепочка
            pass
        self.input = None
        self.q = queue.Queue()
        self.player = Player(self.q)
        self.mic = MicRecorder(self.ff, self.q)
        self.tmpdir = tempfile.mkdtemp(prefix='ffmpeg_lab_')
        atexit.register(shutil.rmtree, self.tmpdir, True)
        self._clip_key = self._clip_path = None
        self._restart_id = None
        self._t0 = None          # «момент начала цикла» — для продолжения с того же места
        self._sig = None         # что сейчас играет: (цепочка, оригинал?, источник)
        self._lvl_sig = None     # для какой цепочки выровнена громкость сейчас играющего звука (None — не выравнивалась)
        self._lvl = {}           # измеренная громкость (LUFS) оригинала и обработанного звука: ключ -> число или None
        self._lvl_busy = set()   # измерения, которые идут в фоне: (источник, цепочка)
        self._lvl_want = None    # (источник, цепочка), по готовности измерения которых нужно (пере)запустить звук
        self._lvl_resume = False
        self._lvl_warned = set()
        self._durs = {}
        self.vsig = None         # окно «виртуальный сигнал»
        self.abx = None          # окно ABX-теста
        self._restore = None     # состояние, оставленное перед перезапуском (смена языка/настроек)
        p = os.environ.pop('FFMPEG_LAB_RESTORE', None)
        if p and os.path.isfile(p):
            try:
                import json
                with open(p, encoding='utf-8') as f:
                    self._restore = json.load(f)
                os.remove(p)
            except (OSError, ValueError):
                self._restore = None
        # два хранилища пресетов: цепочки (режим «Цепочка») и шаблоны (режим «Шаблон»); активное выбирает кнопка режима
        self.stores = {'chain': PresetStore(PRESETS_FILE), 'tpl': PresetStore(TPL_PRESETS_FILE, tpl=True)}
        self._migrate_tbelt()
        self.bank_pages = {'chain': 0, 'tpl': 0}         # страница банка, показанная в окне пресетов (при запуске — первая)
        for st in self.stores.values():
            st.listeners.append(self.on_presets_changed)
        self.overlay = None          # (кнопка, [Inst]) — пресет патронташа, наложенный после рабочей цепочки
        self.belt_on = self.belt_mode = None      # включённая кнопка патронташа и режим ('load' / 'over')
        self.rec = False             # режим записи: следующий щелчок по A–D записывает рабочую цепочку
        self.fav = self.pwin = None
        self._build_ui()
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        for st in self.stores.values():
            if st.error:
                self.log(tr('pre.file_error') % st.error)
        self.belt_update()
        for n in getattr(self, '_init_log', []):
            self.log(n)
        for n in SETTINGS_NOTES:
            self.log(tr('settings.note') % n)
        if LANG_ERROR:
            self.log(LANG_ERROR)
        for e in self.tool_errors:
            self.log(e)
        if self.tool_errors:
            self.log(tr('init__.9'))
        if self.ff:
            threading.Thread(target=self._load_specs_thread, daemon=True).start()
        root.after(120, self._poll)
        if input_file:
            self.set_input(input_file)
        if not self.ff:
            self.q.put(('restore', None))

    @property
    def store(self):
        """Хранилище пресетов активного режима (цепочки или шаблоны)."""
        return self.stores['tpl' if self.mode == 'tpl' and self.models else 'chain']

    @property
    def cstore(self):
        return self.stores['chain']

    @property
    def bank_page(self):
        return self.bank_pages[self.mode if self.models else 'chain']

    @bank_page.setter
    def bank_page(self, n):
        self.bank_pages[self.mode if self.models else 'chain'] = n

    def _migrate_tbelt(self):
        """Ячейки шаблонов из прежней версии (раздел 'tbelt' файла цепочек) переносятся в хранилище шаблонов."""
        cs, ts = self.stores['chain'], self.stores['tpl']
        if not cs.legacy_tbelt:
            return
        for n, c in enumerate(cs.legacy_tbelt):
            if c and ts.at('belt', n) is None:
                try:
                    ts.add(c['alias'], c.get('desc', ''), [], 'belt', n, graph=c['graph'])
                except ValueError:
                    pass
        cs.legacy_tbelt = None
        try:
            cs.save()
        except OSError:
            pass

    def _reopen_presets(self):
        """После смены режима окна «Банк» и «Избранное» показывают хранилище нового режима."""
        pw = getattr(self, 'pwin', None)
        if pw is not None and pw.alive:
            try:
                geo = pw.top.geometry()
                pw.close()
                self.open_presets()
                self.pwin.top.geometry(geo)
            except Exception:       # noqa: BLE001
                pass
        fv = getattr(self, 'fav', None)
        if fv is not None and fv.alive:
            fv.close()
            self.toggle_fav()

    @property
    def gm(self):
        """Модель активного режима (None — графовый модуль не найден)."""
        return self.models.get(self.mode) if self.models else None

    @gm.setter
    def gm(self, value):
        if self.models:
            self.models[self.mode] = value

    @property
    def lane(self):
        return self.lane_sel[self.mode]

    @lane.setter
    def lane(self, value):
        self.lane_sel[self.mode] = value

    def set_mode(self, mode):
        """Кнопки «Цепочка» / «Шаблон»: переключает рабочее состояние (патронташ, список фильтров, панель, звук)."""
        if not self.models or not self.gpanel or mode not in self.models or mode == self.mode:
            if hasattr(self, 'mode_var'):
                self.mode_var.set(self.mode)
            return
        self.mode = mode
        self.mode_var.set(mode)
        self.gpanel.on_mode()
        self.refresh_chain()
        self.belt_update()
        self._reopen_presets()
        self.on_changed()

    @property
    def chain(self):
        """Рабочая цепочка = текущая дорожка выбранного шаблона (в обычном режиме — единственная дорожка main)."""
        if self.gm is None:
            return self._chain
        return self.gm.lanes.setdefault(self.lane, [])

    @chain.setter
    def chain(self, value):
        if self.gm is None:
            self._chain = value
        else:
            self.gm.lanes[self.lane] = value

    # ---- построение окна ----------------------------------------------------
    def _build_ui(self):
        r = self.root
        r.title('ffmpeg Filter Lab')
        r.geometry('%dx%d' % (min(fs(1320), r.winfo_screenwidth() - 60),
                              min(fs(800), r.winfo_screenheight() - 90)))
        for nm in ('TkDefaultFont', 'TkTextFont', 'TkFixedFont', 'TkMenuFont', 'TkHeadingFont',
                   'TkCaptionFont', 'TkSmallCaptionFont', 'TkIconFont', 'TkTooltipFont'):
            try:
                f = tkfont.nametofont(nm)
                base = f.cget('size')
                if CFG['font_size'] and nm != 'TkFixedFont':
                    base = int(CFG['font_size'])
                f.configure(size=int(round(base * SCALE)))
                if CFG['font_family'] and nm != 'TkFixedFont':
                    f.configure(family=CFG['font_family'])
            except Exception:       # noqa: BLE001
                pass
        r.option_add('*TCombobox*Listbox.font', 'TkDefaultFont')
        if TEXT_COLOR:
            ttk.Style().configure('.', foreground=TEXT_COLOR)
            for w in ('Text', 'Listbox', 'Entry', 'Label'):
                r.option_add('*%s.foreground' % w, TEXT_COLOR)
        try:
            ttk.Style().theme_use('clam')
        except Exception:
            pass
        ttk.Style().configure('Treeview', rowheight=fs(20))
        setup_slider_style()
        bold = ui_font(CFG['heading_size'], True)   # заголовки колонок

        r.columnconfigure(0, weight=1)
        r.rowconfigure(1, weight=1)      # растягивается и сжимается только средняя часть
        r.minsize(fs(500), fs(260))
        head = ttk.Frame(r)
        head.grid(row=0, column=0, sticky='ew')
        top = ttk.Frame(head, padding=(6, 6, 6, 0))          # первая строка: файл, отрезок, воспроизведение
        top.pack(fill='x')
        icon_button(top, 'open', tr('build_ui.1'), self.open_file, tr('build_ui.2')).pack(side='left')
        # запись с микрофона: кнопка и выбор источника — в одной строке с выбором файла
        self.mic_btn = icon_button(top, 'mic', tr('mic.tip'), self.toggle_mic, tr('mic.btn'))
        self.mic_btn.pack(side='left', padx=(6, 0))
        self.mic_codes, self.mic_labels = [], []
        self.mic_var = tk.StringVar()
        self.mic_cmb = ttk.Combobox(top, textvariable=self.mic_var, state='readonly', width=18, postcommand=self._mic_refresh)
        self.mic_cmb.pack(side='left', padx=(4, 0))
        self.mic_cmb.tooltip = Tooltip(self.mic_cmb, tr('mic.src_tip'))
        self.mic_cmb.bind('<<ComboboxSelected>>', lambda _e: self._mic_pick())
        self._mic_refresh()
        self.file_lbl = ttk.Label(top, text=tr('build_ui.3'), width=24)
        self.file_lbl.pack(side='left', padx=6)
        ttk.Label(top, text=tr('build_ui.4')).pack(side='left')
        self.start_var = tk.StringVar()
        ttk.Entry(top, width=6, textvariable=self.start_var).pack(side='left', padx=(2, 8))
        ttk.Label(top, text=tr('build_ui.5')).pack(side='left')
        self.dur_var = tk.StringVar()
        ttk.Entry(top, width=6, textvariable=self.dur_var).pack(side='left', padx=(2, 2))
        ttk.Label(top, text=tr('build_ui.6'), foreground=HINT_COLOR).pack(side='left', padx=(0, 10))
        try:
            self._edge_off = ttk.Style().lookup('TFrame', 'background') or self.root.cget('background')
        except tk.TclError:
            self._edge_off = self.root.cget('background')
        self.play_edge = tk.Frame(top, background=self._edge_off, padx=2, pady=2)      # зелёный ободок — идёт воспроизведение
        self.play_edge.pack(side='left', padx=2)
        icon_button(self.play_edge, 'play', tr('build_ui.7'), self.play, tr('build_ui.8')).pack()
        self.root.after(300, self._play_glow)
        icon_button(top, 'stop', tr('build_ui.9'), self.stop, tr('build_ui.10')).pack(side='left', padx=2)
        top2 = ttk.Frame(head, padding=(6, 4, 6, 6))         # вторая строка: режимы и окна (в одну строку не помещались)
        top2.pack(fill='x')
        self.bypass = tk.BooleanVar(value=False)
        bc = ttk.Checkbutton(top2, text=tr('build_ui.11'), variable=self.bypass, command=self.on_changed)
        bc.pack(side='left', padx=(0, 4))
        self.lvl = tk.BooleanVar(value=True)           # честное сравнение «было / стало»: громкость обоих вариантов выравнивается
        lc = ttk.Checkbutton(top2, text=tr('lvl.match'), variable=self.lvl, command=self.on_changed)
        lc.pack(side='left', padx=(8, 4))
        lc.tooltip = Tooltip(lc, tr('lvl.tip'))
        self.auto = tk.BooleanVar(value=True)
        ac = ttk.Checkbutton(top2, text=tr('build_ui.12'), variable=self.auto)
        ac.pack(side='left', padx=(8, 0))
        for w, key in ((bc, 'build_ui.11'), (lc, 'lvl.match'), (ac, 'build_ui.12')):
            self._fix_width(w, key)          # ширина по самому длинному переводу: при смене языка соседние элементы не сдвигаются
        icon_button(top2, 'wave', tr('build_ui.13'), self.toggle_vsig, tr('build_ui.14')).pack(side='left', padx=(16, 4))
        icon_button(top2, 'save', tr('build_ui.15'), self.save_result,
                    tr('build_ui.16')).pack(side='left', padx=4)
        self.abx_btn = tk.Button(top2, text=tr('abx.btn'), command=self.toggle_abx)
        self.abx_btn.pack(side='left', padx=4)
        self.abx_btn.tooltip = Tooltip(self.abx_btn, tr('abx.tip'))
        self._abx_bg, self._abx_fg = self.abx_btn.cget('background'), self.abx_btn.cget('foreground')
        gs = icon_button(top2, 'graph_save', tr('gt.save_tip'), lambda: self.gpanel and self.gpanel.save_json(), tr('gt.save'))
        gs.pack(side='left', padx=(16, 0))
        gl = icon_button(top2, 'graph_load', tr('gt.load_tip'), lambda: self.gpanel and self.gpanel.load_json_file(), tr('gt.load'))
        gl.pack(side='left', padx=(2, 4))
        self.graph_btns = [gs, gl]
        for b in self.graph_btns:
            b.configure(state='disabled')          # доступны только в режиме «Шаблон»
        self.fav_btn = icon_button(top2, 'star', tr('pre.fav_button_tip'), self.toggle_fav, tr('pre.fav_title'))
        self.fav_btn.pack(side='left', padx=(16, 4))
        icon_button(top2, 'presets', tr('pre.bank_button_tip'), self.open_presets, tr('pre.win_title')).pack(side='left', padx=4)
        r.bind('<F3>', lambda _e: self.toggle_vsig())
        r.bind('<F2>', lambda _e: self.open_settings())
        r.bind('<F1>', lambda _e: self.open_manual())
        icon_button(top2, 'settings', tr('settings.button_tip'), self.open_settings,
                    tr('settings.button')).pack(side='right', padx=(4, 0))
        icon_button(top2, 'help', tr('manual.button_tip'), self.open_manual,
                    tr('manual.button')).pack(side='right', padx=(4, 0))
        self.lang_labels = {c: c.upper() for c in LANGUAGES}   # выбор языка: выпадающий список
        self.lang_var = tk.StringVar(value=self.lang_labels.get(LANG, LANG))
        cb = ttk.Combobox(top2, textvariable=self.lang_var, values=list(self.lang_labels.values()), state='readonly',
                          width=max([len(v) for v in self.lang_labels.values()] + [3]))
        cb.pack(side='right', padx=(12, 6))
        cb.bind('<<ComboboxSelected>>', lambda _e: self.set_lang(
            next((c for c, v in self.lang_labels.items() if v == self.lang_var.get()), LANG)))
        cb.tooltip = Tooltip(cb, tr('lang.tip') % LANGUAGES.get(LANG, LANG))

        bottom = ttk.Frame(r, padding=6)
        bottom.grid(row=2, column=0, sticky='ew')
        ttk.Label(bottom, text=tr('build_ui.17'), font=bold).pack(anchor='w')
        self.out = tk.Text(bottom, width=20, height=3, wrap='word')
        self.out.pack(fill='x', pady=2)
        brow = ttk.Frame(bottom)
        brow.pack(fill='x')
        icon_button(brow, 'copy', tr('build_ui.18'), lambda: self.copy(self.chain_string()),
                    tr('build_ui.19')).pack(side='left')
        icon_button(brow, 'terminal', tr('build_ui.20'), self.copy_cmd,
                    tr('build_ui.21')).pack(side='left', padx=6)
        icon_button(brow, 'save_chain', tr('build_ui.22'),
                    self.save_chain_file, tr('build_ui.23')).pack(side='left')
        icon_button(brow, 'load_chain', tr('build_ui.24'), self.load_chain_file,
                    tr('build_ui.25')).pack(side='left', padx=6)
        # кнопка журнала — крайняя справа; цвет = важность последнего сообщения
        # кнопка обычная, как остальные; цвет показывает только ободок (рамка-подсветка вокруг неё)
        self.log_edge = tk.Frame(brow, background=LOG_EDGE['ok'], padx=2, pady=2)
        self.log_edge.pack(side='right')
        self.log_btn = icon_button(self.log_edge, 'log', '', self.toggle_log, tr('log.title'))
        self.log_btn.pack()
        self.status = tk.StringVar(value=tr('build_ui.26'))
        ttk.Label(brow, textvariable=self.status, foreground=STATUS_COLOR).pack(side='left', padx=12)
        self.log_update()

        pw = ttk.PanedWindow(r, orient='horizontal')
        pw.grid(row=1, column=0, sticky='nsew', padx=6)
        self.pw = pw
        r.after(250, self._set_sashes)
        for seq in ('<B1-Motion>', '<ButtonRelease-1>', '<Configure>'):
            pw.bind(seq, lambda _e: self.root.after_idle(self._clamp_sashes), add='+')

        # левая колонка — все фильтры
        left = ttk.Frame(pw)
        pw.add(left, weight=2)
        self.count_lbl = ttk.Label(left, text=tr('build_ui.27'), font=bold)
        self.count_lbl.pack(anchor='w')
        self.search = tk.StringVar()
        self.search.trace_add('write', lambda *a: self.refilter())
        self.search_entry = ttk.Entry(left, textvariable=self.search)
        self.search_entry.pack(fill='x', pady=2)
        self.only_ok = tk.BooleanVar(value=True)       # режим «Шаблон»: показывать только фильтры, подходящие для выбранного блока
        self.only_cb = ttk.Checkbutton(left, text=tr('gt.only_ok'), variable=self.only_ok, command=self.refilter)
        self.only_cb.tip = Tooltip(self.only_cb, tr('gt.only_ok_tip'))
        self.only_cb.pack(anchor='w', after=self.search_entry)        # полочка есть всегда (геометрия не меняется); активна, только когда есть запрещённые
        self.only_cb.configure(state='disabled')
        self.add_btn = icon_button(left, 'add', tr('build_ui.28'), self.add_selected, tr('build_ui.29'))
        self.add_btn.pack(side='bottom', fill='x', pady=2)
        lf = ttk.Frame(left)
        lf.pack(fill='both', expand=True)
        self.lb = tk.Listbox(lf, width=12, height=4, exportselection=False, activestyle='dotbox')
        sb = ttk.Scrollbar(lf, command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.lb.bind('<<ListboxSelect>>', self.on_lb_select)
        self.lb.bind('<Double-Button-1>', self.add_selected)
        self.lb.bind('<Return>', self.add_selected)

        # средняя колонка — цепочка и импорт
        mid = ttk.Frame(pw)
        pw.add(mid, weight=2)
        hdr = ttk.Frame(mid)
        hdr.pack(side='top', fill='x')
        self.mode_var = tk.StringVar(value='chain')
        for val, key in (('chain', 'gt.mode_chain'), ('tpl', 'gt.mode_tpl')):
            rb = ttk.Radiobutton(hdr, text=tr(key), value=val, variable=self.mode_var, style='Toolbutton',
                                 command=lambda: self.set_mode(self.mode_var.get()))
            rb.pack(side='left', padx=(0, 2))
            rb.tip = Tooltip(rb, tr(key + '_tip'))
        # патронташ: A B C D и кнопка записи; левый щелчок — включить, правый — назначить пресет
        self.rec_btn = tk.Button(hdr, text='●', width=2, foreground=ICON_RED, command=self.toggle_rec)
        self._btn_bg = self.rec_btn.cget('background')
        self.rec_btn.pack(side='right', padx=(6, 0))
        self.rec_btn.tip = Tooltip(self.rec_btn, tr('pre.rec_tip'))
        self.belt_btns = [None] * BELT_SIZE
        for i in reversed(range(BELT_SIZE)):
            b = tk.Button(hdr, text=BELT_LETTERS[i], width=2, font=bold, command=lambda i=i: self.belt_press(i))
            b.pack(side='right', padx=1)
            b.tip = Tooltip(b, '')
            bind_right(b, lambda e, i=i: self.slot_menu('belt', i, e))
            self.belt_btns[i] = b
        if self.gm is not None:
            try:
                import ffmpeg_filter_lab_graph_tk as _gt
                self.gpanel = _gt.GraphPanel(self, mid)
                self.gpanel.frame.pack(side='top', fill='x', pady=(2, 0))
            except Exception as e:      # noqa: BLE001 — панель необязательна: без неё остаётся обычная цепочка
                self.gpanel = None
                self._init_log = getattr(self, '_init_log', []) + ['graph panel: %s' % e]
        # Нижние блоки закрепляем первыми (снизу вверх), чтобы при нехватке места
        # сжималось дерево цепочки, а не обрезались подписи и кнопки.
        ib = ttk.Frame(mid)
        ib.pack(side='bottom', fill='x')
        icon_button(ib, 'replace', tr('build_ui.31'), lambda: self.do_import(True),
                    tr('build_ui.32')).pack(side='left')
        icon_button(ib, 'append', tr('build_ui.33'), lambda: self.do_import(False),
                    tr('build_ui.34')).pack(side='left', padx=6)
        self.imp = tk.Text(mid, width=12, height=4, wrap='word')
        self.imp.pack(side='bottom', fill='x', pady=2)
        ttk.Label(mid, text=tr('build_ui.35'), font=bold).pack(side='bottom', anchor='w', pady=(10, 0))
        cb = ttk.Frame(mid)
        cb.pack(side='bottom', fill='x')
        for icon, tip, cmd in (('up', tr('build_ui.36'), lambda: self.move(-1)),
                               ('down', tr('build_ui.37'), lambda: self.move(1)),
                               ('toggle', tr('build_ui.38'), self.toggle_sel),
                               ('delete', tr('build_ui.39'), self.delete_sel),
                               ('clear', tr('build_ui.40'), self.clear_chain)):
            icon_button(cb, icon, tip, cmd).pack(side='left', padx=1)
        self.tree = ttk.Treeview(mid, columns=('on', 'name'), show='headings', selectmode='browse', height=4)
        self.tree.heading('on', text=tr('build_ui.41'))
        self.tree.heading('name', text=tr('build_ui.42'))
        self.tree.column('on', width=44, anchor='center', stretch=False)
        self.tree.column('name', width=fs(100), stretch=True)
        self.tree.pack(side='top', fill='both', expand=True, pady=2)
        self.tree.bind('<<TreeviewSelect>>', self.on_tree_select)
        self.tree.bind('<Button-1>', self.on_tree_click)

        # правая колонка — параметры выбранного фильтра
        right = ttk.Frame(pw)
        pw.add(right, weight=4)
        ttk.Label(right, text=tr('build_ui.43'), font=bold).pack(anchor='w')
        self.params = ScrollFrame(right)
        self.params.outer.pack(fill='both', expand=True)

    def _set_sashes(self):
        try:
            self.root.update_idletasks()
            w = self.pw.winfo_width()
            if w > 200:
                self.pw.sashpos(0, int(w * 0.20))
                self.pw.sashpos(1, int(w * 0.45))
            self._clamp_sashes()
        except Exception:
            pass

    def mid_min_width(self):
        """Наименьшая ширина колонки «Цепочка» — ширина десяти кнопок патронташа (A B C D, запись…) в ряд."""
        try:
            self.root.update_idletasks()
            bw = max(b.winfo_reqwidth() for b in self.belt_btns + [self.rec_btn]) + 2 * 2
            return max(10 * bw, 120)
        except Exception:       # noqa: BLE001
            return 0

    def _clamp_sashes(self, _e=None):
        """Не даём уменьшить колонку «Цепочка» меньше десяти кнопок: ни перетаскиванием границы, ни сжатием окна."""
        if getattr(self, '_clamping', False):
            return
        self._clamping = True
        try:
            need = self.mid_min_width()
            w = self.pw.winfo_width()
            if need <= 0 or w <= 200:
                return
            s0, s1 = self.pw.sashpos(0), self.pw.sashpos(1)
            if s1 - s0 >= need:
                return
            right_min = fs(160)
            s1 = max(s1, s0 + need)
            if s1 > w - right_min:                      # не хватает места справа — сдвигаем левую границу влево
                s1 = max(need, w - right_min)
                s0 = max(0, s1 - need)
                self.pw.sashpos(0, s0)
            self.pw.sashpos(1, s1)
        except Exception:       # noqa: BLE001
            pass
        finally:
            self._clamping = False

    # ---- служебное ------------------------------------------------------------
    def log(self, text, info=False, level=None):
        """Сообщение в журнал. Важность: info=True — «нормально» (зелёный), строка с ⚠ или level='warn' — «обратить внимание»
        (жёлтый), остальное — ошибка (красный). Цвет кнопки журнала показывает важность последнего сообщения."""
        it = self.logbook.add(text, info, level)
        if self.logwin is not None and self.logwin.alive:
            self.logwin.append(it)
        self.log_update()

    def log_update(self):
        b = getattr(self, 'log_btn', None)
        if b is None:
            return
        lvl = self.logbook.last_level()
        try:
            self.log_edge.configure(background=LOG_EDGE[lvl])
        except tk.TclError:
            pass
        b.tooltip.text = self.logbook.tip()

    def log_clear(self):
        self.logbook.clear()
        self.log_update()

    def toggle_log(self):
        if self.logwin is not None and self.logwin.alive:
            self.logwin.close()
            return
        self.logwin = LogWindow(self)

    def copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.set(tr('copy.1'))

    def copy_cmd(self):
        name = os.path.basename(self.input) if self.input else 'input.wav'
        chain = self.chain_string()
        af = ' -af ' + shlex.quote(chain) if chain else ''
        self.copy('ffmpeg -i %s%s output.wav' % (shlex.quote(name), af))

    def _poll(self):
        try:
            while True:
                try:
                    kind, payload = self.q.get_nowait()
                except queue.Empty:
                    break
                try:
                    if kind == 'specs':
                        self._on_specs(payload)
                    elif kind == 'ladspa':
                        self._on_ladspa(*payload)
                    elif kind == 'lv2':
                        self._on_lv2(*payload)
                    elif kind == 'restore':
                        self._restore_state()
                    elif kind == 'log':
                        self.log(payload)
                    elif kind == 'status':
                        self.status.set(payload)
                    elif kind == 'mic':
                        self._on_mic(payload)
                    elif kind == 'lvl':
                        self._on_lvl(payload)
                except Exception as e:      # noqa: BLE001 — ошибка одного обработчика не должна останавливать цикл
                    import traceback
                    try:
                        self.log(tr('poll.1') % (kind, e, traceback.format_exc()))
                    except Exception:       # noqa: BLE001
                        pass
        finally:
            self.root.after(120, self._poll)

    def _load_specs_thread(self):
        try:
            vf = tool_version(self.ff)
            vp = tool_version(self.fp) if self.fp else None
            self.ff_ver = vf
            self.ver_text = 'ffmpeg %s' % (vf or '?') + (' · ffplay %s' % vp if self.fp else tr('load_specs_thread.1'))
            if vf and vp and vf.split('.')[:2] != vp.split('.')[:2]:
                self.q.put(('log', tr('load_specs_thread.2') % (vf, vp)))
            specs = load_specs(self.ff)
            self.q.put(('specs', specs))
            if not specs:
                raw = '\n'.join(getattr(list_audio_filters, 'raw', '').splitlines()[:14])
                self.q.put(('log', tr('specs.empty') % (getattr(list_audio_filters, 'seen', 0), raw)))
            elif load_specs.failed:
                self.q.put(('log', tr('specs.failed') % (len(load_specs.failed), '; '.join('%s (%s)' % f for f in load_specs.failed[:3]))))
        except Exception as e:      # noqa: BLE001
            self.q.put(('log', tr('load_specs_thread.3') % e))
            return
        try:
            dirs, missing = ladspa_dirs(LADSPA_CLI)
            if missing:
                self.q.put(('log', tr('load_specs_thread.4') + ', '.join(missing)))
            if dirs:
                os.environ['LADSPA_PATH'] = ':'.join(dirs)      # чтобы ffmpeg/ffplay находили библиотеки и по имени
            lspecs, st = scan_ladspa(self.ff, dirs)
            self.q.put(('ladspa', (lspecs, st, dirs)))
        except Exception as e:      # noqa: BLE001
            self.q.put(('log', tr('load_specs_thread.5') % e))
        try:
            dirs, missing = lv2_dirs(LV2_CLI)
            if missing:
                self.q.put(('log', tr('load_specs_thread.6') + ', '.join(missing)))
            if dirs:
                os.environ['LV2_PATH'] = ':'.join(dirs)         # чтобы ffmpeg/ffplay находили те же пакеты
            lspecs, st = scan_lv2(self.ff, dirs)
            self.q.put(('lv2', (lspecs, st, dirs)))
        except Exception as e:      # noqa: BLE001
            self.q.put(('log', tr('load_specs_thread.7') % e))
        self.q.put(('restore', None))

    def _on_specs(self, specs):
        self.specs = specs
        self.refilter()
        self.status.set(tr('on_specs.1') % (self.ver_text, len(specs)))

    def _on_ladspa(self, lspecs, st, dirs):
        self.specs.update(lspecs)
        self.refilter()
        if st['no_filter']:
            self.log(tr('on_ladspa.1'))
        elif not st['libs']:
            self.log(tr('on_ladspa.2') % (', '.join(dirs) or tr('on_ladspa.3')), info=True)
        else:
            msg = tr('on_ladspa.4') % (st['plugins'], st['libs'])
            if st['skipped']:
                msg += tr('on_ladspa.5') % st['skipped']
            if st['failed']:
                msg += tr('on_ladspa.6') + ', '.join(st['failed'][:8]) + ('…' if len(st['failed']) > 8 else '')
            self.log(msg + '.', info=True)
            self._counts_status()

    def _counts_status(self):
        nl = sum(1 for n in self.specs if n.startswith('ladspa:'))
        n2 = sum(1 for n in self.specs if n.startswith('lv2:'))
        extra = ''.join(', %s: %d' % (lbl, k) for lbl, k in (('LADSPA', nl), ('LV2', n2)) if k)
        self.status.set(tr('counts_status.1') % (self.ver_text, len(self.specs), (tr('counts_status.2') + extra[1:] + ')') if extra else ''))

    def _on_lv2(self, lspecs, st, dirs):
        self.specs.update(lspecs)
        self.refilter()
        if st['no_filter']:
            self.log(tr('on_lv2.1'))
            return
        if not st['bundles']:
            self.log(tr('on_lv2.2')
                     % (', '.join(dirs) or tr('on_ladspa.3')))
            return
        msg = tr('on_lv2.3') % (st['plugins'], st['bundles'])
        if st['skipped']:
            msg += tr('on_lv2.4') % st['skipped']
        if st['unsupported']:
            msg += tr('on_lv2.5') % (
                len(st['unsupported']), ', '.join(x.split(' ')[0].split(':')[-1] for x in st['unsupported'][:6]))
        if st['unreadable']:
            msg += tr('on_lv2.6') + ', '.join(st['unreadable'][:8])
        if st['parse_errors']:
            msg += tr('on_lv2.7') % st['parse_errors']
        self.log(msg + '.', info=True)
        self._counts_status()

    def refilter(self):
        q = self.search.get().strip().lower()
        grp = lambda n: 1 if n.startswith('ladspa:') else 2 if n.startswith('lv2:') else 0      # noqa: E731
        bad = self.gpanel.forbidden() if self.gpanel else {}          # фильтры, запрещённые в выбранном блоке шаблона (имя -> причина)
        self.lb_bad = bad
        hide = bool(bad) and self.only_ok.get()
        self.names = [n for n in sorted(self.specs, key=lambda n: (grp(n), n))
                      if (not q or q in n.lower() or q in self.specs[n].desc.lower()) and not (hide and n in bad)]
        self.lb.delete(0, 'end')
        bg = self.lb.cget('background')
        for i, n in enumerate(self.names):
            self.lb.insert('end', ('⊘ ' if n in bad else '') + '%s — %s' % (n, self.specs[n].desc))
            if n in bad:                # «неактивный» пункт: серый, без видимого выделения; добавление отклоняется
                try:
                    self.lb.itemconfigure(i, foreground=HINT_COLOR, selectforeground=HINT_COLOR, selectbackground=bg)
                except tk.TclError:
                    pass
        if self.gpanel:
            self.only_cb.configure(state='normal' if bad else 'disabled')
            self.on_lb_select()
        self.count_lbl.configure(text=tr('refilter.1') % len(self.names))

    # ---- файл и воспроизведение -------------------------------------------------
    def open_file(self):
        p = filedialog.askopenfilename(filetypes=[
            (tr('open_file.1'), '*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.wma *.mp4 *.mkv *.webm'),
            (tr('open_file.2'), '*.*')])
        if p:
            self.set_input(p)

    # ---- запись с микрофона --------------------------------------------------------------------
    def _mic_refresh(self):
        """Список источников (заново при каждом открытии списка); выбранный запоминается в настройках."""
        src = mic_sources()
        self.mic_codes, self.mic_labels = [c for c, _ in src], [t for _, t in src]
        self.mic_cmb.configure(values=self.mic_labels)
        cur = CFG.get('mic_source', '')
        self.mic_var.set(self.mic_labels[self.mic_codes.index(cur)] if cur in self.mic_codes else self.mic_labels[0])

    def _mic_pick(self):
        try:
            CFG['mic_source'] = self.mic_codes[self.mic_labels.index(self.mic_var.get())]
            save_settings()
        except (ValueError, OSError) as e:
            self.log(tr('lang.save_failed') % e)

    def _mic_icon(self, rec):
        img = icon_image('stop' if rec else 'mic')
        if img is not None:
            self.mic_btn.configure(image=img)
            self.mic_btn.image = img
        self.mic_btn.tooltip.text = tr('mic.tip_stop') if rec else tr('mic.tip')

    def toggle_mic(self):
        """Первый щелчок — запись (длительность — настройка mic_seconds), повторный — досрочная остановка."""
        if self.mic.running():
            self.mic.stop()
            return
        if not self.ff:
            self.log(tr('play.2'))
            return
        self.player.stop()                                  # воспроизведение глушим, чтобы микрофон не писал колонки
        try:
            os.makedirs(RECORDINGS_DIR, exist_ok=True)
        except OSError:
            pass
        sec = int(CFG.get('mic_seconds', 10))
        out = os.path.join(RECORDINGS_DIR, time.strftime('mic_%Y%m%d_%H%M%S.wav'))
        self.mic.start(CFG.get('mic_source', ''), sec, out)
        self._mic_icon(True)
        self.status.set(tr('mic.recording') % sec)

    def _on_mic(self, payload):
        ok, msg, path = payload
        self._mic_icon(False)
        if not ok:
            self.log(tr('mic.fail') + msg)
            self.status.set(tr('mic.failed'))
            return
        self.set_input(path)
        self.status.set(tr('mic.done') % os.path.basename(path))
        if self.fp:
            self.play()

    def set_input(self, path):
        self.input = os.path.abspath(path)
        self._clip_key = None
        self.file_lbl.configure(text=os.path.basename(path))
        self.status.set(tr('set_input.1'))

    def prepare_source(self):
        s = to_number(self.start_var.get()) or 0
        d = to_number(self.dur_var.get())
        if not s and not d:
            return self.input
        key = (self.input, s, d)
        if key == self._clip_key and self._clip_path and os.path.exists(self._clip_path):
            return self._clip_path
        out = os.path.join(self.tmpdir, 'clip_%d.wav' % int(time.time() * 1000))
        cmd = [self.ff, '-y', '-hide_banner', '-loglevel', 'error', '-ss', str(s)]
        if d:
            cmd += ['-t', str(d)]
        cmd += ['-i', self.input, '-vn', '-c:a', 'pcm_s16le', out]
        rc, msg = run(cmd)
        if rc != 0:
            self.log(tr('prepare_source.1') + msg)
            return None
        self._clip_key, self._clip_path = key, out
        return out

    def duration_of(self, path):
        if path not in self._durs:
            d = None
            probe = self.probe
            if probe:
                _, out = run([probe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path])
                d = to_number(out.strip().splitlines()[-1]) if out.strip() else None
            self._durs[path] = d
        return self._durs[path]

    def play(self, resume=False):
        """resume=True — перезапуск после правки: продолжить примерно с того же места."""
        self._restart_id = None
        if not self.input:
            self.status.set(tr('play.1'))
            return
        if not self.fp:
            self.log(tr('play.2'))
            return
        src = self.prepare_source()
        if not src:
            return
        if self.gpanel and not self.gpanel.allow_run():
            return
        full = self.chain_string()                      # то, как звучит «обработанное»
        byp = self.bypass.get()
        chain = '' if byp else full
        lsig = full if (self.lvl.get() and full) else None
        gain = 0.0
        if lsig:                                        # выравнивание громкости: нужны измерения оригинала и обработанного
            g = self.level_gains(src, full)
            if g is None:                               # меряем в фоне; звук (пере)запустится, когда измерение будет готово
                self._lvl_want, self._lvl_resume = (src, full), resume
                self.status.set(tr('lvl.measuring'))
                return
            gain = g[0] if byp else g[1]
        af, extra = apply_gain(chain, gain)
        base = [self.fp, '-hide_banner', '-loglevel', 'error', '-nodisp'] + extra
        tail = (['-af', af] if af else []) + ['-i', src]
        loop_args = base + ['-loop', '0'] + tail
        pos, dur = 0.0, self.duration_of(src)
        if resume and self._t0 and dur and self.player.running():
            pos = (time.time() - self._t0) % dur
        if pos > 0.05:
            # доиграть хвост с позиции pos один раз, затем обычный цикл с начала
            self.player.start(base + ['-autoexit', '-ss', '%.3f' % pos] + tail, followup=loop_args)
        else:
            pos = 0.0
            self.player.start(loop_args)
        self._t0 = time.time() - pos
        self._sig = (chain, src)
        self._lvl_sig = lsig
        txt = tr('play.3') if not chain else tr('play.4')
        if gain:
            txt += ' · ' + tr('lvl.gain') % gain
        self.status.set(txt)

    # ---- выравнивание громкости «было / стало» ----------------------------------------
    def _lvl_keys(self, src, full):
        try:
            mt = os.path.getmtime(src)
        except OSError:
            mt = 0
        return ('o', src, mt), ('p', src, mt, full)

    def level_gains(self, src, full):
        """(поправка для оригинала, для обработанного) в дБ, обе ≤ 0; None — измерения ещё нет (запущено в фоне)."""
        ko, kp = self._lvl_keys(src, full)
        if ko in self._lvl and kp in self._lvl:
            lo, lp = self._lvl[ko], self._lvl[kp]
            if (lo is None or lp is None) and (ko, kp) not in self._lvl_warned:
                self._lvl_warned.add((ko, kp))
                self.log(tr('lvl.fail'))
            return level_gain(lo, lp)
        if (src, full) not in self._lvl_busy:
            if len(self._lvl) > 400:
                self._lvl.clear()
            self._lvl_busy.add((src, full))
            threading.Thread(target=self._lvl_work, args=(src, full), daemon=True).start()
        return None

    def _lvl_work(self, src, full):
        ko, kp = self._lvl_keys(src, full)
        try:
            if ko not in self._lvl:
                self._lvl[ko] = measure_lufs(self.ff, src, '', self.tmpdir)
            if kp not in self._lvl:
                self._lvl[kp] = measure_lufs(self.ff, src, full, self.tmpdir)
        except BaseException:       # noqa: BLE001 — измерение необязательно: при сбое просто играем без выравнивания
            self._lvl.setdefault(ko, None)
            self._lvl.setdefault(kp, None)
        finally:
            self._lvl_busy.discard((src, full))
            self.q.put(('lvl', (src, full)))

    def _on_lvl(self, key):
        """Измерение готово: если звук ждал именно его (и его не остановили), запускаем с поправкой."""
        if key == self._lvl_want:
            self._lvl_want = None
            self.play(resume=self._lvl_resume)

    def _play_glow(self):
        try:
            self.play_edge.configure(background=PLAY_EDGE if self.player.running() else self._edge_off)
            self.root.after(200, self._play_glow)
        except tk.TclError:
            pass                                    # окно закрыто

    def stop(self):
        self._lvl_want = None
        self.player.stop()
        self.status.set(tr('stop.1'))

    def on_changed(self, *_):
        self.update_output()
        if self.auto.get() and self.player.running():
            full = self.chain_string()
            chain = '' if self.bypass.get() else full
            lsig = full if (self.lvl.get() and full) else None
            if self._sig and self._sig[0] == chain and self._lvl_sig == lsig:
                return          # звучащая цепочка (и цепочка, по которой выровнена громкость) не изменилась — перезапуск не нужен
            if self._restart_id:
                self.root.after_cancel(self._restart_id)
            self._restart_id = self.root.after(400, lambda: self.play(resume=True))

    def ff_major(self):
        v = getattr(self, 'ff_ver', None) or ''
        m = re.match(r'[nN]?(\d+)\.', v)
        return int(m.group(1)) if m else None

    def save_chain_file(self):
        """Файл для ffmpeg: -filter_script:a (до 6.x) или -/filter:a (7.0+). Все параметры — явно."""
        insts = [i for i in self.eff_insts() if i.enabled]
        graph = self.graph_active()
        if graph and self.gpanel and not self.gpanel.allow_run():
            return
        if not insts and not graph:
            self.status.set(tr('save_chain_file.1'))
            return
        path = filedialog.asksaveasfilename(
            initialdir=FILTERS_DIR, defaultextension='.txt', initialfile='filters.txt',
            filetypes=[(tr('save_chain_file.2'), '*.txt'), (tr('open_file.2'), '*.*')])
        if not path:
            return
        text = (self.chain_string() if graph else chain_string(insts, full=True, sep=',\n')) + '\n'
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
        except OSError as e:
            self.log(tr('save_chain_file.3') % e)
            return
        q = shlex.quote(path)
        major = self.ff_major()
        new_opt = '-/filter:a %s' % q               # ffmpeg 7.0+
        old_opt = '-filter_script:a %s' % q         # ffmpeg до 7.x (в 7.x помечен устаревшим)
        if major is not None and major >= 7:
            use = 'ffmpeg -i in.wav %s out.wav' % new_opt
            use += tr('save_chain_file.4')
        elif major is not None:
            use = 'ffmpeg -i in.wav %s out.wav' % old_opt
        else:
            use = tr('save_chain_file.5') % old_opt
        self.status.set(tr('save_chain_file.6') + path)
        if any(i.spec.lv2 for i in insts):
            use += (tr('save_chain_file.7') % (shlex.quote(':'.join(lv2_dirs(LV2_CLI)[0])), use.split('    (')[0]))
        self.log(tr('save_chain_file.8')
                 % (path, len(insts), use), info=True)

    def load_chain_file(self):
        path = filedialog.askopenfilename(initialdir=FILTERS_DIR, filetypes=[(tr('save_chain_file.2'), '*.txt *.ffscript'), (tr('open_file.2'), '*.*')])
        if not path:
            return
        try:
            with open(path, encoding='utf-8') as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            self.log(tr('load_chain_file.1') % e)
            return
        self.imp.delete('1.0', 'end')
        self.imp.insert('1.0', text.strip())
        self.do_import(True)

    def save_result(self):
        if not self.input:
            self.status.set(tr('play.1'))
            return
        if self.gpanel and not self.gpanel.allow_run():
            return
        base = os.path.splitext(os.path.basename(self.input))[0]
        path = filedialog.asksaveasfilename(
            defaultextension='.wav', initialfile=base + '_fx.wav',
            filetypes=[('WAV', '*.wav'), ('FLAC', '*.flac'), ('MP3', '*.mp3'), ('OGG', '*.ogg'), (tr('save_result.1'), '*.*')])
        if not path:
            return
        cmd = [self.ff, '-y', '-hide_banner', '-loglevel', 'error', '-i', self.input, '-vn']
        chain = self.chain_string()
        if chain:
            cmd += ['-af', chain]
        cmd.append(path)
        self.status.set(tr('save_result.2'))

        def work():
            rc, msg = run(cmd, timeout=3600)
            self.q.put(('status', tr('work.1') + path) if rc == 0 else ('log', tr('work.2') + msg))
        threading.Thread(target=work, daemon=True).start()

    # ---- цепочка ------------------------------------------------------------------
    def update_output(self):
        self.belt_refresh()
        self.out.delete('1.0', 'end')
        self.out.insert('1.0', self.chain_string() or tr('on_result.2'))
        if self.gpanel:
            self.gpanel.refresh()
        self._vs_hook()

    def _vs_hook(self):
        if self.vsig and self.vsig.alive:
            self.vsig.request()

    @staticmethod
    def _fix_width(w, key):
        """Ширина флажка (в символах) по самому длинному тексту среди всех языков (ключ key файла переводов)."""
        f = tkfont.nametofont('TkDefaultFont')
        longest = max([f.measure(v) for v in _TR.get(key, {}).values() if v] + [f.measure(w.cget('text'))])
        w.configure(width=int(math.ceil(longest / float(max(1, f.measure('0'))))) + 3)

    def toggle_abx(self):
        """Кнопка «ABX» вдавлена и подсвечена, пока окно теста открыто; повторное нажатие ничего не делает."""
        if self.abx and self.abx.alive:
            return                          # окно уже открыто: повторное нажатие ничего не делает
        self.abx = AbxWindow(self)
        self.abx_refresh()

    def abx_refresh(self):
        b = getattr(self, 'abx_btn', None)
        if b is None:
            return
        on = bool(self.abx and self.abx.alive)
        b.configure(relief='sunken' if on else 'raised', background=BELT_ON_BG if on else self._abx_bg,
                    foreground='#000000' if on else self._abx_fg)

    def toggle_vsig(self):
        if self.vsig and self.vsig.alive:
            self.vsig.close()
            return
        if not self.ff:
            self.status.set(tr('toggle_vsig.1'))
            return
        try:
            self.vsig = SignalWindow(self)
        except Exception as e:      # noqa: BLE001 — показать причину в журнале, а не потерять в консоли
            import traceback
            self.vsig = None
            self.log(tr('toggle_vsig.2') % (e, traceback.format_exc()))
            self.status.set(tr('toggle_vsig.3'))

    def refresh_chain(self, select=None):
        self.tree.delete(*self.tree.get_children())
        for i, inst in enumerate(self.chain):
            self.tree.insert('', 'end', iid=str(i),
                             values=('✓' if inst.enabled else '✗', '%d. %s' % (i + 1, inst.spec.name)))
        if select is not None and 0 <= select < len(self.chain):
            self.tree.selection_set(str(select))
        else:
            self.params.clear()
        self.update_output()

    def selected_index(self):
        s = self.tree.selection()
        return int(s[0]) if s else None

    def block_reason(self, name):
        """Причина, по которой фильтр нельзя поставить в выбранный блок шаблона (или '')."""
        return getattr(self, 'lb_bad', {}).get(name, '') if self.gpanel else ''

    def on_lb_select(self, _e=None):
        """Кнопка «Добавить» неактивна, пока выделен фильтр, запрещённый для блока; причина пишется в строку состояния."""
        sel = self.lb.curselection()
        why = self.block_reason(self.names[sel[0]]) if sel and sel[0] < len(self.names) else ''
        try:
            self.add_btn.configure(state='disabled' if why else 'normal')
        except tk.TclError:
            pass
        if why:
            self.status.set(why)

    def add_selected(self, _e=None):
        sel = self.lb.curselection()
        if not sel:
            return
        why = self.block_reason(self.names[sel[0]])
        if why:
            self.status.set(why)
            return
        self.chain.append(Inst(self.specs[self.names[sel[0]]]))
        self.refresh_chain(select=len(self.chain) - 1)
        self.on_changed()

    def on_tree_select(self, _e=None):
        i = self.selected_index()
        if i is not None and i < len(self.chain):
            self.build_params(self.chain[i])
            if self.vsig and self.vsig.alive and self.vsig.scope.get() == 'sel':
                self.vsig.request()

    def on_tree_click(self, e):
        if self.tree.identify_region(e.x, e.y) == 'cell' and self.tree.identify_column(e.x) == '#1':
            iid = self.tree.identify_row(e.y)
            if iid:
                if not self.chain[int(iid)].enabled and self.block_reason(self.chain[int(iid)].spec.name):
                    self.status.set(self.block_reason(self.chain[int(iid)].spec.name))
                    return
                self.chain[int(iid)].enabled ^= True
                self.refresh_chain(select=int(iid))
                self.on_changed()

    def toggle_sel(self):
        i = self.selected_index()
        if i is not None:
            if not self.chain[i].enabled and self.block_reason(self.chain[i].spec.name):
                self.status.set(self.block_reason(self.chain[i].spec.name))
                return
            self.chain[i].enabled ^= True
            self.refresh_chain(select=i)
            self.on_changed()

    def move(self, d):
        i = self.selected_index()
        if i is None or not 0 <= i + d < len(self.chain):
            return
        self.chain[i], self.chain[i + d] = self.chain[i + d], self.chain[i]
        self.refresh_chain(select=i + d)
        self.on_changed()

    def delete_sel(self):
        i = self.selected_index()
        if i is not None:
            del self.chain[i]
            self.refresh_chain(select=min(i, len(self.chain) - 1) if self.chain else None)
            self.on_changed()

    def clear_chain(self):
        self.chain = []
        self.refresh_chain()
        self.on_changed()

    def do_import(self, replace):
        if not self.specs:
            self.log(tr('do_import.1'))
            return
        insts, warns = parse_chain(self.imp.get('1.0', 'end'), self.specs)
        for w in warns:
            self.log('⚠ ' + w)
        if not insts:
            self.log(tr('do_import.2'))
            return
        if self.gpanel:
            insts = self.gpanel.sanitize(insts)
        first = 0 if replace else len(self.chain)
        self.chain = insts if replace else self.chain + insts
        self.refresh_chain(select=first)
        self.on_changed()

    # ---- панель параметров ------------------------------------------------------------
    def reset_inst(self, inst):
        for o in inst.spec.options:
            inst.values[o.name] = o.default if o.default is not None else ''
        self.build_params(inst)
        self.on_changed()

    def build_params(self, inst):
        self.params.clear()
        inner, spec = self.params.inner, inst.spec
        ttk.Label(inner, text=spec.name, font=ui_font(CFG['title_size'], True)).pack(anchor='w', padx=8, pady=(8, 0))
        ttk.Label(inner, text=spec.desc, wraplength=fs(560), foreground=STATUS_COLOR).pack(anchor='w', padx=8)
        icon_button(inner, 'reset', tr('build_params.1'),
                    lambda: self.reset_inst(inst), tr('build_params.2')).pack(anchor='w', padx=8, pady=6)
        shown = [o for o in spec.options if not o.hidden]
        if not shown:
            if 'AVOptions' in spec.raw and not spec.options:
                head = '\n'.join(spec.raw.splitlines()[:40])
                ttk.Label(inner, text=tr('build_params.3'), wraplength=fs(540),
                          foreground=ERROR_COLOR).pack(anchor='w', padx=8)
                self.log(tr('build_params.4') % (spec.name, head))
            else:
                ttk.Label(inner, text=tr('build_params.5')).pack(anchor='w', padx=8)
        for o in shown:
            self._option_row(inner, inst, o)

    def _option_row(self, parent, inst, o):
        kind = option_kind(o)
        cur = inst.values.get(o.name, '')
        try:
            row_bg = ttk.Style().lookup('TFrame', 'background') or '#d9d9d9'
        except Exception:       # noqa: BLE001
            row_bg = '#d9d9d9'
        outer = tk.Frame(parent, bd=0, bg=row_bg, highlightthickness=fs(2), highlightbackground=row_bg,
                         highlightcolor=row_bg)                 # рамка: цветная у выбранного параметра
        outer.pack(fill='x', padx=6, pady=(fs(3), 0))
        row = ttk.Frame(outer)
        row.pack(fill='x', padx=fs(3), pady=(fs(3), 0))
        row.columnconfigure(1, weight=1)
        row.columnconfigure(0, minsize=fs(85))
        title = o.name + (' (%s)' % '/'.join(o.names[1:]) if len(o.names) > 1 else '')
        if o.title:
            title = '%s  %s' % (o.name, o.title)
        lbl = ttk.Label(row, text=title, anchor='w', font=ui_font(PARAM_NAME_SIZE, True),
                        **({'foreground': CFG['param_name_color']} if CFG['param_name_color'] else {}))
        lbl.grid(row=0, column=0, sticky='w')
        focusable = []                              # виджеты строки, которым можно дать фокус (для подсветки)
        sbox = ttk.Frame(row)                      # строка под полем: ползунок всегда виден целиком
        sbox.grid(row=1, column=0, columnspan=3, sticky='ew', pady=(2, 0))
        box = ttk.Frame(row)
        box.grid(row=0, column=1, sticky='ew', padx=4)
        dflt = o.default if o.default is not None else ''

        if kind == 'bool':
            # селектор «false / true» (флажок без подписи был почти незаметен)
            var = tk.StringVar(value='true' if truthy(cur if cur != '' else dflt) else 'false')

            def on_bool(*_):
                inst.values[o.name] = var.get()
                self.on_changed()
            var.trace_add('write', on_bool)
            cb = ttk.Combobox(box, textvariable=var, values=('false', 'true'), state='readonly', width=8)
            cb.pack(side='left')
            focusable.append(cb)
            setter = lambda s: var.set('true' if truthy(s) else 'false')      # noqa: E731
        else:
            var = tk.StringVar(value=cur)

            def on_str(*_):
                inst.values[o.name] = var.get()
                self.on_changed()
            var.trace_add('write', on_str)
            if kind == 'enum':
                cmb = ttk.Combobox(box, textvariable=var, values=o.enum_names(), width=20)
                cmb.pack(side='left')
                focusable.append(cmb)
            else:
                is_int = o.type in INTLIKE
                if kind == 'num':
                    e = ttk.Entry(box, textvariable=var, width=14)
                    e.pack(side='left')
                else:
                    e = ttk.Entry(box, textvariable=var)
                    e.pack(side='left', fill='x', expand=True)

                # ↑/↓ меняют число в любом текстовом поле (в т.ч. volume, у которого в ffmpeg тип string);
                # если в поле не число (выражение, список) — ничего не происходит.
                def key(direction, big):
                    def h(_ev):
                        nv = nudge_text(var.get(), direction, big, is_int, o.lo, o.hi)
                        if nv is not None:
                            var.set(nv)
                        return 'break'
                    return h
                focusable.append(e)
                e.bind('<Up>', key(1, False))
                e.bind('<Down>', key(-1, False))
                e.bind('<Shift-Up>', key(1, True))
                e.bind('<Shift-Down>', key(-1, True))
                sp = slider_spec(o) if kind == 'num' else None
                if sp:
                    focusable.insert(0, self._attach_slider(sbox, var, o, sp, is_int))
            setter = var.set
        rb = ttk.Button(row, text='↺', width=3, command=lambda: setter(dflt))
        rb.grid(row=0, column=2)
        rb.tooltip = Tooltip(rb, tr('option_row.1') % (dflt if dflt not in (None, '') else tr('option_row.2')))

        hint = o.desc
        if kind == 'num' and o.lo is not None and o.hi is not None and abs(o.lo) < 1e9 and abs(o.hi) < 1e9:
            hint += '  [%g … %g]' % (o.lo, o.hi)
        if o.type == 'flags' and o.consts:
            hint += tr('option_row.3') + ', '.join(n for n, _, _ in o.consts) + tr('option_row.4')
        if dflt != '':
            hint += tr('option_row.5') % dflt
        if kind == 'num' or (kind == 'text' and to_number(dflt) is not None):
            hint += tr('option_row.6')
        if any(getattr(w, 'is_lab_slider', False) for w in focusable):
            hint += tr('option_row.7')
        ttk.Label(outer, text=hint, wraplength=fs(540), foreground=HINT_COLOR,
                  font=ui_font(CFG['hint_size'])).pack(anchor='w', padx=(fs(30), 8), pady=(0, fs(3)))

        def mark(on):
            try:
                outer.configure(highlightbackground=SELECTED_COLOR if on else row_bg)
                lbl.configure(text=('▶ ' if on else '') + title, foreground=SELECTED_COLOR if on else (CFG['param_name_color'] or TEXT_COLOR or ''))
            except Exception:       # noqa: BLE001
                pass
        for w in focusable:
            w.bind('<FocusIn>', lambda _e: mark(True), add='+')
            w.bind('<FocusOut>', lambda _e: mark(False), add='+')
        if focusable:                                # щелчок по названию/пустому месту строки выбирает параметр
            for w in (lbl, outer):
                w.bind('<Button-1>', lambda _e, t=focusable[0]: t.focus_set(), add='+')

    def _attach_slider(self, box, var, o, sp, is_int):
        mode, lo, hi = sp
        lock = [False]
        scale = ttk.Scale(box, from_=0.0, to=1000.0, orient='horizontal', length=fs(160), style=SLIDER_STYLE)
        scale.pack(side='left', padx=(0, 8), fill='x', expand=True)
        scale.is_lab_slider = True

        def pos_to_val(t):
            f = t / 1000.0
            return lo * (hi / lo) ** f if mode == 'log' else lo + (hi - lo) * f

        def val_to_pos(v):
            if mode == 'log':
                f = math.log(v / lo) / math.log(hi / lo) if v > 0 else 0.0
            else:
                f = (v - lo) / (hi - lo)
            return max(0.0, min(1.0, f)) * 1000.0

        def on_scale(_=None):
            if lock[0]:
                return
            v = pos_to_val(float(scale.get()))
            v = round(v) if is_int else float('%.4g' % v)
            cur = to_number(var.get())
            if cur is not None and math.isclose(cur, v, rel_tol=2e-3, abs_tol=1e-12):
                return          # значение не изменилось (программная установка) — ничего не трогаем
            lock[0] = True
            try:
                var.set(fmt_num(v, is_int))
            finally:
                lock[0] = False

        def on_var(*_):
            if lock[0]:
                return
            v = to_number(var.get())
            if v is not None:
                lock[0] = True
                try:
                    scale.set(val_to_pos(v))
                finally:
                    lock[0] = False

        scale.configure(command=on_scale)
        var.trace_add('write', on_var)
        on_var()

        # --- клавиатура: у ttk.Scale нет фокуса по щелчку и нет стрелок — делаем сами
        def step(direction, big=False):
            curv = to_number(var.get())
            pos = val_to_pos(curv) if curv is not None else float(scale.get())
            v = pos_to_val(min(1000.0, max(0.0, pos + direction * (50.0 if big else 10.0))))
            v = round(v) if is_int else float('%.4g' % v)
            if is_int and curv is not None and v == round(curv):        # шаг мельче единицы — двигаем на 1
                v = round(curv) + direction * (max(1, round((hi - lo) / 10)) if big and mode == 'lin' else 1)
            v = max(lo, min(hi, v))
            var.set(fmt_num(v, is_int))

        def handler(fn):
            def h(_ev):
                fn()
                return 'break'
            return h
        for keys, d, big in ((('<Left>', '<Down>'), -1, False), (('<Right>', '<Up>'), 1, False),
                             (('<Shift-Left>', '<Shift-Down>', '<Next>'), -1, True),
                             (('<Shift-Right>', '<Shift-Up>', '<Prior>'), 1, True)):
            for k in keys:
                scale.bind(k, handler(lambda d=d, big=big: step(d, big)))
        scale.bind('<Home>', handler(lambda: var.set(fmt_num(lo, is_int))))
        scale.bind('<End>', handler(lambda: var.set(fmt_num(hi, is_int))))
        scale.bind('<ButtonPress-1>', lambda _e: scale.focus_set(), add='+')     # щелчок выбирает ползунок
        scale.step = step
        return scale

    # ---- язык, настройки, перезапуск -------------------------------------------------------
    def open_settings(self):
        try:
            if getattr(self, '_settings', None) is not None and self._settings.top.winfo_exists():
                self._settings.top.lift()
                return
            self._settings = SettingsDialog(self)
        except Exception as e:      # noqa: BLE001
            import traceback
            self.log('%s\n%s' % (e, traceback.format_exc()))

    # ---- пресеты: патронташ (A–D), избранное, банк ------------------------------------------
    # Рабочая цепочка — то, что вы правите в средней колонке. Кнопка патронташа:
    #  • рабочая цепочка пуста или уже записана в каком-то пресете -> пресет кнопки загружается в рабочую цепочку
    #    (теряться нечему), кнопка «включена», пока цепочка совпадает с пресетом;
    #  • рабочая цепочка своя, нигде не записанная -> пресет кнопки добавляется ПОСЛЕ неё (наложение, в редакторе
    #    не виден, но участвует в звуке и в строке -af); включена одновременно только одна кнопка.
    def eff_insts(self):
        """Всё, что реально звучит: рабочая цепочка + наложенный пресет кнопки (если есть)."""
        return list(self.chain) + (list(self.overlay[1]) if self.overlay else [])

    def working_string(self):
        """Рабочая цепочка режима «Цепочка» (для перезапуска); дорожки шаблона сохраняются отдельно."""
        if self.models:
            return chain_string(self.models['chain'].lanes.get('main', []))
        return chain_string(self.chain)

    def chain_string(self):
        """Строка для -af: обычная цепочка (режим «Цепочка») либо граф шаблона (режим «Шаблон»)."""
        gm = self.gm
        if gm is None or (gm.template == 'stereo' and gm.raw is None):
            return chain_string(self.eff_insts())
        return self.G.build_graph(gm)

    def graph_active(self):
        gm = self.gm
        return gm is not None and not (gm.template == 'stereo' and gm.raw is None)

    def _sig_of(self, pid):
        return insts_sig(items_insts(self.cstore.items[pid]['items'], self.specs)[0])

    def _chain_saved(self):
        """Рабочая цепочка совпадает с каким-то записанным пресетом (её не жалко заменить)."""
        if not self.specs:
            return False
        cur = insts_sig(self.chain)
        return any(self._sig_of(p) == cur for p in self.cstore.ids())

    def belt_update(self):
        if not hasattr(self, 'belt_btns'):
            return
        if self.mode == 'tpl' and self.gm is not None:
            self._tbelt_update()
            return
        for i, b in enumerate(self.belt_btns):
            pid = self.cstore.at('belt', i)
            on = self.belt_on == i
            b.configure(relief='sunken' if on else 'raised', background=BELT_ON_BG if on else self._btn_bg,
                        foreground=(TEXT_COLOR or '#000000') if pid else HINT_COLOR)
            if pid:
                p = self.cstore.items[pid]
                tip = '%s — %s' % (BELT_LETTERS[i], p['alias']) + ('\n' + loc(p['desc']) if p['desc'] else '')
                if on:
                    tip += '\n' + tr('pre.mode_load' if self.belt_mode == 'load' else 'pre.mode_over')
                tip += '\n' + tr('pre.belt_hint')
            else:
                tip = tr('pre.belt_tip_empty') % BELT_LETTERS[i]
            b.tip.text = tip
        self.rec_btn.configure(relief='sunken' if self.rec else 'raised', background=REC_BG if self.rec else self._btn_bg)

    def belt_refresh(self):
        """Подсветка «загружено» гаснет, когда рабочая цепочка перестала совпадать с пресетом кнопки."""
        if self.mode != 'chain' or self.belt_on is None or self.belt_mode != 'load':
            return
        pid = self.cstore.at('belt', self.belt_on)
        if pid is None or not self.specs or self._sig_of(pid) != insts_sig(self.chain):
            self.belt_on = self.belt_mode = None
            self.belt_update()

    def toggle_rec(self):
        self.rec = not self.rec
        self.status.set(tr('pre.rec_on_status') if self.rec else tr('build_ui.26'))
        self.belt_update()

    def belt_off(self):
        self.belt_on = self.belt_mode = self.overlay = None
        self.status.set(tr('pre.belt_off'))
        self.update_output()
        self.belt_update()
        self.on_changed()

    # ---- патронташ в режиме «Шаблон»: ячейка хранит ШАБЛОН ЦЕЛИКОМ (тип, параметры, все дорожки) ----
    def _tsig_now(self):
        import json
        return json.dumps(self.G.model_to_json(self.models['tpl']), sort_keys=True)

    def _tbelt_update(self):
        cur = self._tsig_now()
        if self.tcell_on is not None and cur != self._tsig:
            self.tcell_on = None
        for i, b in enumerate(self.belt_btns):
            pid = self.store.at('belt', i)
            p = self.store.items[pid] if pid else None
            on = self.tcell_on == i
            b.configure(relief='sunken' if on else 'raised', background=BELT_ON_BG if on else self._btn_bg,
                        foreground=(TEXT_COLOR or '#000000') if p else HINT_COLOR)
            if p:
                g = p.get('graph') or {}
                tip = '%s — %s' % (BELT_LETTERS[i], p['alias']) + ('\n' + loc(p['desc']) if p['desc'] else '') + \
                      '\n%s: %s' % (tr('gt.tb.kind'), self.G.template_label(g.get('template') or g.get('mode') or 'ms'))
                tip += '\n' + tr('gt.tb.hint')
            else:
                tip = tr('gt.tb.empty') % BELT_LETTERS[i]
            b.tip.text = tip
        self.rec_btn.configure(relief='sunken' if self.rec else 'raised', background=REC_BG if self.rec else self._btn_bg)

    def _tmark(self, i):
        self.tcell_on, self._tsig = i, self._tsig_now()

    def tbelt_press(self, i):
        """Кнопка A–D в режиме «Шаблон»: с ● — записать текущий шаблон, иначе — загрузить шаблон из ячейки."""
        if self.rec:
            self.rec = False
            self.record_to('belt', i)
            self.belt_update()
            return
        pid = self.store.at('belt', i)
        if pid is None:
            self.status.set(tr('pre.slot_empty') % BELT_LETTERS[i])
            return
        self.load_preset(pid)

    def record_label(self):
        return tr('pre.m_record_tpl') if self.mode == 'tpl' and self.gm is not None else tr('pre.m_record')

    def can_record(self):
        """Есть ли что записывать: рабочая цепочка (режим «Цепочка») или непустой шаблон (режим «Шаблон»)."""
        if self.mode == 'tpl' and self.gm is not None:
            return self.gm.raw is not None or any(self.gm.lanes.values())
        return bool(self.chain)

    def _tpl_json(self):
        return self.G.model_to_json(self.models['tpl'])

    def _record_template(self, kind, slot):
        """Режим «Шаблон»: текущий шаблон целиком -> место (belt/fav) хранилища шаблонов."""
        if not self.can_record():
            self.status.set(tr('gt.tb.empty_tpl'))
            return
        js = self._tpl_json()
        pid = self.store.at(kind, slot)
        if pid:
            if not messagebox.askyesno(tr('pre.win_title'), tr('pre.overwrite') % self.store.items[pid]['alias']):
                return
            self.store.set_items(pid, [], graph=js)
        else:
            r = self.ask_alias(tr('pre.dlg_new') % place_name(kind, slot))
            if not r:
                return
            pid = self.store.add(r[0], r[1], [], kind, slot, graph=js)
        self.log(tr('pre.saved') % (place_name(kind, slot), self.store.items[pid]['alias']), info=True)
        if kind == 'belt':
            self._tmark(slot)
            self.belt_update()

    def _load_template(self, pid):
        """Режим «Шаблон»: шаблон из пресета (банк, избранное, кнопка A–D) заменяет текущий шаблон."""
        p = self.store.items.get(pid)
        if not p:
            return
        if not self.specs:
            self.status.set(tr('pre.no_specs'))
            return
        gm = self.models['tpl']
        saved = self.tcell_on is not None and self._tsig_now() == self._tsig
        if (gm.raw is not None or any(gm.lanes.values())) and not saved and not messagebox.askyesno(
                tr('pre.win_title'), tr('gt.tb.replace') % p['alias']):
            return
        m, warns = self.G.model_from_json(p.get('graph') or {}, self.specs)
        for w in warns:
            self.log(tr('pre.warn') % (p['alias'], w), level='warn')
        if m.template == 'stereo':
            self.status.set(tr('pre.no_filters') % p['alias'])
            return
        self.gpanel.adopt(m, mark=p['slot'] if p['kind'] == 'belt' else None)
        self.status.set(tr('gt.tb.loaded') % (p['alias'], place_name(p['kind'], p['slot'])))
    def belt_press(self, i):
        if self.mode == 'tpl' and self.gm is not None:
            self.tbelt_press(i)
            return
        letter = BELT_LETTERS[i]
        if self.rec:                                  # режим записи: рабочая цепочка -> кнопка
            self.rec = False
            self.record_to('belt', i)
            self.belt_update()
            return
        pid = self.store.at('belt', i)
        if pid is None:
            self.status.set(tr('pre.slot_empty') % letter)
            return
        if self.belt_on == i:                         # повторное нажатие выключает
            self.belt_off()
            return
        if not self.specs:
            self.status.set(tr('pre.no_specs'))
            return
        p = self.store.items[pid]
        insts, warns = items_insts(p['items'], self.specs)
        for w in warns:
            self.log(tr('pre.warn') % (p['alias'], w), level='warn')
        if not insts:
            self.status.set(tr('pre.no_filters') % p['alias'])
            return
        if not self.chain or self._chain_saved():
            self.chain, self.overlay = insts, None
            self.belt_on, self.belt_mode = i, 'load'
            self.refresh_chain(select=0)
            self.status.set(tr('pre.load_on') % (p['alias'], letter))
        else:
            self.overlay = (i, insts)
            self.belt_on, self.belt_mode = i, 'over'
            self.status.set(tr('pre.over_on') % (p['alias'], letter))
            self.update_output()
        self.belt_update()
        self.on_changed()

    def on_presets_changed(self):
        """Вызывается хранилищем после любого изменения: обновить кнопки, панель и (если нужно) звук."""
        changed = False
        if self.belt_on is not None:
            pid = self.cstore.at('belt', self.belt_on)
            if pid is None:
                changed = self.overlay is not None
                self.belt_on = self.belt_mode = self.overlay = None
            elif self.belt_mode == 'over' and self.specs:
                insts = items_insts(self.cstore.items[pid]['items'], self.specs)[0]
                changed = self.overlay is None or insts_sig(insts) != insts_sig(self.overlay[1])
                self.overlay = (self.belt_on, insts)
        self.belt_refresh()
        self.belt_update()
        if self.fav and self.fav.alive:
            self.fav.refresh()
        for st in self.stores.values():
            if st.save_error:
                self.log(tr('pre.save_error') % st.save_error)
        if changed:
            self.update_output()
            self.on_changed()

    def toggle_fav(self):
        if self.fav and self.fav.alive:
            self.fav.close()
        else:
            self.fav = FavoritesPanel(self)

    def open_presets(self):
        if self.pwin and self.pwin.alive:
            self.pwin.top.deiconify()
            self.pwin.top.lift()
            return
        try:
            self.pwin = PresetsWindow(self)
        except Exception as e:      # noqa: BLE001
            import traceback
            self.pwin = None
            self.log('%s\n%s' % (e, traceback.format_exc()))

    def ask_alias(self, title, alias='', desc=''):
        return PresetDialog(self, title, alias, desc).result

    def record_to(self, kind, slot):
        """Записать рабочую цепочку в место (belt/fav). Новый пресет требует алиас, существующий — подтверждения."""
        if self.mode == 'tpl' and self.gm is not None:
            self._record_template(kind, slot)
            return
        if not self.chain:
            self.status.set(tr('pre.empty_chain'))
            return
        items = chain_items(self.chain)
        pid = self.store.at(kind, slot)
        if pid:
            if not messagebox.askyesno(tr('pre.win_title'), tr('pre.overwrite') % self.store.items[pid]['alias']):
                return
            self.store.set_items(pid, items)
        else:
            r = self.ask_alias(tr('pre.dlg_new') % place_name(kind, slot))
            if not r:
                return
            pid = self.store.add(r[0], r[1], items, kind, slot)
        self.log(tr('pre.saved') % (place_name(kind, slot), self.store.items[pid]['alias']), info=True)
        if kind == 'belt':                            # рабочая цепочка теперь и есть пресет этой кнопки
            self.belt_on, self.belt_mode, self.overlay = slot, 'load', None
            self.update_output()
            self.belt_update()
            self.on_changed()

    def load_preset(self, pid):
        """Левый щелчок по пресету (избранное, банк): выбрать его. Пресет с кнопки патронташа включает кнопку."""
        p = self.store.items.get(pid)
        if not p:
            return
        if self.mode == 'tpl' and self.gm is not None:
            self._load_template(pid)
            return
        if p['kind'] == 'belt' and self.mode == 'chain':
            if self.belt_on != p['slot']:
                self.belt_press(p['slot'])
            return
        if not self.specs:
            self.status.set(tr('pre.no_specs'))
            return
        insts, warns = items_insts(p['items'], self.specs)
        for w in warns:
            self.log(tr('pre.warn') % (p['alias'], w), level='warn')
        if not insts:
            self.status.set(tr('pre.no_filters') % p['alias'])
            return
        if self.gpanel:
            insts = self.gpanel.sanitize(insts)
        if self.chain and not self._chain_saved() and not messagebox.askyesno(
                tr('pre.win_title'), tr('pre.replace_work') % p['alias']):
            return
        self.chain = insts
        self.refresh_chain(select=0)
        self.on_changed()
        self.status.set(tr('pre.loaded') % p['alias'])

    def to_bank(self, pid, page=None):
        try:
            self.store.to_bank(pid, page)
        except ValueError:
            self.status.set(tr('pre.page_full'))

    def assign_preset(self, pid, kind, slot):
        try:
            displaced = self.store.assign(pid, kind, slot)
        except ValueError:                            # страница банка заполнена
            self.status.set(tr('pre.page_full'))
            return
        if displaced:
            self.log(tr('pre.displaced') % self.store.items[displaced]['alias'], info=True)
        elif self.store.last_deleted:
            self.log(tr('pre.displaced_del') % self.store.last_deleted, info=True)

    def update_preset_chain(self, pid):
        if self.mode == 'tpl' and self.gm is not None:
            if not self.can_record():
                self.status.set(tr('gt.tb.empty_tpl'))
                return
            if messagebox.askyesno(tr('pre.win_title'), tr('pre.overwrite') % self.store.items[pid]['alias']):
                self.store.set_items(pid, [], graph=self._tpl_json())
                self.log(tr('pre.updated') % self.store.items[pid]['alias'], info=True)
            return
        if not self.chain:
            self.status.set(tr('pre.empty_chain'))
            return
        if messagebox.askyesno(tr('pre.win_title'), tr('pre.overwrite') % self.store.items[pid]['alias']):
            self.store.set_items(pid, chain_items(self.chain))
            self.log(tr('pre.updated') % self.store.items[pid]['alias'], info=True)

    def new_preset_from_chain(self, page=None):
        """Новый пресет из рабочей цепочки — в банк, на показанную страницу (или ближайшую со свободным местом)."""
        tpl = self.mode == 'tpl' and self.gm is not None
        if not self.can_record():
            self.status.set(tr('gt.tb.empty_tpl') if tpl else tr('pre.empty_chain'))
            return None
        page = self.bank_page if page is None else page
        if self.store.free_page(page) is None:
            self.status.set(tr('pre.page_full'))
            return None
        r = self.ask_alias(tr('pre.dlg_new') % place_name('bank', page))
        if not r:
            return None
        if tpl:
            pid = self.store.add(r[0], r[1], [], 'bank', page, graph=self._tpl_json())
        else:
            pid = self.store.add(r[0], r[1], chain_items(self.chain), 'bank', page)
        self.log(tr('pre.saved') % (place_name(*self.store.place(pid)), r[0]), info=True)
        return pid

    def page_menu(self, page, e):
        """Правый щелчок по пустой ячейке страницы банка: записать сюда рабочую цепочку или перенести пресет."""
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label=self.record_label(), command=lambda: self.new_preset_from_chain(page),
                      state='normal' if self.can_record() else 'disabled')
        sub = tk.Menu(m, tearoff=0)
        others = [i for i in self.store.ids() if self.store.place(i) != ('bank', page)]
        for i in others:
            sub.add_command(label='%d. %s — %s' % (i, self.store.items[i]['alias'], place_name(*self.store.place(i))),
                            command=lambda i=i: self.assign_preset(i, 'bank', page))
        if not others:
            sub.add_command(label=tr('pre.m_no_other'), state='disabled')
        m.add_cascade(label=tr('pre.m_move_here'), menu=sub)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def edit_preset(self, pid):
        p = self.store.items[pid]
        r = self.ask_alias(tr('pre.dlg_edit'), p['alias'], loc(p['desc']))
        if r:
            self.store.edit(pid, r[0], r[1])

    def delete_preset(self, pid):
        if messagebox.askyesno(tr('pre.win_title'), tr('pre.delete_confirm') % self.store.items[pid]['alias']):
            self.store.remove(pid)

    def pick_assign(self, kind, slot):
        """«Назначить пресет из банка»: окно со страницами банка, выбранный пресет встаёт на место."""
        d = BankPicker(self, self.store, self.bank_page, tr('pre.pick_title') % place_name(kind, slot))
        if d.result is not None:
            self.assign_preset(d.result, kind, slot)

    def free_slot(self, pid):
        """«Освободить место»: пресет из банка возвращается в банк, записанный прямо на место — удаляется (после подтверждения)."""
        p = self.store.items[pid]
        if p.get('home', True):
            self.to_bank(pid)
        elif messagebox.askyesno(tr('pre.win_title'), tr('pre.free_del_confirm') % p['alias']):
            self.store.remove(pid)
            self.log(tr('pre.deleted') % p['alias'], info=True)

    def slot_menu(self, kind, slot, e):
        """Правый щелчок по месту (кнопка патронташа, ячейка избранного): назначить пресет, записать цепочку, свойства."""
        pid = self.store.at(kind, slot)
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label=self.record_label(), command=lambda: self.record_to(kind, slot),
                      state='normal' if self.can_record() else 'disabled')
        has_bank = any(self.store.items[p]['kind'] == 'bank' for p in self.store.ids())
        m.add_command(label=tr('pre.m_assign'), command=lambda: self.pick_assign(kind, slot),     # список — только после выбора пункта
                      state='normal' if has_bank else 'disabled')
        if pid:
            m.add_command(label=tr('pre.m_props'), command=lambda: self.edit_preset(pid))
            m.add_command(label=tr('pre.m_free') if self.store.items[pid].get('home', True) else tr('pre.m_free_del'),
                          command=lambda: self.free_slot(pid))
        m.add_separator()
        m.add_command(label=tr('pre.m_open_win'), command=self.open_presets)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def preset_menu(self, pid, e):
        """Правый щелчок по пресету в окне пресетов."""
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label=tr('pre.m_apply'), command=lambda: self.load_preset(pid))
        for kind, size, key in (('belt', BELT_SIZE, 'pre.m_belt'), ('fav', self.store.fav_size, 'pre.m_fav')):
            sub = tk.Menu(m, tearoff=0)
            for s in range(size):
                occ = self.store.at(kind, s)
                tail = ' — ' + self.store.items[occ]['alias'] if occ else ''
                sub.add_command(label=place_name(kind, s) + tail, command=lambda s=s, kind=kind: self.assign_preset(pid, kind, s))
            m.add_cascade(label=tr(key), menu=sub)
        sub = tk.Menu(m, tearoff=0)
        for pg in range(self.store.n_pages):
            sub.add_command(label=place_name('bank', pg) + ' — ' + self.store.page_name(pg),
                            command=lambda pg=pg: self.assign_preset(pid, 'bank', pg))
        m.add_cascade(label=tr('pre.m_bank'), menu=sub)
        m.add_separator()
        m.add_command(label=tr('pre.m_props'), command=lambda: self.edit_preset(pid))
        m.add_command(label=tr('pre.b_update'), command=lambda: self.update_preset_chain(pid))
        m.add_command(label=tr('pre.b_delete'), command=lambda: self.delete_preset(pid))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def open_manual(self):
        try:
            if getattr(self, '_manual', None) is not None and self._manual.top.winfo_exists():
                self._manual.top.deiconify()
                self._manual.top.lift()
                return
            self._manual = ManualWindow(self)
        except Exception as e:      # noqa: BLE001
            import traceback
            self.log('%s\n%s' % (e, traceback.format_exc()))

    def open_reference(self):
        try:
            if getattr(self, '_ref', None) is not None and self._ref.top.winfo_exists():
                self._ref.top.deiconify()
                self._ref.top.lift()
                return
            self._ref = ManualWindow(self, 'ref')
        except Exception as e:      # noqa: BLE001
            import traceback
            self.log('%s\n%s' % (e, traceback.format_exc()))

    def set_lang(self, code):
        if code == LANG:
            return
        cfg = dict(CFG)
        cfg['language'] = code
        self.save_and_restart(cfg)

    def save_and_restart(self, cfg):
        try:
            save_settings(cfg=cfg)
        except OSError as e:
            self.log(tr('lang.save_failed') % e)
            self.lang_var.set(self.lang_labels.get(LANG, LANG))
            return
        self.status.set(tr('lang.restart'))
        self.root.update_idletasks()
        state = {'input': self.input if self.input and os.path.isfile(self.input) else '',
                 'start': self.start_var.get(), 'dur': self.dur_var.get(), 'chain': self.working_string(),
                 'lvl': bool(self.lvl.get())}
        if self.models:
            tpl = self.models['tpl']
            state['mode'] = self.mode
            if tpl.raw is not None or any(tpl.lanes.values()) or tpl.template != 'ms':
                state['graph'] = self.G.model_to_json(tpl)
        try:
            self.player.stop()
            restart_app(state)
        except Exception as e:      # noqa: BLE001
            self.log(tr('lang.restart_failed') % e)

    def _restore_state(self):
        st, self._restore = self._restore, None
        if not st:
            return
        inp = st.get('input')
        if inp and os.path.isfile(inp) and self.input != inp:
            self.set_input(inp)
        self.start_var.set(st.get('start', ''))
        self.dur_var.set(st.get('dur', ''))
        if 'lvl' in st:
            self.lvl.set(bool(st['lvl']))
        if st.get('chain') and self.specs:
            self.imp.delete('1.0', 'end')
            self.imp.insert('1.0', st['chain'])
            self.do_import(True)
        if st.get('graph') and self.specs and self.gpanel:
            self.gpanel.load_json(st['graph'], quiet=True, switch=False)
        if st.get('mode') == 'tpl':
            self.set_mode('tpl')
        self.log(tr('lang.restored'), info=True)

    def on_close(self):
        if self.vsig and self.vsig.alive:
            self.vsig.close()
        if self.abx and self.abx.alive:
            self.abx.close()
        self.mic.stop()
        self.player.stop()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        self.root.destroy()


# ----------------------------------------------------------------------------
def selftest(ff):
    t0 = time.time()
    specs = load_specs(ff)
    print(tr('selftest.1') % (len(specs), time.time() - t0))
    insts, warns = parse_chain(USER_CHAIN, specs)
    chain = chain_string(insts)
    print(tr('selftest.2') + chain)
    for w in warns:
        print('  ⚠', w)
    rc, out = run([ff, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                   'sine=frequency=300:duration=1', '-af', chain, '-f', 'null', '-'])
    print(tr('selftest.3') if rc == 0 else tr('selftest.4') + out)
    return 0 if rc == 0 else 1


def restart_app(state=None):
    """Перезапускает программу (после смены языка/настроек), передавая файл и цепочку через временный файл."""
    import json
    args, skip = [], False
    for a in sys.argv[1:]:
        if skip:
            skip = False
        elif a in ('--lang', '--scale'):
            skip = True
        elif not a.startswith(('--lang=', '--scale=')):
            args.append(a)
    if state:
        fd, path = tempfile.mkstemp(prefix='ffmpeg_lab_state_', suffix='.json')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False)
        os.environ['FFMPEG_LAB_RESTORE'] = path
    sys.stdout.flush()
    os.execv(sys.executable, [sys.executable, os.path.abspath(sys.argv[0])] + args)


def lang_check(path=None):
    """Проверка файла переводов: заполнены ли все языки/ключи, совпадают ли подстановки (%s, %d …), нет ли лишних/недостающих ключей.
    -> 0, если всё в порядке."""
    import json
    err = load_lang_file(path)
    if err:
        print(tr('langcheck.err') % err)
        return 1
    ph = lambda t: re.findall(r'%[-+#0]*\d*(?:\.\d+)?[sdgfrx]', t)
    bad = 0
    langs = list(LANGUAGES)
    for key, d in sorted(_TR.items()):
        base = ph(d.get('ru') or d.get('en') or '')
        for lg in langs:
            t = d.get(lg)
            if not t:
                print(tr('langcheck.missing') % (key, lg))
                bad += 1
            elif ph(t) != base:
                print(tr('langcheck.ph') % (key, lg, ph(t), base))
                bad += 1
    try:
        with open(os.path.abspath(__file__), encoding='utf-8') as f:
            src = f.read()
        used = set(re.findall(r"\btr\('([^']+)'\)", src))
    except OSError:
        used = set()
    used |= {'set.' + k for k in DEFAULT_SETTINGS if k not in ('language', 'heat_scheme', 'heat_brightness', 'heat_haze', 'mic_source')} | set(LV2_UNITS.values()) | {m[1] for m in VS_MODES} | {g for g, _f in SETTINGS_FIELDS} | {'noise.' + c for c in NOISE_COLORS} | {'vsw.heat_' + k for k in HEAT_ORDER} | {k for k in _TR if k.startswith(('manual.', 'pre.', 'vs2.', 'ref.', 'ms.', 'wrap.', 'gt.', 'mic.', 'ed.', 'pack.', 'prs.', 'lvl.', 'abx.'))}
    for key in sorted(used - set(_TR)):
        print(tr('langcheck.unknown') % key)
        bad += 1
    for key in sorted(set(_TR) - used):
        print(tr('langcheck.unused') % key)
    if not bad:
        print(tr('langcheck.ok') % (len(langs), ', '.join(langs), len(_TR)))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description='ffmpeg Filter Lab')
    ap.add_argument('file', nargs='?', help=tr('main.1'))
    ap.add_argument('--ffmpeg', metavar=tr('main.2'), help=tr('main.3'))
    ap.add_argument('--ffplay', metavar=tr('main.2'), help=tr('main.4'))
    ap.add_argument('--ffprobe', metavar=tr('main.2'), help=tr('main.5'))
    ap.add_argument('--ladspa', metavar=tr('main.6'), help=tr('main.7'))
    ap.add_argument('--ladspa-list', action='store_true', help=tr('main.8'))
    ap.add_argument('--lv2', metavar=tr('main.6'), help=tr('main.9'))
    ap.add_argument('--lv2-list', action='store_true', help=tr('main.10'))
    ap.add_argument('--lv2-only', metavar=tr('main.11'), help=tr('main.12'))
    ap.add_argument('--lv2-test', metavar=tr('main.11'), help=tr('main.13'))
    ap.add_argument('--lv2-check', action='store_true', help=tr('main.14'))
    ap.add_argument('--scale', type=float, default=None, help=tr('main.15'))
    ap.add_argument('--lang', metavar='CODE', help=tr('main.lang') % (', '.join(LANGUAGES) or 'ru, en'))
    ap.add_argument('--lang-check', action='store_true', help=tr('main.lang_check').replace('%', '%%'))
    ap.add_argument('--dump', metavar=tr('main.16'), help=tr('main.17'))
    ap.add_argument('--selftest', action='store_true', help=tr('main.18'))
    a = ap.parse_args()
    if a.lang_check:
        sys.exit(lang_check())
    global TOOLS, LADSPA_CLI, LV2_CLI
    TOOLS = resolve_tools(a.ffmpeg, a.ffplay, a.ffprobe)
    LADSPA_CLI = a.ladspa
    LV2_CLI = a.lv2
    if a.lv2_test:
        if not TOOLS.ff:
            sys.exit('; '.join(TOOLS.errors) or tr('main.19'))
        dirs, missing = lv2_dirs(LV2_CLI)
        sp, st = scan_lv2(TOOLS.ff, dirs, keep_unsupported=True)
        found = lv2_find(sp, a.lv2_test)
        if not found:
            sys.exit(tr('main.20') % (a.lv2_test, len(sp), ', '.join(dirs) or tr('main.21')))
        if len(found) > 1:
            print(tr('main.22') + '\n  '.join(x.name for x in found[:15]))
        lv2_test(TOOLS.ff, found[0], a.file)
        sys.exit(0)
    if a.lv2_list:
        dirs, missing = lv2_dirs(LV2_CLI)
        print(tr('main.23') % (', '.join(dirs) or tr('lv2_test.8'), (tr('main.24') + ', '.join(missing)) if missing else ''))
        sp, st = scan_lv2(TOOLS.ff, dirs, check=a.lv2_check and not a.lv2_only)
        if a.lv2_only:
            sp = {x.name: x for x in lv2_find(sp, a.lv2_only)}
            if a.lv2_check and TOOLS.ff:
                for n in list(sp):
                    ok_, why = _lv2_probe(TOOLS.ff, sp[n].lv2[0])
                    print(tr('main.25') % (n, tr('main.26') if ok_ else tr('main.27') + why))
        if st['no_filter']:
            print(tr('main.28'))
        print(tr('main.29') % (
            st['bundles'], st['plugins'], st['skipped'], st['parse_errors'], ', '.join(st['unreadable']) or '-'))
        if st['unsupported']:
            print(tr('main.30') % (len(st['unsupported']), '\n   '.join(st['unsupported'])))
        if a.lv2_check:
            print(tr('main.31') % (('\n   ' + '\n   '.join(st['failed'])) if st['failed'] else '-'))
        for n in sorted(sp):
            o = sp[n]
            print('  %s  — %s\n      URI: %s' % (n, o.desc, o.lv2[0]))
            for c in o.options:
                print(tr('main.32') % (c.name, c.title, c.type, c.lo, c.hi, c.default,
                                                                          ('  ' + c.desc) if c.desc else ''))
        sys.exit(0)
    if a.ladspa_list:
        if not TOOLS.ff:
            sys.exit('; '.join(TOOLS.errors) or tr('main.19'))
        dirs, missing = ladspa_dirs(LADSPA_CLI)
        print(tr('main.23') % (', '.join(dirs) or tr('lv2_test.8'), (tr('main.24') + ', '.join(missing)) if missing else ''))
        sp, st = scan_ladspa(TOOLS.ff, dirs)
        print(tr('main.33') % (
            st['libs'], st['plugins'], st['skipped'], ', '.join(st['failed']) or '-'))
        for n in sorted(sp):
            o = sp[n]
            print('  %s  — %s' % (n, o.desc))
            for c in o.options:
                print(tr('main.34') % (c.name, c.title, c.type, c.lo, c.hi, c.default))
        sys.exit(0)
    if a.selftest or a.dump:
        if not TOOLS.ff:
            sys.exit('; '.join(TOOLS.errors) or tr('main.19'))
        print(tr('main.35') % (TOOLS.ff, tool_version(TOOLS.ff)))
    if a.selftest:
        sys.exit(selftest(TOOLS.ff))
    if a.dump:
        ff = TOOLS.ff
        _, txt = run([ff, '-hide_banner', '-h', 'filter=' + a.dump])
        sp = parse_help(a.dump, txt)
        print(run([ff, '-version'])[1].splitlines()[0])
        print(tr('main.36') % (
            sp.n_in, sp.n_out, len(sp.options), len([o for o in sp.options if not o.hidden])))
        for o in sp.options:
            print(tr('main.37') % (
                o.name, o.type, o.flags, o.lo, o.hi, o.default, tr('main.38') if o.hidden else ''))
        print(tr('main.39'))
        print('\n'.join(repr(l) for l in txt.splitlines()[:14]))
        sys.exit(0)
    if tk is None:
        sys.exit(tr('main.40'))
    global SCALE
    SCALE = max(0.5, a.scale if a.scale else float(CFG['scale']))
    root = tk.Tk()
    apply_settings()                  # шрифты и цвета: что не задано в настройках — берётся из системы
    if LANG_ERROR:
        print(LANG_ERROR, file=sys.stderr)
    App(root, a.file)
    root.mainloop()


if __name__ == '__main__':
    sys.modules.setdefault('ffmpeg_filter_lab', sys.modules[__name__])      # модули рядом импортируют это ядро: нужен тот же объект, а не вторая копия
    main()
