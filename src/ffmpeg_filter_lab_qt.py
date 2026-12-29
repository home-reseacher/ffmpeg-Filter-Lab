#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ffmpeg Filter Lab — версия на PySide6 (полная версия).

Ядро (разбор фильтров ffmpeg, LADSPA/LV2, цепочки, пресеты, расчёт виртуального сигнала, переводы, настройки)
берётся из ffmpeg_filter_lab.py без изменений: положите этот файл рядом с ним (файл переводов лежит в папке settings).
Файлы настроек, пресетов и переводов — те же, что у версии на Tk.

Запуск:   python3 ffmpeg_filter_lab_qt.py [файл.wav] [--ffmpeg ПУТЬ] [--scale N] [--lang КОД]
Нужно:    pip install PySide6   (и ffmpeg/ffplay в PATH)

Реализовано всё: главное окно, виртуальный сигнал (в т.ч. спектрограмма и водопад), патронташ, избранное,
банк пресетов и справка по ним, настройки, руководство (F1), настройки (F2).
"""
import atexit
import html
import math
import os
import queue
import re
import shlex
import shutil
import sys
import tempfile
import threading
import time

import ffmpeg_filter_lab as core
from ffmpeg_filter_lab import CFG, fs, tr

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QIcon, QImage, QKeySequence, QPainter, QPalette, QPen,
                           QCursor, QFontDatabase, QPixmap, QPolygonF, QShortcut, QTextBlockFormat, QTextCharFormat, QTextCursor)
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (QListWidgetItem, QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QPlainTextEdit, QPushButton,
                               QMenu, QMessageBox, QRadioButton, QScrollArea, QSizePolicy, QSlider, QSplitter, QTextEdit, QToolButton,
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QDialog, QColorDialog)


# ============================================================================
#  Оформление: шрифты, цвета, значки — по тем же настройкам, что и у версии на Tk
# ============================================================================
# Поправки к размерам шрифта относительно версии на Tk (подобраны по наблюдаемой разнице на вашем экране):
#   WINDOW_FONT_K — шрифт «в окнах» (поля, списки, кнопки, обычные подписи; задаётся font_size × scale);
#   LABEL_FONT_K  — шрифт «надписей» (заголовки колонок, название фильтра, названия параметров, пояснения, подсказки).
# Если у вас Tk и Qt всё ещё расходятся, меняйте только эти два числа.
WINDOW_FONT_K = 0.5
LABEL_FONT_K = 1.5

# Три «намертво» привязанные кнопки: фильтры, добавляемые автоматически перед цепочкой / после неё
WRAP_KEYS = ('pre', 'norm', 'lim')
WRAP_ICON = {'pre': 'denoise', 'norm': 'loudnorm', 'lim': 'limiter'}
WRAP_NAME = {'pre': 'wrap.pre.name', 'norm': 'wrap.norm.name', 'lim': 'wrap.lim.name'}
WRAP_PRE_VARIANTS = ('afftdn=nf=-28', 'highpass=f=70,afftdn=nf=-25')
WRAP_FILTER = {'norm': 'loudnorm=I=-16:TP=-1.5:LRA=11', 'lim': 'alimiter=limit=0.95:level=1:attack=5:release=50'}

DARK = False            # итоговая палитра тёмная (задаётся в setup_app)
# Цвета по умолчанию, плохо читаемые на тёмном фоне, и их замена (только если пользователь не менял значение)
DARK_DEFAULTS = {'hint_color': '#9a9a9a', 'status_color': '#b4b4b4', 'error_color': '#ff7b72', 'info_color': '#4cd9a0',
                 'slider_trough_color': '#4a5568'}
THEMES = {
    'light': {'Window': '#efefef', 'WindowText': '#1a1a1a', 'Base': '#ffffff', 'AlternateBase': '#f4f4f4', 'Text': '#1a1a1a',
              'Button': '#e6e6e6', 'ButtonText': '#1a1a1a', 'ToolTipBase': '#fff8d6', 'ToolTipText': '#222222',
              'PlaceholderText': '#8a8a8a', 'Highlight': '#2e86de', 'HighlightedText': '#ffffff', 'BrightText': '#ffffff',
              'Link': '#1a6fd1'},
    'dark': {'Window': '#2b2d30', 'WindowText': '#e4e6e8', 'Base': '#1f2023', 'AlternateBase': '#26282b', 'Text': '#e4e6e8',
             'Button': '#3b3e43', 'ButtonText': '#e4e6e8', 'ToolTipBase': '#3b3e43', 'ToolTipText': '#e4e6e8',
             'PlaceholderText': '#8b8f94', 'Highlight': '#2e6fb7', 'HighlightedText': '#ffffff', 'BrightText': '#ffffff',
             'Link': '#6cb0ff'},
}


def build_palette(app):
    """Тема (системная / светлая / тёмная) и отдельные цвета поверх неё. Цвет текста на изменённом фоне подбирается сам."""
    R = QPalette.ColorRole
    th = CFG.get('theme', 'system')
    pal = QPalette(app.palette())
    if th in THEMES:
        pal = QPalette()
        for name, col in THEMES[th].items():
            pal.setColor(getattr(R, name), QColor(col))
    for key, role, txt in (('window_color', R.Window, R.WindowText), ('base_color', R.Base, R.Text),
                           ('button_color', R.Button, R.ButtonText)):
        v = CFG.get(key)
        if v and QColor(v).isValid():
            c = QColor(v)
            pal.setColor(role, c)
            pal.setColor(txt, QColor(core.text_on(c.name())))
            if role == R.Base:
                pal.setColor(R.AlternateBase, QColor(core.shade(c.name(), 0.96) if c.lightness() > 128 else core.lighten(c.name(), 0.05)))
    b = pal.color(R.Button).name()          # «объём» стиля Fusion считается от цвета кнопки
    pal.setColor(R.Light, QColor(core.lighten(b, 0.5)))
    pal.setColor(R.Midlight, QColor(core.lighten(b, 0.25)))
    pal.setColor(R.Mid, QColor(core.shade(b, 0.7)))
    pal.setColor(R.Dark, QColor(core.shade(b, 0.55)))
    pal.setColor(R.Shadow, QColor(core.shade(b, 0.3)))
    for role in (R.WindowText, R.Text, R.ButtonText):
        dis = QColor(pal.color(role))
        dis.setAlpha(110)
        pal.setColor(QPalette.ColorGroup.Disabled, role, dis)
    return pal

# Вид кнопок (настройки button_style / button_radius); заполняется в setup_app
BTN_3D = True
BTN_RIM = 0         # толщина валика вокруг кнопки (стиль «с валиком»), px
BTN_R = 3


def _grad(top, bottom):
    return 'qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 %s, stop:1 %s)' % (top, bottom)


def btn3d_css(bg, fg=None, sunken=False, radius=None, padding='1px 6px'):
    """Объёмная кнопка: градиент сверху вниз, светлая кромка сверху и тёмная снизу; нажатая — наоборот."""
    r = BTN_R if radius is None else radius
    hi, lo = core.lighten(bg, 0.28), core.shade(bg, 0.86)
    dark, edge = core.shade(bg, 0.55), core.lighten(bg, 0.6)
    if sunken:
        body, top_b, bot_b = _grad(core.shade(bg, 0.8), core.shade(bg, 0.97)), '2px solid %s' % dark, '1px solid %s' % edge
        hov = _grad(core.shade(bg, 0.86), core.lighten(bg, 0.05))
    else:
        body, top_b, bot_b = _grad(hi, lo), '1px solid %s' % edge, '2px solid %s' % dark
        hov = _grad(core.lighten(bg, 0.45), core.lighten(bg, 0.05))
    side = '1px solid %s' % core.shade(bg, 0.65)
    rim = BTN_RIM
    if rim:                    # валик: широкая кромка — светлая сверху-слева, тёмная снизу-справа (у нажатой наоборот)
        li, da = core.lighten(bg, 0.6), core.shade(bg, 0.5)
        tl, br = (da, li) if sunken else (li, da)
        top_b = bot_b = side = None
        base = ('border-style: solid; border-width: %dpx; border-top-color: %s; border-left-color: %s; '
                'border-bottom-color: %s; border-right-color: %s; border-radius: %dpx; padding: %s;') % (rim, tl, tl, br, br, r, padding)
        pressed_b = 'border-top-color: %s; border-left-color: %s; border-bottom-color: %s; border-right-color: %s;' % (da, da, li, li)
    else:
        base = 'border-top: %s; border-bottom: %s; border-left: %s; border-right: %s; border-radius: %dpx; padding: %s;' % (
            top_b, bot_b, side, side, r, padding)
        pressed_b = 'border-top: 2px solid %s; border-bottom: 1px solid %s; padding-top: 2px;' % (dark, edge)
    col = ('color: %s;' % fg) if fg else ''
    return ('QPushButton { background: %s; %s %s }'
            'QPushButton:hover { background: %s; }'
            'QPushButton:pressed { background: %s; %s }'
            'QPushButton:checked { background: %s; %s }'
            'QPushButton:disabled { background: %s; color: #8a8a8a; border-color: %s; }') % (
        body, col, base, hov, _grad(core.shade(bg, 0.8), core.shade(bg, 0.97)), pressed_b,
        _grad(core.shade(bg, 0.8), core.shade(bg, 0.97)), pressed_b.replace('padding-top: 2px;', ''),
        core.shade(bg, 0.96), core.shade(bg, 0.8))


def apply_settings_qt(app):
    """То же, что apply_settings() в версии на Tk: итоговые шрифты и цвета (пусто в настройках = системное)."""
    c = dict(CFG)
    if DARK:
        for k, v in DARK_DEFAULTS.items():
            if c.get(k) == core.DEFAULT_SETTINGS[k]:
                c[k] = v
    pal = app.palette()
    sys_family = app.font().family()
    sys_fg = pal.color(QPalette.ColorRole.WindowText).name()
    sys_bg = pal.color(QPalette.ColorRole.Base).name()
    core.UI_FAMILY = c['font_family'] or sys_family
    core.GRAPH_FAMILY = c['graph_font_family'] or core.UI_FAMILY
    core.TEXT_COLOR = c['text_color'] or ''
    core.SLIDER_COLOR, core.SLIDER_TROUGH_COLOR, core.SELECTED_COLOR = c['slider_color'], c['slider_trough_color'], c['selected_color']
    core.HINT_COLOR, core.STATUS_COLOR, core.ERROR_COLOR, core.INFO_COLOR = (
        c['hint_color'], c['status_color'], c['error_color'], c['info_color'])
    core.PARAM_NAME_SIZE = c['param_name_size']
    core.VS_BG = c['graph_background'] or sys_bg
    core.VS_TEXT = c['graph_text_color'] or c['text_color'] or sys_fg
    core.VS_GRID = c['graph_grid_color'] or core.blend(core.VS_BG, core.VS_TEXT, 0.13)
    core.VS_AXIS = c['graph_axis_color'] or core.blend(core.VS_BG, core.VS_TEXT, 0.5)
    core.VS_IN, core.VS_OUT, core.VS_WARN = c['graph_input_color'], c['graph_output_color'], c['graph_warn_color']
    core.GRAPH_IN_W, core.GRAPH_OUT_W, core.GRAPH_GRID_W = c['graph_input_width'], c['graph_output_width'], c['graph_grid_width']


def qfont(size, bold=False):
    """Шрифт интерфейса: размер задаётся в «условных» единицах × масштаб (как ui_font в версии на Tk), в пунктах."""
    f = QFont(core.UI_FAMILY)
    f.setPointSizeF(max(6.0, fs(size) * LABEL_FONT_K))
    f.setBold(bool(bold))
    return f


def setup_app(app):
    """Базовый шрифт и стиль приложения: размер = (из настроек или системный) × масштаб; стиль Fusion (как тема clam в Tk)."""
    app.setStyle('Fusion')
    base = float(CFG['font_size'] or app.font().pointSizeF() or 10)
    f = QFont(app.font())
    if CFG['font_family']:
        f.setFamily(CFG['font_family'])
    f.setPointSizeF(max(6.0, base * core.SCALE * WINDOW_FONT_K))
    app.setFont(f)
    pal = build_palette(app)
    app.setPalette(pal)
    global DARK
    DARK = pal.color(QPalette.ColorRole.Window).lightness() < 128
    apply_settings_qt(app)
    if core.TEXT_COLOR:
        pal = app.palette()
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
            pal.setColor(role, QColor(core.TEXT_COLOR))
        app.setPalette(pal)
    global BTN_3D, BTN_R, BTN_RIM
    BTN_3D = CFG.get('button_style', '3d') in ('3d', 'ridge')
    BTN_RIM = max(1, int(CFG.get('button_rim', 3))) if CFG.get('button_style') == 'ridge' else 0
    BTN_R = max(0, fs(CFG.get('button_radius', 3)))
    btn_rule = btn3d_css(app.palette().color(QPalette.ColorRole.Button).name()) if BTN_3D else ''
    sel, trough, sl = core.SELECTED_COLOR, core.SLIDER_TROUGH_COLOR, core.SLIDER_COLOR
    app.setStyleSheet(btn_rule + slider_css(sel, trough, sl) + '''
        QToolTip { background: %(tb)s; color: %(tc)s; border: 1px solid #777777; padding: 3px 6px; font-size: %(ts)dpt; }
    ''' % {'tb': CFG['tooltip_background'], 'tc': CFG['tooltip_color'],
           'ts': max(6, int(round(fs(CFG['tooltip_size']) * LABEL_FONT_K)))})


def slider_css(sel, trough, sl):
    """Стиль горизонтальных ползунков. Объёмный вид: углублённый желоб и выпуклый движок с градиентом и кромками."""
    d = {'gh': max(4, fs(3)), 'gr': max(2, fs(2)), 'hw': max(10, fs(7)), 'hm': max(4, fs(3)), 'hr': max(4, fs(3)),
         'trough': trough, 'sl': sl, 'sld': core.shade(sl, 0.7), 'slh': core.shade(sl, 1.15), 'sel': sel, 'seld': core.shade(sel, 0.65)}
    if not BTN_3D:
        return '''
        QSlider::groove:horizontal { height: %(gh)dpx; background: %(trough)s; border-radius: %(gr)dpx; }
        QSlider::sub-page:horizontal { background: %(trough)s; border-radius: %(gr)dpx; }
        QSlider::handle:horizontal { background: %(sl)s; width: %(hw)dpx; margin: -%(hm)dpx 0; border-radius: %(hr)dpx;
                                     border: 1px solid %(sld)s; }
        QSlider::handle:horizontal:hover { background: %(slh)s; }
        QSlider::handle:horizontal:focus { background: %(sel)s; border: 1px solid %(seld)s; }
    ''' % d

    def handle(col, pressed=False):
        # кромка: светлая сверху-слева, тёмная снизу-справа (у «валика» — толще)
        w = min(BTN_RIM, 3) if BTN_RIM else 1
        lt, dk = core.lighten(col, 0.55), core.shade(col, 0.5)
        body = _grad(core.shade(col, 0.82), core.lighten(col, 0.3)) if pressed else _grad(core.lighten(col, 0.3), core.shade(col, 0.82))
        if pressed:
            lt, dk = dk, lt
        return ('background: %s; border-style: solid; border-width: %dpx; border-top-color: %s; border-left-color: %s; '
                'border-bottom-color: %s; border-right-color: %s;') % (body, w, lt, lt, dk, dk)
    d.update({'gh': max(6, fs(4)),
              'gdark': core.shade(trough, 0.62), 'glight': core.lighten(trough, 0.55),
              'gbody': _grad(core.shade(trough, 0.8), core.lighten(trough, 0.12)),
              'hn': handle(sl), 'hh': handle(core.lighten(sl, 0.2)), 'hf': handle(sel),
              'hp': handle(sl, True)})
    return '''
        QSlider::groove:horizontal { height: %(gh)dpx; background: %(gbody)s; border-radius: %(gr)dpx;
                                     border-top: 1px solid %(gdark)s; border-left: 1px solid %(gdark)s;
                                     border-bottom: 1px solid %(glight)s; border-right: 1px solid %(glight)s; }
        QSlider::sub-page:horizontal { background: transparent; }
        QSlider::handle:horizontal { %(hn)s width: %(hw)dpx; margin: -%(hm)dpx 0; border-radius: %(hr)dpx; }
        QSlider::handle:horizontal:hover { %(hh)s }
        QSlider::handle:horizontal:focus { %(hf)s }
        QSlider::handle:horizontal:pressed { %(hp)s }
    ''' % d


_ICONS = {}


def make_icon(name):
    """QIcon из PNG, нарисованного ядром (core.icon_png): тот же набор значков, что в версии на Tk."""
    if name not in _ICONS:
        size = max(16, fs(13))
        try:
            pm = QPixmap()
            pm.loadFromData(core.icon_png(name, size, scalable=True))
            if not pm.isNull() and pm.width() != size:          # свой значок другого размера — масштабируем
                pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            if DARK and not pm.isNull():            # тёмные штрихи значков на тёмном фоне не видны — светлим их
                img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
                src = QColor(core.ICON_DARK)
                for y in range(img.height()):
                    for x in range(img.width()):
                        px = img.pixelColor(x, y)
                        if px.alpha() and abs(px.red() - src.red()) + abs(px.green() - src.green()) + abs(px.blue() - src.blue()) < 60:
                            img.setPixelColor(x, y, QColor(216, 224, 230, px.alpha()))
                pm = QPixmap.fromImage(img)
            _ICONS[name] = QIcon(pm) if not pm.isNull() else None
        except Exception:       # noqa: BLE001
            _ICONS[name] = None
    return _ICONS[name]


def icon_button(icon, tip, command, fallback=''):
    """Кнопка-пиктограмма с подсказкой; без значка — обычная кнопка с текстом."""
    ic = make_icon(icon)
    b = QPushButton()
    if ic is not None:
        b.setIcon(ic)
        b.setIconSize(QSize(max(16, fs(13)), max(16, fs(13))))
    else:
        b.setText(fallback or tip)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    b.clicked.connect(lambda _checked=False: command())
    return b


def btn_text():
    """Цвет текста обычной кнопки из текущей палитры."""
    return QApplication.instance().palette().color(QPalette.ColorRole.ButtonText).name()


def lines_height(widget, n):
    """Высота текстового поля на n строк (как height=n в Tk)."""
    fm = QFontMetrics(widget.font())
    return n * fm.lineSpacing() + 2 * widget.frameWidth() + 12


# ============================================================================
#  Мелкие виджеты
# ============================================================================
class ClickLabel(QLabel):
    """QLabel, по щелчку вызывающий on_click (выбор параметра щелчком по названию)."""
    on_click = None

    def mousePressEvent(self, e):
        if self.on_click:
            self.on_click()
        super().mousePressEvent(e)


class ClickFrame(QFrame):
    on_click = None

    def mousePressEvent(self, e):
        if self.on_click:
            self.on_click()
        super().mousePressEvent(e)


class NudgeEdit(QLineEdit):
    """Поле ввода: ↑/↓ меняют число (Shift — крупнее); если в поле не число — ничего не происходит."""

    def __init__(self, nudge, parent=None):
        super().__init__(parent)
        self.nudge = nudge          # функция (направление, крупно) -> новый текст или None

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            big = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            nv = self.nudge(1 if k == Qt.Key.Key_Up else -1, big)
            if nv is not None:
                self.setText(nv)
            e.accept()
            return
        super().keyPressEvent(e)


class NoWheelCombo(QComboBox):
    """Список без смены значения колёсиком мыши: колесо прокручивает окно параметров, а не меняет параметр."""

    def wheelEvent(self, e):
        e.ignore()


class LabSlider(QSlider):
    """Ползунок 0…1000 с клавишами как в версии на Tk: ←/↓ и →/↑ — шаг, Shift или PgUp/PgDn — крупный шаг, Home/End."""

    def __init__(self, step, home, end, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.step, self.home, self.end = step, home, end
        self.setRange(0, 1000)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)         # щелчок выбирает ползунок

    def wheelEvent(self, e):
        e.ignore()                                              # колесо прокручивает окно, значение не меняет

    def keyPressEvent(self, e):
        k, shift = e.key(), bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        K = Qt.Key
        if k in (K.Key_Left, K.Key_Down):
            self.step(-1, shift)
        elif k in (K.Key_Right, K.Key_Up):
            self.step(1, shift)
        elif k == K.Key_PageDown:
            self.step(-1, True)
        elif k == K.Key_PageUp:
            self.step(1, True)
        elif k == K.Key_Home:
            self.home()
        elif k == K.Key_End:
            self.end()
        else:
            super().keyPressEvent(e)
            return
        e.accept()


class Bridge(QObject):
    """Передаёт сообщения фоновых потоков в главный поток: очередь + таймер (как _poll в версии на Tk)."""

    def __init__(self, handler, parent=None):
        super().__init__(parent)
        self.q = queue.Queue()
        self.handler = handler
        self.timer = QTimer(self)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._poll)
        self.timer.start()

    def _poll(self):
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                break
            self.handler(kind, payload)


# ============================================================================
#  Окно «виртуальный сигнал»: график рисуется из тех же примитивов, что и в версии на Tk (core.vs_prims)
# ============================================================================
def _qcolor(c, default='#000000'):
    col = QColor(c) if c else QColor()
    return col if col.isValid() else QColor(default)


class PrimsWidget(QWidget):
    """Холст: рисует список примитивов ядра ('rect', 'line', 'poly', 'image', 'text') — аналог draw_prims из версии на Tk."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.prims = []
        self.on_resize = None            # вызывается при смене размера (нужно перестроить примитивы)
        self._images = {}
        self.setAutoFillBackground(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(40, 40)

    def set_prims(self, prims):
        self.prims = prims
        self._images = {}
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.on_resize:
            self.on_resize()

    def _image(self, png):
        img = self._images.get(id(png))
        if img is None:
            img = QImage()
            img.loadFromData(png)
            self._images[id(png)] = img
        return img

    def paintEvent(self, _e):
        qp = QPainter(self)
        qp.fillRect(self.rect(), _qcolor(core.VS_BG, '#ffffff'))
        qp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for p in self.prims:
            kind = p[0]
            if kind == 'rect':
                _, x0, y0, x1, y1, fill, outline = p
                qp.setBrush(QBrush(_qcolor(fill)) if fill else Qt.BrushStyle.NoBrush)
                qp.setPen(QPen(_qcolor(outline), 1) if outline else Qt.PenStyle.NoPen)
                qp.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))
            elif kind == 'image':
                _, x0, y0, x1, y1, png = p
                img = self._image(png)
                if img.isNull():
                    qp.fillRect(QRectF(x0, y0, x1 - x0, y1 - y0), QColor('#444444'))
                else:
                    qp.drawImage(QRectF(int(x0), int(y0), x1 - x0, y1 - y0), img)
            elif kind == 'poly':
                _, pts, fill, outline, width = p
                qp.setBrush(QBrush(_qcolor(fill)) if fill else Qt.BrushStyle.NoBrush)
                qp.setPen(QPen(_qcolor(outline), max(1, width or 1)) if outline and width else Qt.PenStyle.NoPen)
                qp.drawPolygon(QPolygonF([QPointF(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2)]))
            elif kind == 'line':
                _, pts, color, width, _dash = p
                pen = QPen(_qcolor(color), width)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                qp.setPen(pen)
                qp.setBrush(Qt.BrushStyle.NoBrush)
                qp.drawPolyline(QPolygonF([QPointF(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2)]))
            else:
                _, x, y, text, color, anchor, size, bold = p
                f = QFont(core.GRAPH_FAMILY)
                f.setPixelSize(max(4, int(round(size))))
                f.setBold(bool(bold))
                qp.setFont(f)
                qp.setPen(QPen(_qcolor(color)))
                qp.setBrush(Qt.BrushStyle.NoBrush)
                fm = QFontMetrics(f)
                tw, th = fm.horizontalAdvance(text), fm.height()
                tx = x if 'w' in anchor else x - tw if 'e' in anchor else x - tw / 2.0
                ty = y if 'n' in anchor else y - th if 's' in anchor else y - th / 2.0
                qp.drawText(QPointF(tx, ty + fm.ascent()), text)
        qp.end()


class SignalWindow(QWidget):
    """Плавающее окно «виртуальный сигнал»: что цепочка делает с тестовым шумом/тоном (без звука)."""

    def __init__(self, app):
        super().__init__(app, Qt.WindowType.Window)
        self.app = app
        self.alive = True
        self.gen = 0
        self.res = None
        self.cache = {}
        self.q = queue.Queue()
        self.n_req = self.n_done = 0
        self.setWindowTitle(tr('init__.1'))
        self.resize(fs(520), fs(340))
        self.setMinimumSize(fs(300), fs(200))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        zw = QFontMetrics(self.font()).horizontalAdvance('0')

        def row(top, bottom):
            h = QHBoxLayout()
            h.setContentsMargins(6, top, 6, bottom)
            lay.addLayout(h)
            return h
        bar = row(4, 4)
        self.mode = QComboBox()
        self.mode.addItems([tr(m[1]) for m in core.VS_MODES])
        self.mode.setMinimumContentsLength(26)
        self.mode.activated.connect(lambda _i: self._on_mode())
        bar.addWidget(self.mode)
        bar.addSpacing(6)
        bar.addWidget(icon_button('refresh', tr('init__.2'), lambda: self.request(0), tr('init__.3')))
        bar.addSpacing(6)
        self.topmost = QCheckBox(tr('init__.4'))
        self.topmost.setChecked(True)
        self.topmost.toggled.connect(lambda _c: self._apply_topmost())
        bar.addWidget(self.topmost)
        # цветовая гамма спектрограммы и «водопада»: D (по умолчанию) R G B BW; включённая кнопка подсвечена ободком своего цвета
        core.set_heat(core.CFG['heat_scheme'], core.CFG['heat_brightness'], core.CFG['heat_haze'])   # гамма, яркость и дымка прошлого раза
        bar.addSpacing(10)
        self.heat_edges, self.heat_btns = {}, []
        for k in core.HEAT_ORDER:
            edge = QFrame()
            edge.setObjectName('heatedge')
            el = QHBoxLayout(edge)
            el.setContentsMargins(2, 2, 2, 2)
            hb = QPushButton(k)
            self.heat_btns.append(hb)
            hb.setFixedWidth(max(fs(28), hb.fontMetrics().horizontalAdvance(k) + fs(14)))
            hb.setToolTip(tr('vsw.heat_' + k))
            hb.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            hb.clicked.connect(lambda _c=False, k=k: self._set_heat(k))
            el.addWidget(hb)
            bar.addWidget(edge)
            self.heat_edges[k] = edge
        self._heat_sync()
        bar.addStretch(1)

        bar4 = row(0, 0)                    # яркость спектрограммы: ползунок и «Дымка»
        self.bright_title = QLabel(tr('vsw.bright'))
        bar4.addWidget(self.bright_title)
        self.bright = QSlider(Qt.Orientation.Horizontal)
        self.bright.setRange(20, 100)
        self.bright.setValue(core.HEAT_BRIGHT)
        self.bright.setMinimumWidth(fs(150))
        self.bright.setToolTip(tr('vsw.bright_tip'))
        bar4.addWidget(self.bright)
        self.bright_lbl = QLabel('%d%%' % core.HEAT_BRIGHT)
        self.bright_lbl.setMinimumWidth(QFontMetrics(self.font()).horizontalAdvance('100%') + 4)
        bar4.addWidget(self.bright_lbl)
        self.haze = QCheckBox(tr('vsw.haze'))
        self.haze.setChecked(core.HEAT_HAZE)
        self.haze.setToolTip(tr('vsw.haze_tip'))
        bar4.addSpacing(10)
        bar4.addWidget(self.haze)
        bar4.addStretch(1)
        self._heat_timer = QTimer(self)
        self._heat_timer.setSingleShot(True)
        self._heat_timer.timeout.connect(self._heat_apply)
        self.bright.valueChanged.connect(self._on_bright)
        self.haze.toggled.connect(lambda _c: self._heat_apply())

        bar2 = row(0, 0)
        bar2.addWidget(QLabel(tr('init__.5')))
        self.freq = QLineEdit('1000')
        self.freq.setFixedWidth(zw * 8)
        bar2.addWidget(self.freq)
        bar2.addSpacing(8)
        bar2.addWidget(QLabel(tr('init__.6')))
        self.level = QLineEdit('-12')
        self.level.setFixedWidth(zw * 7)
        bar2.addWidget(self.level)
        bar2.addSpacing(8)
        self.rb_chain = QRadioButton(tr('init__.7'))
        self.rb_chain.setChecked(True)
        self.rb_sel = QRadioButton(tr('init__.8'))
        for rb in (self.rb_chain, self.rb_sel):
            rb.toggled.connect(lambda _c: self.request())
        bar2.addWidget(self.rb_chain)
        bar2.addSpacing(6)
        bar2.addWidget(self.rb_sel)
        bar2.addStretch(1)
        self.freq.textChanged.connect(lambda _t: self.request(700))
        self.level.textChanged.connect(lambda _t: self.request(700))

        bar3 = row(2, 2)                                        # цвет шума, его распределение, источник
        bar3.addWidget(QLabel(tr('vsw.color')))
        self.color = QComboBox()
        self.color.addItems([tr('noise.' + c) for c in core.NOISE_COLORS])
        self.color.setMinimumContentsLength(14)
        self.color.activated.connect(lambda _i: self.request(50))
        bar3.addWidget(self.color)
        bar3.addSpacing(8)
        self.gauss = QPushButton(tr('vsw.gauss'))                # обычная кнопка, как остальные; «включено» — вдавленная
        self.gauss.setCheckable(True)
        self.gauss.setToolTip(tr('vsw.gauss_tip'))
        self.gauss.toggled.connect(self._gauss_sync)
        self.gauss.toggled.connect(lambda _c: self.request(50))
        bar3.addWidget(self.gauss)
        bar3.addSpacing(10)
        bar3.addWidget(QLabel(tr('vsw.src')))
        self.src = QComboBox()
        self.src.addItems([tr('vs2.src_noise_n'), tr('vs2.src_sweep_n')])
        self.src.setMinimumContentsLength(16)
        self.src.activated.connect(lambda _i: self.request(50))
        bar3.addWidget(self.src)
        bar3.addStretch(1)

        self.canvas = PrimsWidget()
        self.canvas.on_resize = self.redraw
        cl = QHBoxLayout()
        cl.setContentsMargins(4, 4, 4, 0)
        cl.addWidget(self.canvas)
        lay.addLayout(cl, 1)
        self.note = QLabel('')
        self.note.setWordWrap(True)
        self.note.setContentsMargins(8, 2, 8, 0)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(self.note)
        self.status = QLabel('')
        self.status.setStyleSheet('color: %s' % core.HINT_COLOR)
        self.status.setFont(qfont(6))
        self.status.setContentsMargins(8, 0, 8, 4)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(self.status)

        self._req_timer = QTimer(self)
        self._req_timer.setSingleShot(True)
        self._req_timer.timeout.connect(self._run)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(100)
        self._tick_timer.timeout.connect(self._tick)
        self._tick_timer.start()
        self._apply_topmost()
        self._on_mode()

    def _tick(self):
        """Забирает готовые результаты из очереди окна (в основном потоке)."""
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
            self.status.setText(tr('tick.1') % e)
            self.app.log(tr('tick.2') % (e, traceback.format_exc()))

    # -- управление
    def _heat_sync(self):
        for k, edge in self.heat_edges.items():
            on = core.HEAT_NOW == k
            edge.setStyleSheet('QFrame#heatedge { background: %s; border-radius: 4px; %s}' % (
                core.HEAT_EDGE[k] if on else 'transparent', 'border: 1px solid #555555; ' if on and k == 'BW' else ''))

    def _set_heat(self, key):
        """Выбор цветовой гаммы: нажатие на уже включённую кнопку ничего не делает, остальные выключаются."""
        if key == core.HEAT_NOW:
            return
        core.set_heat(key)
        self._heat_sync()
        self.redraw()
        core.CFG['heat_scheme'] = key
        self._heat_save()

    def _on_bright(self, v):
        self.bright_lbl.setText('%d%%' % v)
        self._heat_timer.start(80)                  # не перерисовывать на каждый пиксель движения ползунка

    def _heat_apply(self):
        b = self.bright.value()
        core.set_heat(bright=b, haze=self.haze.isChecked())
        self.redraw()
        core.CFG['heat_brightness'], core.CFG['heat_haze'] = b, 1 if self.haze.isChecked() else 0
        self._heat_save()

    def _heat_save(self):
        try:
            core.save_settings()
        except OSError as e:
            self.app.log(tr('lang.save_failed') % e)

    def _apply_topmost(self):
        on = self.topmost.isChecked()
        vis = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(on))
        if vis:
            self.show()          # смена флагов окна скрывает его — показываем снова

    def mode_key(self):
        return core.VS_MODES[max(0, self.mode.currentIndex())][0]

    def color_key(self):
        return core.NOISE_COLORS[max(0, self.color.currentIndex())]

    def src_key(self):
        return 'sweep' if self.src.currentIndex() == 1 else 'noise'

    def scope_is_sel(self):
        return self.rb_sel.isChecked()

    def _gauss_sync(self, _c=None):
        base = self.palette().button().color().name()
        self.gauss.setStyleSheet(button_css(core.shade(base, 0.85) if self.gauss.isChecked() else base,
                                            sunken=self.gauss.isChecked()))

    def _on_mode(self):
        m = self.mode_key()
        spec = m in core.VS_SPEC_MODES            # палитра и яркость нужны только графикам спектра во времени
        for w in self.heat_btns + [self.bright, self.bright_lbl, self.bright_title, self.haze]:
            w.setEnabled(spec)
        for edge in self.heat_edges.values():
            edge.setEnabled(spec)
        self._gauss_sync()
        self.freq.setEnabled(m in core.VS_NEED_FREQ)
        noise = m in core.VS_NEED_NOISE
        self.color.setEnabled(noise)
        self.gauss.setEnabled(noise)
        self.src.setEnabled(m in core.VS_SPEC_MODES)
        self.request(50)

    def closeEvent(self, e):
        self.alive = False
        self._req_timer.stop()
        self._tick_timer.stop()
        super().closeEvent(e)

    def chain(self):
        app = self.app
        if self.scope_is_sel():
            i = app.selected_index()
            if i is not None and i < len(app.chain):
                return core.fmt_filter(app.chain[i])
        return app.chain_string()

    def request(self, delay=450):
        """Пересчитать (с задержкой, чтобы не считать на каждое движение ползунка)."""
        if self.alive:
            self._req_timer.start(int(delay))

    def _run(self):
        if not self.alive or not self.app.ff:
            return
        mode = self.mode_key()
        freq = core.to_number(self.freq.text())
        level = core.to_number(self.level.text())
        freq = min(20000.0, max(20.0, freq)) if freq else 1000.0
        level = min(0.0, max(-80.0, level)) if level is not None else -12.0
        self.gen += 1
        self.n_req += 1
        self.status.setText(tr('run.1') % self.n_req)
        threading.Thread(target=self._work, args=(self.gen, mode, freq, level, self.chain(), self.color_key(),
                                                  bool(self.gauss.isChecked()), self.src_key()), daemon=True).start()

    def _work(self, gen, mode, freq, level, chain, color='white', gauss=False, src='noise'):
        t0 = time.time()
        try:
            res = core.vs_compute(self.app.ff, mode, freq, level, chain, self.cache, color, gauss, src)
        except BaseException as e:      # noqa: BLE001
            res = {'error': tr('vs_work.1') % (type(e).__name__, e)}
        self.q.put((gen, res, chain, time.time() - t0))

    def on_result(self, gen, res, chain, dt):
        if gen != self.gen or not self.alive:
            return          # пришёл устаревший результат
        self.res = res
        self.n_done += 1
        self.redraw()
        text, warn = core.vs_notes(res)
        self.note.setText(text)
        self.note.setStyleSheet('color: %s' % (core.VS_WARN if warn else core.TEXT_COLOR) if (warn or core.TEXT_COLOR) else '')
        shown = chain if len(chain) <= 140 else chain[:137] + '…'
        self.status.setText(tr('on_result.1') % (self.n_done, dt, shown or tr('on_result.2')))

    # -- рисование
    def redraw(self):
        if not self.alive or self.res is None:
            return
        w, h = self.canvas.width(), self.canvas.height()
        if w < 80 or h < 60:
            return
        self.canvas.set_prims(core.vs_prims(self.res, w, h, max(9, fs(CFG['graph_font_size']))))


# ============================================================================
#  «Патронташ», избранное, банк пресетов
# ============================================================================
def popup_menu(parent, spec, pos):
    """Контекстное меню по описанию: ('cmd', подпись, функция[, доступно]) | ('sub', подпись, [пункты]) | None (разделитель)."""
    m = QMenu(parent)

    def build(menu, items):
        for it in items:
            if it is None:
                menu.addSeparator()
            elif it[0] == 'sub':
                build(menu.addMenu(it[1]), it[2])
            else:
                act = menu.addAction(it[1])
                act.setEnabled(it[3] if len(it) > 3 else True)
                if it[2] is not None:
                    act.triggered.connect(lambda _c=False, fn=it[2]: fn())
    build(m, spec)
    m.exec(pos)


def button_css(bg, fg=None, sunken=False, radius=3, padding='1px 4px'):
    """Стиль кнопки с заданным фоном; sunken — «нажата» (вдавленная рамка)."""
    if BTN_3D and bg.startswith('#'):
        return btn3d_css(bg, fg, sunken, max(BTN_R // 2, radius) if radius < BTN_R else BTN_R, padding=padding)
    return ('QPushButton { background: %s; %s border: 2px %s %s; border-radius: %dpx; padding: 1px 4px; }'
            'QPushButton:hover { background: %s; }') % (
        bg, ('color: %s;' % fg) if fg else '', 'inset' if sunken else 'outset', core.shade(bg, 0.7) if bg.startswith('#') else '#888888',
        radius, core.lighten(bg, 0.25) if bg.startswith('#') else bg)


class WrapButton(QPushButton):
    """Кнопка с переносом текста по словам (у QPushButton его нет)."""

    def __init__(self, lines=2, chars=10, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        self.lbl = QLabel()
        self.lbl.setWordWrap(True)
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.lbl)
        fm = self.fontMetrics()
        self.setMinimumHeight(lines * fm.lineSpacing() + 14)
        self.setMinimumWidth(fm.horizontalAdvance('0') * chars + 16)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def set_look(self, text, bg, fg):
        self.lbl.setText(text)
        self.lbl.setStyleSheet('color: %s; background: transparent;' % fg)
        self.setStyleSheet(button_css(bg))


class BankPicker(QDialog):
    """Модальное окно «Назначить пресет из банка»: ряд цветных кнопок страниц и под ним пресеты выбранной страницы
    (не больше st.cap). После закрытия .result = id выбранного пресета или None."""

    def __init__(self, app, st, page, title):
        super().__init__(app)
        self.result, self.st = None, st
        self.setWindowTitle(title)
        self.setModal(True)
        self.page = page if 0 <= page < st.n_pages else 0
        lay = QVBoxLayout(self)
        self.lbl = QLabel()
        f = self.lbl.font()
        f.setBold(True)
        self.lbl.setFont(f)
        lay.addWidget(self.lbl)
        row = QHBoxLayout()
        row.setSpacing(2)
        self.pbtns = []
        for n in range(st.n_pages):
            b = QPushButton(str(n + 1))
            b.setFixedSize(34, 34)
            b.setToolTip('%d. %s' % (n + 1, st.page_name(n)))
            b.clicked.connect(lambda _=False, n=n: self.set_page(n))
            row.addWidget(b)
            self.pbtns.append(b)
        row.addStretch(1)
        lay.addLayout(row)
        gl = QGridLayout()
        self.cells = []
        for i in range(st.cap):
            b = QPushButton()
            b.setMinimumSize(96, 44)
            b.clicked.connect(lambda _=False, i=i: self.pick(i))
            gl.addWidget(b, i // st.pcols, i % st.pcols)
            self.cells.append(b)
        for c in range(st.pcols):
            gl.setColumnStretch(c, 1)
        lay.addLayout(gl)
        bb = QHBoxLayout()
        bb.addStretch(1)
        cancel = QPushButton(tr('pre.cancel'))
        cancel.clicked.connect(self.reject)
        bb.addWidget(cancel)
        lay.addLayout(bb)
        self.set_page(self.page)

    def set_page(self, n):
        self.page, st = n, self.st
        for i, b in enumerate(self.pbtns):
            col = st.page_color(i)
            b.setStyleSheet(button_css(col, core.text_on(col), sunken=i == n, radius=2, padding='0px 1px'))
        self.lbl.setText(tr('pre.page_title') % (n + 1, st.page_name(n)))
        col = st.page_color(n)
        self.ids = st.page_ids(n)[:st.cap]
        for i, b in enumerate(self.cells):
            if i < len(self.ids):
                p = st.items[self.ids[i]]
                b.setText(p['alias'])
                b.setEnabled(True)
                b.setToolTip(p['alias'] + ('\n' + core.loc(p['desc']) if p['desc'] else ''))
                b.setStyleSheet(button_css(core.lighten(col, 0.55), '#111111'))
            else:
                b.setText('')
                b.setEnabled(False)
                b.setToolTip('')
                b.setStyleSheet('')

    def pick(self, i):
        if i < len(self.ids):
            self.result = self.ids[i]
            self.accept()


class PopupCombo(QComboBox):
    """Выпадающий список, который перед открытием обновляет свои пункты (on_popup)."""

    def __init__(self, on_popup, parent=None):
        super().__init__(parent)
        self._on_popup = on_popup

    def showPopup(self):
        self._on_popup()
        super().showPopup()


class ParamsInner(QWidget):
    """Содержимое прокрутки параметров. У переносимых подписей «наименьшая высота» считается для самой узкой ширины
    (слово на строку) и сильно завышена — отсюда лишняя пустая часть в конце прокрутки. Поэтому наименьший размер не задаём:
    QScrollArea сама берёт высоту по текущей ширине (heightForWidth), то есть ровно по содержимому."""

    def minimumSizeHint(self):
        return QSize(0, 0)


class PresetDialog(QDialog):
    """Модальное окно «алиас (обязателен) + описание». После закрытия .result = (алиас, описание) или None."""

    def __init__(self, app, title, alias='', desc=''):
        super().__init__(app)
        self.result = None
        self.setWindowTitle(title)
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.addWidget(QLabel(tr('pre.dlg_alias')))
        self.alias = QLineEdit(alias)
        self.alias.setMinimumWidth(QFontMetrics(self.font()).horizontalAdvance('0') * 44)
        lay.addWidget(self.alias)
        lay.addSpacing(8)
        lay.addWidget(QLabel(tr('pre.dlg_desc')))
        self.desc = QPlainTextEdit(desc)
        self.desc.setFixedHeight(lines_height(self.desc, 4))
        lay.addWidget(self.desc)
        self.err = QLabel('')
        self.err.setStyleSheet('color: %s' % core.ERROR_COLOR)
        lay.addWidget(self.err)
        bb = QHBoxLayout()
        bb.addStretch(1)
        ok = QPushButton(tr('pre.ok'))
        ok.setDefault(True)
        ok.clicked.connect(self.ok)
        cancel = QPushButton(tr('pre.cancel'))
        cancel.clicked.connect(self.reject)
        bb.addWidget(ok)
        bb.addSpacing(6)
        bb.addWidget(cancel)
        lay.addLayout(bb)
        self.alias.returnPressed.connect(self.ok)
        self.alias.setFocus()

    def ok(self):
        a = self.alias.text().strip()
        if not a:
            self.err.setText(tr('pre.dlg_need_alias'))
            return
        self.result = (a, self.desc.toPlainText().strip())
        self.accept()


class PageDialog(QDialog):
    """Подпись и цвет страницы банка. После закрытия .result = (подпись, цвет) или None. Цвет цифры подбирается сам."""

    def __init__(self, app, n, parent=None):
        super().__init__(parent or app)
        self.result = None
        st = getattr(parent, 'st', None) or app.store
        self.setWindowTitle(tr('pre.page_dlg_title') % (n + 1))
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.addWidget(QLabel(tr('pre.page_dlg_name')))
        self.name = QLineEdit(st.page_name(n))
        self.name.setMinimumWidth(QFontMetrics(self.font()).horizontalAdvance('0') * 44)
        lay.addWidget(self.name)
        lay.addSpacing(8)
        cl = QLabel(tr('pre.page_dlg_color'))
        cl.setWordWrap(True)
        cl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(cl)
        row = QHBoxLayout()
        self.color = QLineEdit(st.page_color(n))
        self.color.setFixedWidth(QFontMetrics(self.font()).horizontalAdvance('0') * 12)
        row.addWidget(self.color)
        self.sw = QLabel(str(n + 1))
        self.sw.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sw.setFixedSize(QFontMetrics(self.font()).horizontalAdvance('0') * 5, QFontMetrics(self.font()).height() + 8)
        row.addWidget(self.sw)
        pick = QPushButton(tr('pre.page_dlg_pick'))
        pick.clicked.connect(self.pick)
        row.addWidget(pick)
        row.addStretch(1)
        lay.addLayout(row)
        self.err = QLabel('')
        self.err.setStyleSheet('color: %s' % core.ERROR_COLOR)
        lay.addWidget(self.err)
        bb = QHBoxLayout()
        bb.addStretch(1)
        ok = QPushButton(tr('pre.ok'))
        ok.setDefault(True)
        ok.clicked.connect(self.ok)
        cancel = QPushButton(tr('pre.cancel'))
        cancel.clicked.connect(self.reject)
        bb.addWidget(ok)
        bb.addSpacing(6)
        bb.addWidget(cancel)
        lay.addLayout(bb)
        self.color.textChanged.connect(lambda _t: self.paint())
        self.name.returnPressed.connect(self.ok)
        self.paint()
        self.name.setFocus()

    def paint(self):
        c = self.color.text().strip()
        if re.fullmatch(r'#[0-9a-fA-F]{6}', c):
            self.sw.setStyleSheet('background: %s; color: %s; border: 1px solid #555555;' % (c, core.text_on(c)))

    def pick(self):
        cur = QColor(self.color.text().strip())
        c = QColorDialog.getColor(cur if cur.isValid() else QColor('#ffffff'), self)
        if c.isValid():
            self.color.setText(c.name())

    def ok(self):
        c = self.color.text().strip()
        if c and not re.fullmatch(r'#[0-9a-fA-F]{6}', c):
            self.err.setText(tr('pre.page_dlg_bad_color'))
            return
        self.result = (self.name.text().strip(), c)
        self.accept()


class LogWindow(QWidget):
    """Окно журнала: прокручиваемый список сообщений, «Сохранить в файл», «Очистить». Новые сообщения появляются сразу."""

    def __init__(self, app):
        super().__init__(app, Qt.WindowType.Window)
        self.app = app
        self.alive = True
        self.setWindowTitle(tr('log.title'))
        self.resize(fs(760), fs(360))
        self.setMinimumSize(fs(360), fs(160))
        QShortcut(QKeySequence('Esc'), self, activated=self.close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        bar.addWidget(icon_button('save', tr('log.save_tip'), self.save, tr('log.save')))
        bar.addSpacing(6)
        bar.addWidget(icon_button('clear', tr('log.clear_tip'), self.clear, tr('log.clear')))
        bar.addSpacing(8)
        self.count = QLabel('')
        self.count.setStyleSheet('color: %s' % core.HINT_COLOR)
        bar.addWidget(self.count)
        bar.addStretch(1)
        lay.addLayout(bar)
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        self.fill()

    def _html(self, it):
        t, lvl, x = it
        col = {'ok': core.INFO_COLOR, 'warn': core.LOG_WARN_COLOR, 'err': core.ERROR_COLOR}[lvl]
        return '<span style="color:%s">[%s]</span> <span style="color:%s">%s</span><br>' % (
            core.HINT_COLOR, t, col, html.escape(x).replace('\n', '<br>'))

    def _scroll(self):
        sb = self.text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def fill(self):
        self.text.setHtml(''.join(self._html(it) for it in self.app.logbook.items))
        self._scroll()
        self.count.setText(tr('log.count') % len(self.app.logbook.items))

    def append(self, it):
        self.text.moveCursor(QTextCursor.MoveOperation.End)
        self.text.insertHtml(self._html(it))
        self._scroll()
        self.count.setText(tr('log.count') % len(self.app.logbook.items))

    def save(self):
        book = self.app.logbook
        if not book.items:
            self.app.status.setText(tr('log.empty'))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr('log.save_tip'), 'ffmpeg_filter_lab.log.txt',
                                              '%s (*.txt);;%s (*.*)' % (tr('save_chain_file.2'), tr('open_file.2')))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += '.txt'
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(book.as_text())
        except OSError as e:
            self.app.status.setText(tr('log.save_fail') % e)
            return
        self.app.status.setText(tr('log.saved') + path)

    def clear(self):
        self.app.log_clear()
        self.fill()

    def closeEvent(self, e):
        self.alive = False
        if self.app.logwin is self:
            self.app.logwin = None
        super().closeEvent(e)


class FavoritesPanel(QWidget):
    """Небольшая панель «Избранное»: 12 мест, 3 строки по 4. Левый щелчок — выбрать пресет, правый — назначить."""

    def __init__(self, app):
        super().__init__(app, Qt.WindowType.Tool)
        self.app = app
        self.st = st = app.store                      # хранилище режима, в котором открыта панель (при смене режима панель открывается заново)
        self.alive = True
        self.setWindowTitle(tr('pre.fav_title') + (' — ' + tr('gt.mode_tpl') if st.tpl else ''))
        lay = QGridLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        self.btns = []
        for i in range(st.fav_size):
            b = WrapButton(2, 16)
            b.clicked.connect(lambda _c=False, i=i: self.pick(i))
            b.customContextMenuRequested.connect(lambda pt, i=i, b=b: app.slot_menu('fav', i, b.mapToGlobal(pt)))
            lay.addWidget(b, i // st.fav_cols, i % st.fav_cols)
            self.btns.append(b)
        hint = QLabel(tr('pre.fav_hint'))
        hint.setStyleSheet('color: %s' % core.HINT_COLOR)
        lay.addWidget(hint, st.fav_size // st.fav_cols, 0, 1, st.fav_cols)
        QShortcut(QKeySequence('Esc'), self, activated=self.close)
        self.refresh()
        self.adjustSize()
        self.setFixedSize(self.sizeHint())
        b = app.fav_btn
        self.move(b.mapToGlobal(b.rect().bottomLeft()))

    def refresh(self):
        st = self.st
        base = self.palette().button().color().name()
        for i, b in enumerate(self.btns):
            pid = st.at('fav', i)
            if pid:
                p = st.items[pid]
                b.set_look('%d. %s' % (i + 1, p['alias']), base, core.TEXT_COLOR or btn_text())
                b.setToolTip(p['alias'] + ('\n' + core.loc(p['desc']) if p['desc'] else '') + '\n' + tr('pre.fav_hint'))
            else:
                b.set_look('%d. %s' % (i + 1, tr('pre.fav_empty')), base, core.HINT_COLOR)
                b.setToolTip(tr('pre.fav_tip_empty'))

    def pick(self, i):
        pid = self.st.at('fav', i)
        if pid is None:
            self.app.status.setText(tr('pre.slot_empty') % core.place_name('fav', i))
            return
        self.close()
        self.app.load_preset(pid)

    def closeEvent(self, e):
        self.alive = False
        if self.app.fav is self:
            self.app.fav = None
        super().closeEvent(e)


class PresetsWindow(QWidget):
    """Окно пресетов: банк и все места (патронташ, избранное). Здесь же алиасы, описания и назначение мест."""

    def __init__(self, app):
        super().__init__(app, Qt.WindowType.Window)
        self.app = app
        self.alive = True
        self.st = st = app.store                      # хранилище режима, в котором открыто окно (при смене режима окно открывается заново)
        self.places = ([('bank', i) for i in range(st.n_pages)] + [('belt', i) for i in range(core.BELT_SIZE)]
                       + [('fav', i) for i in range(st.fav_size)])
        self.setWindowTitle(tr('pre.win_title') + (' — ' + tr('gt.mode_tpl') if st.tpl else ''))
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(min(fs(960), scr.width() - 40), min(fs(700), scr.height() - 80))
        self.setMinimumSize(fs(780), fs(360))
        QShortcut(QKeySequence('Esc'), self, activated=lambda: self.close() if QApplication.activeModalWidget() is None else None)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sc = QScrollArea()                      # всё содержимое прокручивается: форма внизу достижима при любой высоте окна
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(sc)
        body = QWidget()
        sc.setWidget(body)
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.page = app.bank_page               # при запуске программы — страница 1; дальше помнится
        self.by_pid = {}
        self._build_pages()

        bar = QHBoxLayout()
        bar.setContentsMargins(6, 6, 6, 2)
        bar.addWidget(QLabel(tr('pre.search')))
        self.q = QLineEdit()
        self.q.setFixedWidth(QFontMetrics(self.q.font()).horizontalAdvance('0') * 30)
        self.q.textChanged.connect(lambda _t: self.refresh())
        bar.addWidget(self.q)
        self.count = QLabel('')
        self.count.setStyleSheet('color: %s' % core.HINT_COLOR)
        bar.addWidget(self.count)
        bar.addStretch(1)
        self.body.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels([tr(k) for k in ('pre.col_id', 'pre.col_alias', 'pre.col_place', 'pre.col_desc')])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for c, w in enumerate((44, fs(150), fs(130))):
            self.tree.setColumnWidth(c, w)
        self.tree.header().setStretchLastSection(True)
        self.tree.setFixedHeight(self.tree.header().sizeHint().height() + 4 * (QFontMetrics(self.font()).lineSpacing() + 8) + 6)
        self.tree.itemSelectionChanged.connect(self.on_select)
        self.tree.itemDoubleClicked.connect(lambda _i, _c: self.apply())
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.on_right)
        tl = QHBoxLayout()
        tl.setContentsMargins(6, 2, 6, 2)
        tl.addWidget(self.tree)
        self.body.addLayout(tl)

        form = QGridLayout()
        form.setContentsMargins(6, 4, 6, 6)
        form.setColumnStretch(1, 1)
        top = Qt.AlignmentFlag.AlignTop
        form.addWidget(QLabel(tr('pre.f_alias')), 0, 0)
        self.alias = QLineEdit()
        form.addWidget(self.alias, 0, 1)
        form.addWidget(QLabel(tr('pre.f_desc')), 1, 0, top)
        self.desc = QPlainTextEdit()
        self.desc.setFixedHeight(lines_height(self.desc, 2))
        form.addWidget(self.desc, 1, 1)
        form.addWidget(QLabel(tr('pre.f_chain')), 2, 0, top)
        self.chain = QPlainTextEdit()
        self.chain.setReadOnly(True)
        self.chain.setFixedHeight(lines_height(self.chain, 2))
        form.addWidget(self.chain, 2, 1)
        form.addWidget(QLabel(tr('pre.f_place')), 3, 0)
        pf = QHBoxLayout()
        self.place = QComboBox()
        self.place.addItems([core.place_name(k, s) for k, s in self.places])
        self.place.setMinimumContentsLength(22)
        self.place.setCurrentIndex(-1)
        pf.addWidget(self.place)
        pf.addSpacing(6)
        b = QPushButton(tr('pre.b_assign'))
        b.clicked.connect(self.assign)
        pf.addWidget(b)
        pf.addStretch(1)
        form.addLayout(pf, 3, 1)
        self.msg = QLabel('')
        self.msg.setStyleSheet('color: %s' % core.ERROR_COLOR)
        form.addWidget(self.msg, 4, 1)
        bb = QHBoxLayout()
        for k, cmd in (('pre.b_apply', self.apply), ('pre.b_save_text', self.save_text), ('pre.b_update', self.update_chain),
                       ('pre.b_new', self.new), ('pre.b_delete', self.delete)):
            b = QPushButton(tr(k))
            b.clicked.connect(lambda _c=False, cmd=cmd: cmd())
            bb.addWidget(b)
            bb.addSpacing(6)
        bb.addStretch(1)
        b = QPushButton(tr('ref.button'))
        b.clicked.connect(lambda _c=False: app.open_reference())
        bb.addWidget(b)
        form.addLayout(bb, 5, 0, 1, 2)
        self.body.addLayout(form)
        st.listeners.append(self.refresh)
        self.refresh()

    # ---- страницы банка: один ряд цветных кнопок 1…16 и сетка 2x6 --------------------------------
    def _build_pages(self):
        top = QVBoxLayout()
        top.setContentsMargins(8, 8, 8, 0)
        top.setSpacing(2)
        self.page_lbl = QLabel('')                        # описание страницы и пояснение — над кнопками выбора страницы
        self.page_lbl.setFont(qfont(CFG['heading_size'], True))
        top.addWidget(self.page_lbl)
        hint = QLabel(tr('pre.page_hint'))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: %s' % core.HINT_COLOR)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        top.addWidget(hint)
        top.addSpacing(4)
        sq = fs(60)
        big = qfont(max(12, int(CFG['heading_size'] or 11) + 5), True)
        row = QHBoxLayout()
        row.setSpacing(2)
        row.setContentsMargins(0, 0, 0, 0)
        self.pframes, self.pbtns = [], []
        for n in range(self.st.n_pages):
            cell = QFrame()
            cell.setObjectName('pcell')
            cell.setFrameShape(QFrame.Shape.NoFrame)
            cell.setMinimumWidth(fs(14))
            cell.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)     # высота рамки = высота кнопки + бортик
            cl = QVBoxLayout(cell)
            cl.setContentsMargins(3, 3, 3, 3)
            b = QPushButton(str(n + 1))
            b.setFont(big)
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _pt, n=n: self.edit_page(n))
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda _c=False, n=n: self.set_page(n))
            cl.addWidget(b)
            row.addWidget(cell, 1)
            self.pframes.append(cell)
            self.pbtns.append(b)
        top.addLayout(row)
        self.body.addLayout(top)
        gl = QGridLayout()
        gl.setContentsMargins(8, 4, 8, 2)
        gl.setSpacing(6)
        self.cells, self.cell_ids = [], [None] * self.st.cap
        for i in range(self.st.cap):
            b = WrapButton(2, 10)
            b.clicked.connect(lambda _c=False, i=i: self.cell_pick(i))
            b.customContextMenuRequested.connect(lambda pt, i=i, b=b: self.cell_menu(i, b.mapToGlobal(pt)))
            gl.addWidget(b, i // self.st.pcols, i % self.st.pcols)
            self.cells.append(b)
        for c in range(self.st.pcols):
            gl.setColumnStretch(c, 1)
        self.body.addLayout(gl)
        self.set_page(self.page, remember=False)

    def set_page(self, n, remember=True):
        self.page = n
        if remember:
            self.app.bank_pages['tpl' if self.st.tpl else 'chain'] = n
        st = self.st
        for i, b in enumerate(self.pbtns):
            col, on = st.page_color(i), i == n
            b.setToolTip('%d. %s\n%s' % (i + 1, st.page_name(i), tr('pre.page_edit_hint')))
            b.setStyleSheet(button_css(col, core.text_on(col), sunken=on, radius=2, padding='0px 1px'))
            pal = QApplication.instance().palette()
            self.pframes[i].setStyleSheet('QFrame#pcell { border: 3px solid %s; border-radius: 0px; }' % (
                core.text_on(pal.color(QPalette.ColorRole.Window).name()) if on else pal.color(QPalette.ColorRole.Mid).name()))
        self.page_lbl.setText(tr('pre.page_title') % (n + 1, st.page_name(n)))
        self.refresh_page()

    def edit_page(self, n):
        d = PageDialog(self.app, n, self)
        ok = d.exec() and d.result is not None
        if ok:
            self.st.set_page_look(n, *d.result)         # окно обновится через слушателя store
        self.app._refocus(self)

    def refresh_page(self):
        st = self.st
        col = st.page_color(self.page)
        base = self.palette().button().color().name()
        ids = st.page_ids(self.page)[:st.cap]
        self.cell_ids = ids + [None] * (st.cap - len(ids))
        for i, b in enumerate(self.cells):
            pid = self.cell_ids[i]
            if pid:
                p = st.items[pid]
                b.set_look(p['alias'], core.lighten(col, 0.55), '#111111')
                b.setToolTip(p['alias'] + ('\n' + core.loc(p['desc']) if p['desc'] else '') + '\n' + tr('pre.fav_hint'))
            else:
                b.set_look(tr('pre.fav_empty'), base, core.HINT_COLOR)
                b.setToolTip(tr('pre.cell_tip_empty'))

    def _select(self, pid):
        it = self.by_pid.get(pid)
        if it is not None:
            self.tree.setCurrentItem(it)

    def cell_pick(self, i):
        pid = self.cell_ids[i]
        if pid is None:
            self.app.status.setText(tr('pre.cell_empty') % (self.page + 1))
            return
        self._select(pid)
        self.app.load_preset(pid)

    def cell_menu(self, i, pos):
        pid = self.cell_ids[i]
        if pid:
            self._select(pid)
            self.app.preset_menu(pid, pos)
        else:
            self.app.page_menu(self.page, pos)

    def closeEvent(self, e):
        self.alive = False
        try:
            self.st.listeners.remove(self.refresh)
        except ValueError:
            pass
        if self.app.pwin is self:
            self.app.pwin = None
        super().closeEvent(e)

    def cur(self):
        it = self.tree.selectedItems()
        pid = it[0].data(0, Qt.ItemDataRole.UserRole) if it else None
        return pid if pid in self.st.items else None

    def refresh(self):
        st = self.st
        keep = self.cur()
        q = self.q.text().strip().lower()
        self.tree.blockSignals(True)
        self.tree.clear()
        self.by_pid = {}
        for pid in st.ids():
            p = st.items[pid]
            pl = core.place_name(p['kind'], p['slot'])
            if q and q not in (p['alias'] + ' ' + core.loc(p['desc']) + ' ' + pl).lower():
                continue
            it = QTreeWidgetItem([str(pid), p['alias'], pl, core.loc(p['desc']).replace('\n', ' ')])
            it.setData(0, Qt.ItemDataRole.UserRole, pid)
            it.setTextAlignment(0, Qt.AlignmentFlag.AlignCenter)
            self.tree.addTopLevelItem(it)
            self.by_pid[pid] = it
        self.tree.blockSignals(False)
        self.count.setText(tr('pre.count') % len(st.items))
        self.set_page(self.page, remember=False)
        if keep in self.by_pid:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(self.by_pid[keep])
            self.tree.blockSignals(False)
        self.on_select()

    def on_select(self):
        pid = self.cur()
        self.msg.setText('')
        p = self.st.items.get(pid)
        self.alias.setText(p['alias'] if p else '')
        self.desc.setPlainText(core.loc(p['desc']) if p else '')
        self.chain.setPlainText(core.preset_text(p) if p else '')
        if p:
            self.place.setCurrentText(core.place_name(p['kind'], p['slot']))
        else:
            self.place.setCurrentIndex(-1)

    def on_right(self, pt):
        it = self.tree.itemAt(pt)
        if it is not None:
            self.tree.setCurrentItem(it)
            self.app.preset_menu(it.data(0, Qt.ItemDataRole.UserRole), self.tree.viewport().mapToGlobal(pt))

    def apply(self):
        pid = self.cur()
        if pid:
            self.app.load_preset(pid)

    def save_text(self):
        pid = self.cur()
        if not pid:
            return
        if not self.alias.text().strip():
            self.msg.setText(tr('pre.dlg_need_alias'))
            return
        self.st.edit(pid, self.alias.text(), self.desc.toPlainText())

    def assign(self):
        pid = self.cur()
        i = self.place.currentIndex()
        if pid and 0 <= i < len(self.places):
            kind, slot = self.places[i]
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


# ============================================================================
#  Настройки, руководство и справка по пресетам
# ============================================================================
CHOICES = {'theme': ('set.th.', ('system', 'light', 'dark')), 'button_style': ('set.bs.', ('flat', '3d', 'ridge'))}


class SettingsDialog(QDialog):
    """Окно настроек: шрифты, цвета, толщина линий. «Применить» — записывает файл настроек и перезапускает программу."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.alive = True
        self.edits, self.swatches = {}, {}
        self.setWindowTitle(tr('settings.title'))
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(min(fs(560), scr.width() - 40), min(fs(620), scr.height() - 80))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        tabs = QTabWidget()
        lay.addWidget(tabs, 1)
        try:
            families = sorted(set(QFontDatabase.families()))
        except Exception:       # noqa: BLE001
            families = []
        zw = QFontMetrics(self.font()).horizontalAdvance('0')
        for gkey, fields in core.SETTINGS_FIELDS:
            if gkey == 'settings.g.ui':
                fields = [('theme', 'choice'), ('window_color', 'color'), ('base_color', 'color'), ('button_color', 'color'),
                          ('button_style', 'choice'), ('button_radius', 'num'), ('button_rim', 'num')] + list(fields)
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            page = QWidget()
            sc.setWidget(page)
            g = QGridLayout(page)
            g.setContentsMargins(8, 4, 8, 4)
            g.setColumnStretch(0, 1)
            g.setAlignment(Qt.AlignmentFlag.AlignTop)
            for r, (key, kind) in enumerate(fields):
                g.addWidget(QLabel(tr('set.' + key)), r, 0)
                val = str(CFG.get(key, core.DEFAULT_SETTINGS[key]))
                if kind == 'choice':
                    w = QComboBox()
                    pre, codes = CHOICES[key]
                    for code in codes:
                        w.addItem(tr(pre + code), code)
                    w.setCurrentIndex(max(0, w.findData(val)))
                    get, setv = w.currentData, (lambda v, w=w: w.setCurrentIndex(max(0, w.findData(v))))
                    chg = w.currentIndexChanged
                elif kind == 'font':
                    w = QComboBox()
                    w.setEditable(True)
                    w.addItems([''] + families)
                    w.setCurrentText(val)
                    w.setMinimumContentsLength(22)
                    get, setv = w.currentText, w.setCurrentText
                    chg = w.currentTextChanged
                else:
                    w = QLineEdit(val)
                    w.setFixedWidth(zw * (13 if kind == 'color' else 12))
                    get, setv, chg = w.text, w.setText, w.textChanged
                g.addWidget(w, r, 1, Qt.AlignmentFlag.AlignRight)
                self.edits[key] = (get, setv)
                if kind == 'color':
                    sw = QLabel()
                    sw.setFixedSize(zw * 3, QFontMetrics(self.font()).height())
                    g.addWidget(sw, r, 2)
                    self.swatches[key] = sw
                    chg.connect(lambda _t=None, k=key: self._paint(k))
                    self._paint(key)
                    b = QPushButton(tr('settings.pick_short'))
                    b.clicked.connect(lambda _c=False, k=key: self._pick(k))
                    g.addWidget(b, r, 3)
            tabs.addTab(sc, tr(gkey))
        hint = QLabel(tr('settings.hint'))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: %s' % core.HINT_COLOR)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(hint)
        self.msg = QLabel('')
        self.msg.setStyleSheet('color: %s' % core.ERROR_COLOR)
        lay.addWidget(self.msg)
        bar = QHBoxLayout()
        b = QPushButton(tr('settings.apply'))
        b.clicked.connect(self.apply)
        bar.addWidget(b)
        bar.addSpacing(8)
        b = QPushButton(tr('settings.reset'))
        b.clicked.connect(self.reset)
        bar.addWidget(b)
        bar.addStretch(1)
        b = QPushButton(tr('settings.cancel'))
        b.clicked.connect(self.close)
        bar.addWidget(b)
        lay.addLayout(bar)
        QShortcut(QKeySequence('Esc'), self, activated=self.close)

    def _paint(self, key):
        v = self.edits[key][0]().strip()
        c = QColor(v) if v else QColor()
        if not c.isValid():
            P = QPalette.ColorRole
            c = QColor({'graph_background': core.VS_BG, 'graph_grid_color': core.VS_GRID, 'graph_axis_color': core.VS_AXIS,
                        'graph_text_color': core.VS_TEXT,
                        'base_color': self.palette().color(P.Base).name(),
                        'button_color': self.palette().color(P.Button).name()}.get(key) or self.palette().window().color().name())
        self.swatches[key].setStyleSheet('background: %s; border: 1px solid #555555;' % c.name())

    def _pick(self, key):
        cur = QColor(self.edits[key][0]().strip())
        c = QColorDialog.getColor(cur if cur.isValid() else QColor('#ffffff'), self, tr('set.' + key))
        if c.isValid():
            self.edits[key][1](c.name())

    def reset(self):
        for k, (_get, setv) in self.edits.items():
            setv(str(core.DEFAULT_SETTINGS[k]))

    def apply(self):
        cfg = dict(CFG)
        for k, (get, _setv) in self.edits.items():
            try:
                cfg[k] = core.coerce_setting(k, get())
            except (TypeError, ValueError):
                self.msg.setText(tr('settings.bad') % ('%s = %s' % (tr('set.' + k), get())))
                return
        if float(cfg['scale']) < 0.5:
            self.msg.setText(tr('settings.bad') % ('%s = %s' % (tr('set.scale'), cfg['scale'])))
            return
        self.app.save_and_restart(cfg)

    def closeEvent(self, e):
        self.alive = False
        super().closeEvent(e)


class ManualWindow(QWidget):
    """Руководство (prefix='manual') или справка по пресетам банка (prefix='ref'): оглавление слева, текст справа, поиск."""

    def __init__(self, app, prefix='manual'):
        super().__init__(app, Qt.WindowType.Window)
        self.app = app
        self.alive = True
        self.pre = prefix
        self.setWindowTitle(tr('ref.title' if prefix == 'ref' else 'manual.title'))
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(min(fs(980), scr.width() - 40), min(fs(680), scr.height() - 80))
        self.setMinimumSize(fs(420), fs(260))
        QShortcut(QKeySequence('Esc'), self, activated=self.close)
        self.secs = []                      # номера разделов, найденные в файле переводов (manual.01.h, manual.02.h …)
        while '%s.%02d.h' % (self.pre, len(self.secs) + 1) in core._TR:
            self.secs.append(len(self.secs) + 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        bar.addWidget(QLabel(tr('manual.find')))
        self.q = QLineEdit()
        self.q.setFixedWidth(QFontMetrics(self.q.font()).horizontalAdvance('0') * 30)
        bar.addWidget(self.q)
        self.msg = QLabel('')
        self.msg.setStyleSheet('color: %s' % core.ERROR_COLOR)
        bar.addWidget(self.msg)
        bar.addStretch(1)
        b = QPushButton(tr('manual.close'))
        b.clicked.connect(self.close)
        bar.addWidget(b)
        lay.addLayout(bar)
        if prefix == 'ref':
            note = QLabel(tr('ref.note'))
            note.setWordWrap(True)
            note.setStyleSheet('color: %s' % core.HINT_COLOR)
            note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
            lay.addWidget(note)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(2)
        lbl = QLabel(tr('manual.toc'))
        lbl.setFont(qfont(CFG['heading_size'], True))
        ll.addWidget(lbl)
        self.toc = QListWidget()
        self.toc.setMinimumWidth(QFontMetrics(self.toc.font()).horizontalAdvance('0') * 24)
        ll.addWidget(self.toc, 1)
        split.addWidget(left)
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.document().setDocumentMargin(fs(10))
        split.addWidget(self.text)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 4)
        lay.addWidget(split, 1)
        self.sec_pos = []
        self._fill()
        for n, i in enumerate(self.secs):
            self.toc.addItem('%d. %s' % (n + 1, tr('%s.%02d.h' % (self.pre, i))))
        self.toc.currentRowChanged.connect(self._pick)
        self.q.textChanged.connect(lambda _t: self.find(True, restart=True))
        self.q.returnPressed.connect(lambda: self.find(True))
        QShortcut(QKeySequence('Shift+Return'), self.q, activated=lambda: self.find(False))
        self.q.setFocus()
        ww = min(fs(980), scr.width() - 40)
        split.setSizes([ww // 5, ww * 4 // 5])

    def _fill(self):
        pt = max(6.0, fs(CFG['font_size'] or 10) * LABEL_FONT_K)

        def fmt(size=None, bold=False, color=None, family=None, bg=None):
            f = QTextCharFormat()
            f.setFontFamilies([family or core.UI_FAMILY])
            f.setFontPointSize(size or pt)
            f.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
            if color:
                f.setForeground(QColor(color))
            elif core.TEXT_COLOR:
                f.setForeground(QColor(core.TEXT_COLOR))
            if bg:
                f.setBackground(QColor(bg))
            return f

        def block(left=0, top=0, bottom=0):
            b = QTextBlockFormat()
            b.setLeftMargin(left)
            b.setTopMargin(top)
            b.setBottomMargin(bottom)
            return b
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
        self.formats = {
            'h': (block(0, fs(14), fs(4)), fmt(max(6.0, fs((CFG['title_size'] or 13) - 1) * LABEL_FONT_K), True, core.SELECTED_COLOR)),
            'p': (block(0, 0, fs(2)), fmt()),
            'sh': (block(0, fs(4), 0), fmt(bold=True)),
            'b': (block(fs(14), 0, fs(2)), fmt()),
            'gap': (block(), fmt(4.0)),
            'code': (block(fs(24)), fmt(family=mono, bg=CFG.get('tooltip_background') or '#f3f3c9',
                                        color=CFG.get('tooltip_color') or '#000000')),
        }
        cur = QTextCursor(self.text.document())
        self._first = True
        for n, i in enumerate(self.secs):
            head = tr('%s.%02d.h' % (self.pre, i))
            self.sec_pos.append(cur.position() if self._first else cur.position() + 1)
            self._add(cur, '%d. %s' % (n + 1, head), 'h')
            for para in tr('%s.%02d.t' % (self.pre, i)).split('\n\n'):
                for ln in para.split('\n'):
                    if ln.startswith('    '):
                        self._add(cur, ln[4:], 'code')
                    elif ln.startswith('## '):
                        self._add(cur, ln[3:], 'sh')
                    elif ln.startswith('• ') or re.match(r'\d+\. ', ln):
                        self._add(cur, ln, 'b')
                    else:
                        self._add(cur, ln, 'p')
                self._add(cur, ' ', 'gap')

    def _add(self, cur, text, kind):
        bf, cf = self.formats[kind]
        if self._first:
            cur.setBlockFormat(bf)
            self._first = False
        else:
            cur.insertBlock(bf)
        cur.insertText(text, cf)

    def _pick(self, row):
        if 0 <= row < len(self.sec_pos):
            c = QTextCursor(self.text.document())
            c.setPosition(self.sec_pos[row])
            self.text.setTextCursor(c)
            vsb = self.text.verticalScrollBar()
            vsb.setValue(vsb.value() + self.text.cursorRect(c).top())

    def find(self, forward=True, restart=False):
        s = self.q.text().strip()
        self.msg.setText('')
        self.text.setExtraSelections([])
        if not s:
            return
        c = QTextCursor(self.text.document())
        if restart:
            self.text.moveCursor(QTextCursor.MoveOperation.Start)
        doc = self.text.document()
        flags = QTextDocument.FindFlag(0) if forward else QTextDocument.FindFlag.FindBackward
        res = doc.find(s, self.text.textCursor(), flags)
        if res.isNull():                  # дошли до края — продолжаем с другого конца
            c.movePosition(QTextCursor.MoveOperation.Start if forward else QTextCursor.MoveOperation.End)
            res = doc.find(s, c, flags)
        if res.isNull():
            self.msg.setText(tr('manual.find_none'))
            return
        sel = QTextEdit.ExtraSelection()
        sel.cursor = res
        sel.format.setBackground(QColor('#ffd54f'))
        sel.format.setForeground(QColor('#000000'))
        self.text.setExtraSelections([sel])
        self.text.setTextCursor(res)
        self.text.ensureCursorVisible()

    def closeEvent(self, e):
        self.alive = False
        super().closeEvent(e)


class AbxWindow(QWidget):
    """ABX-тест: A — оригинал, B — обработанное, X — одно из них (случайно). Громкость вариантов выровнена. Ответ — «X = A» или «X = B»."""

    def __init__(self, app):
        super().__init__(app, Qt.WindowType.Window)
        self.app = app
        self.alive = True
        self.sess = None                 # текущая серия (core.AbxSession) или None
        self.snap = None                 # (источник, цепочка) на момент начала серии
        self.gains = (0.0, 0.0)
        self.heard_x = False
        self.pressed = set()             # что уже нажато на текущей пробе (для подсветки следующей кнопки)
        self.warn = ''
        self.edges = {}
        self._token = 0
        self.player = core.Player(app.q)
        self.setWindowTitle(tr('abx.title'))
        self.resize(fs(520), fs(420))
        self.setMinimumSize(fs(400), fs(300))
        QShortcut(QKeySequence('Esc'), self, activated=self.close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        hint = QLabel(tr('abx.hint'))
        hint.setWordWrap(True)                  # цвет — обычный цвет текста темы (в тёмной теме белый)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(hint)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr('abx.trials')))
        self.n_cmb = QComboBox()
        for n in core.ABX_TRIALS:
            self.n_cmb.addItem(str(n), n)
        self.n_cmb.setCurrentIndex(max(0, self.n_cmb.findData(core.ABX_DEFAULT)))
        top.addWidget(self.n_cmb)
        top.addSpacing(8)
        self.start_btn = QPushButton(tr('abx.start'))
        self.start_btn.clicked.connect(lambda _c=False: self.start())
        top.addWidget(self.start_btn)
        top.addStretch(1)
        lay.addLayout(top)
        self.prog = QLabel('')
        self.prog.setFont(qfont(CFG['heading_size'], True))
        lay.addWidget(self.prog)
        row = QHBoxLayout()
        self.btn = {}
        for k, key in (('A', 'abx.a'), ('B', 'abx.b'), ('X', 'abx.x')):
            b = QPushButton(tr(key))
            b.clicked.connect(lambda _c=False, k=k: self.play_variant(k))
            row.addWidget(self._edged(b, k))
            self.btn[k] = b
        stop = QPushButton(tr('abx.stop'))
        stop.clicked.connect(lambda _c=False: self.player.stop())
        row.addWidget(stop)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        self.ans = {}
        for k, key in (('A', 'abx.is_a'), ('B', 'abx.is_b')):
            b = QPushButton(tr(key))
            b.clicked.connect(lambda _c=False, k=k: self.answer(k))
            row2.addWidget(self._edged(b, 'ans_' + k))
            self.ans[k] = b
        lay.addLayout(row2)
        self.note = QLabel('')
        self.note.setWordWrap(True)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(self.note)
        self.result = QTextEdit()
        self.result.setReadOnly(True)
        self.result.setMinimumHeight(fs(140))
        lay.addWidget(self.result, 1)
        self._sync()

    def _edged(self, btn, key):
        """Кнопка в рамке-подсветке (как у кнопки «Играть»): ободок загорается у кнопки, нажатия которой ждёт тест."""
        fr = QFrame()
        fr.setObjectName('abxedge')
        l = QHBoxLayout(fr)
        l.setContentsMargins(2, 2, 2, 2)
        l.addWidget(btn)
        self.edges[key] = fr
        return fr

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
            fr.setStyleSheet('QFrame#abxedge { background: %s; border-radius: 4px; }' % (core.PLAY_EDGE if k in want else 'transparent'))

    # -- состояние кнопок
    def _sync(self):
        s = self.sess
        active = s is not None and not s.done
        self._glow(active)
        for b in self.btn.values():
            b.setEnabled(active)
        for b in self.ans.values():
            b.setEnabled(active and self.heard_x)
        self.n_cmb.setEnabled(s is None or s.done)
        if active:
            self.prog.setText(tr('abx.progress') % (s.index + 1, s.n))
        elif s is None:
            self.prog.setText('')

    def start(self):
        app = self.app
        self.player.stop()
        self.sess = None
        self.result.clear()
        self.note.setText('')
        if not app.input:
            self.note.setText(tr('play.1'))
            return
        if not app.fp:
            self.note.setText(tr('play.2'))
            return
        if app.gpanel and not app.gpanel.allow_run():
            return
        src = app.prepare_source()
        full = app.chain_string()
        if not src:
            return
        if not full:
            self.note.setText(tr('abx.nochain'))
            return
        app.player.stop()
        self.snap = (src, full)
        self._token += 1
        self.prog.setText(tr('lvl.measuring'))
        self.start_btn.setEnabled(False)
        for b in list(self.btn.values()) + list(self.ans.values()):
            b.setEnabled(False)
        self._wait(self._token)

    def _wait(self, token):
        """Ждём измерения громкости (оно идёт в фоне), затем серия начинается."""
        if not self.alive or token != self._token:
            return
        src, full = self.snap
        g = self.app.level_gains(src, full)
        if g is None:
            QTimer.singleShot(250, lambda: self._wait(token))
            return
        ko, kp = self.app._lvl_keys(src, full)
        self.gains = g
        self.start_btn.setEnabled(True)
        self.sess = core.AbxSession(int(self.n_cmb.currentData() or core.ABX_DEFAULT))
        self.heard_x = False
        self.pressed = set()
        ok = self.app._lvl.get(ko) is not None and self.app._lvl.get(kp) is not None
        self.warn = '' if ok else tr('abx.nolvl')
        self.note.setText(tr('abx.ready') + ('\n' + self.warn if self.warn else ''))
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
            self.note.setText(tr('abx.changed'))
            self.prog.setText('')
            self._sync()
            return
        self.app.player.stop()
        self.note.setText(self.warn)                         # подсказка «серия готова» после первого нажатия не нужна
        self.pressed.add(which)
        if which == 'X':
            self.heard_x = True
            which = s.x()
        self.player.start(core.abx_play_args(self.app.fp, src, full, which, self.gains))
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
        lines = [html.escape(tr('abx.result') % (s.correct(), s.n, ('%.1f' % (p * 100) if p >= 0.1 else '%.2f' % (p * 100)))),
                 html.escape(tr(core.abx_verdict_key(p))), '']
        for i, (x, a) in enumerate(zip(s.xs, s.answers)):
            mark = '<span style="color:%s">✓</span>' % core.INFO_COLOR if x == a else '<span style="color:%s">✗</span>' % core.ERROR_COLOR
            lines.append(html.escape(tr('abx.reveal') % (i + 1, name[x], name[a], '@@')).replace('@@', mark))
        self.result.setHtml('<br>'.join(lines))
        self.prog.setText(tr('abx.finished'))

    def closeEvent(self, e):
        self.alive = False
        self._token += 1
        self.player.stop()
        if self.app.abx is self:
            self.app.abx = None
            self.app.abx_refresh()
        super().closeEvent(e)


# ============================================================================
#  Главное окно
# ============================================================================
class MainWindow(QMainWindow):
    def __init__(self, input_file=None, reuse=None):
        super().__init__()
        t = core.TOOLS or core.resolve_tools()
        self.ff, self.fp, self.probe, self.tool_errors = t.ff, t.fp, t.probe, t.errors
        self.ver_text, self.ff_ver = '', None
        self.specs, self.names, self._chain = {}, [], []
        self.logbook = core.LogBook()      # журнал сообщений (окно журнала открывается кнопкой справа от кнопок цепочки)
        self.logwin = None
        # Два рабочих состояния: «Цепочка» (обычная линейная) и «Шаблон» (Mid/Side, L/R, …); кнопки режима переключают, ничего не стирая.
        self.G, self.gpanel, self.models, self.mode = None, None, {}, 'chain'
        self.lane_sel = {'chain': 'main', 'tpl': 'pre'}
        self.tcell_on = None         # ячейка патронташа «Шаблон», с которой загружен/в которую записан текущий шаблон
        self._tsig = None            # подпись шаблона в тот момент (изменился — подсветка гаснет)
        self.graph_btns = []
        self.mode_btns = {}
        try:
            import ffmpeg_filter_lab_graph as _g
            self.G = _g
            self.models = {'chain': _g.GraphModel('stereo'), 'tpl': _g.GraphModel('ms')}
        except ImportError:                  # модуля нет рядом — работает обычная линейная цепочка
            pass
        self.input = None
        self.bridge = Bridge(self.on_message, self)
        self.q = self.bridge.q
        self.player = core.Player(self.q)
        self.mic = core.MicRecorder(self.ff, self.q)
        self.tmpdir = tempfile.mkdtemp(prefix='ffmpeg_lab_')
        atexit.register(shutil.rmtree, self.tmpdir, True)
        self._clip_key = self._clip_path = None
        self._t0 = None          # «момент начала цикла» — для продолжения с того же места
        self._sig = None         # что сейчас играет: (цепочка, источник)
        self._lvl_sig = None     # для какой цепочки выровнена громкость сейчас играющего звука (None — не выравнивалась)
        self._lvl = {}           # измеренная громкость (LUFS) оригинала и обработанного звука: ключ -> число или None
        self._lvl_busy = set()   # измерения, которые идут в фоне: (источник, цепочка)
        self._lvl_want = None    # (источник, цепочка), по готовности измерения которых нужно (пере)запустить звук
        self._lvl_resume = False
        self._lvl_warned = set()
        self._durs = {}
        self.vsig = None         # окно «виртуальный сигнал»
        self.abx = None          # окно ABX-теста
        # два хранилища пресетов: цепочки (режим «Цепочка») и шаблоны (режим «Шаблон»); активное выбирает кнопка режима
        self.stores = {'chain': core.PresetStore(core.PRESETS_FILE), 'tpl': core.PresetStore(core.TPL_PRESETS_FILE, tpl=True)}
        self._migrate_tbelt()
        self.bank_pages = {'chain': 0, 'tpl': 0}                   # страница банка, показанная в окне пресетов (при запуске — первая)
        for st in self.stores.values():
            st.listeners.append(self.on_presets_changed)
        self.overlay = None          # (кнопка, [Inst]) — пресет патронташа, наложенный после рабочей цепочки
        self.belt_on = self.belt_mode = None      # включённая кнопка патронташа и режим ('load' / 'over')
        self.rec = False             # режим записи: следующий щелчок по A–D записывает рабочую цепочку
        self.wrap = {k: False for k in WRAP_KEYS}      # какие из трёх кнопок включены
        self.wrap_pre_variant = 0
        self._wrap_cache = {}
        self.fav = self.pwin = None
        self._settings = self._manual = self._ref = None
        self._rows = []          # строки панели параметров: (рамка, подпись, заголовок, виджеты с фокусом)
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
        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.timeout.connect(lambda: self.play(resume=True))
        self._build_ui()
        QApplication.instance().focusChanged.connect(self._on_focus)
        for st in self.stores.values():
            if st.error:
                self.log(tr('pre.file_error') % st.error)
        self.belt_update()
        self.wrap_refresh()
        for n in getattr(self, '_init_log', []):
            self.log(n)
        for n in core.SETTINGS_NOTES:
            self.log(tr('settings.note') % n)
        if core.LANG_ERROR:
            self.log(core.LANG_ERROR)
        for e in self.tool_errors:
            self.log(e)
        if self.tool_errors:
            self.log(tr('init__.9'))
        if reuse is not None:            # перезагрузка интерфейса «на месте»: список фильтров берём у старого окна, ничего не сканируем
            old, state = reuse
            self.ver_text, self.ff_ver, self.specs = old.ver_text, old.ff_ver, old.specs
            self.bank_pages = dict(old.bank_pages)
            self.logbook.items = list(old.logbook.items)
            self.log_update()
            self._restore = state
            if input_file:
                self.set_input(input_file)
            self.refilter()
            self._counts_status()
            self.q.put(('restore', None))
            return
        if self.ff:
            threading.Thread(target=self._load_specs_thread, daemon=True).start()
        if input_file:
            self.set_input(input_file)
        if not self.ff:
            self.q.put(('restore', None))

    # ---- режимы «Цепочка» / «Шаблон», хранилища, рабочая цепочка ----------------------------------------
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
        pw = self.pwin
        if pw is not None and pw.alive:
            try:
                geo = pw.geometry()
                pw.close()
                self.open_presets()
                if self.pwin is not None:
                    self.pwin.setGeometry(geo)
            except Exception:       # noqa: BLE001
                pass
        fv = self.fav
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
            self._sync_mode_btns()
            return
        self.mode = mode
        self._sync_mode_btns()
        self.gpanel.on_mode()
        self.refresh_chain()
        self.belt_update()
        self._reopen_presets()
        self.on_changed()

    def _sync_mode_btns(self):
        for k, b in self.mode_btns.items():
            b.setChecked(k == self.mode)
        self._sync_imp_label()

    def _sync_imp_label(self):
        """Подпись над полем вставки: «Вставить строку -af:  |  Шаблон:»; часть «Шаблон» приглушена, пока режим «Цепочка» или шаблонов нет."""
        lbl = getattr(self, 'imp_lbl', None)
        if lbl is None:
            return
        tpl_on = True and self.mode == 'tpl'
        dim = '' if tpl_on else ' style="color: %s; font-weight: normal;"' % core.HINT_COLOR
        lbl.setText('%s<span%s>%s</span>' % (html.escape(tr('build_ui.35')), dim, html.escape(tr('build_ui.35t')).replace(' ', '&nbsp;')))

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
        self.setWindowTitle('ffmpeg Filter Lab')
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(min(fs(1320), scr.width() - 60), min(fs(800), scr.height() - 90))
        self.setMinimumSize(fs(500), fs(260))
        bold = qfont(CFG['heading_size'], True)             # заголовки колонок
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- первая строка: файл, отрезок, воспроизведение
        top = QHBoxLayout()
        top.setContentsMargins(6, 6, 6, 0)
        top.addWidget(icon_button('open', tr('build_ui.1'), self.open_file, tr('build_ui.2')))
        # запись с микрофона: кнопка и выбор источника — в одной строке с выбором файла
        self.mic_btn = icon_button('mic', tr('mic.tip'), self.toggle_mic, tr('mic.btn'))
        top.addSpacing(6)
        top.addWidget(self.mic_btn)
        self.mic_cmb = PopupCombo(self._mic_refresh)
        self.mic_cmb.setMinimumContentsLength(16)
        self.mic_cmb.setToolTip(tr('mic.src_tip'))
        self.mic_cmb.activated.connect(lambda _i: self._mic_pick())
        top.addSpacing(4)
        top.addWidget(self.mic_cmb)
        self._mic_refresh()
        self.file_lbl = QLabel(tr('build_ui.3'))
        self.file_lbl.setFixedWidth(QFontMetrics(self.font()).horizontalAdvance('0') * 24)
        top.addSpacing(6)
        top.addWidget(self.file_lbl)
        top.addSpacing(6)
        top.addWidget(QLabel(tr('build_ui.4')))
        self.start_edit = self._small_edit(6)
        top.addWidget(self.start_edit)
        top.addSpacing(8)
        top.addWidget(QLabel(tr('build_ui.5')))
        self.dur_edit = self._small_edit(6)
        top.addWidget(self.dur_edit)
        hint = QLabel(tr('build_ui.6'))
        hint.setStyleSheet('color: %s' % core.HINT_COLOR)
        top.addWidget(hint)
        top.addSpacing(10)
        self.play_edge = QFrame()                  # зелёный ободок — идёт воспроизведение
        self.play_edge.setObjectName('playedge')
        pe = QHBoxLayout(self.play_edge)
        pe.setContentsMargins(2, 2, 2, 2)
        pe.addWidget(icon_button('play', tr('build_ui.7'), self.play, tr('build_ui.8')))
        top.addWidget(self.play_edge)
        self._play_glow_on = None
        self._glow_timer = QTimer(self)
        self._glow_timer.timeout.connect(self._play_glow)
        self._glow_timer.start(200)
        self._play_glow()
        top.addWidget(icon_button('stop', tr('build_ui.9'), self.stop, tr('build_ui.10')))
        top.addStretch(1)
        root.addLayout(top)

        # --- вторая строка: режимы и окна
        top2 = QHBoxLayout()
        top2.setContentsMargins(6, 4, 6, 6)
        self.bypass = QCheckBox(tr('build_ui.11'))
        self.bypass.toggled.connect(lambda _c: self.on_changed())
        top2.addWidget(self.bypass)
        top2.addSpacing(8)
        self.lvl = QCheckBox(tr('lvl.match'))          # честное сравнение «было / стало»: громкость обоих вариантов выравнивается
        self.lvl.setChecked(True)
        self.lvl.setToolTip(tr('lvl.tip'))
        self.lvl.toggled.connect(lambda _c: self.on_changed())
        top2.addWidget(self.lvl)
        top2.addSpacing(8)
        self.auto = QCheckBox(tr('build_ui.12'))
        self.auto.setChecked(True)
        top2.addWidget(self.auto)
        for w, key in ((self.bypass, 'build_ui.11'), (self.lvl, 'lvl.match'), (self.auto, 'build_ui.12')):
            self._fix_width(w, key)          # ширина по самому длинному переводу: при смене языка соседние элементы не сдвигаются
        top2.addSpacing(16)
        top2.addWidget(icon_button('wave', tr('build_ui.13'), self.toggle_vsig, tr('build_ui.14')))
        top2.addSpacing(4)
        top2.addWidget(icon_button('save', tr('build_ui.15'), self.save_result, tr('build_ui.16')))
        top2.addSpacing(4)
        self.abx_btn = QPushButton(tr('abx.btn'))
        self.abx_btn.setToolTip(tr('abx.tip'))
        self.abx_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.abx_btn.clicked.connect(lambda _c=False: self.toggle_abx())
        top2.addWidget(self.abx_btn)
        top2.addSpacing(16)
        gs = icon_button('graph_save', tr('gt.save_tip'), lambda: self.gpanel and self.gpanel.save_json(), tr('gt.save'))
        gl = icon_button('graph_load', tr('gt.load_tip'), lambda: self.gpanel and self.gpanel.load_json_file(), tr('gt.load'))
        top2.addWidget(gs)
        top2.addSpacing(2)
        top2.addWidget(gl)
        top2.addSpacing(16)
        self.graph_btns = [gs, gl]
        for b in self.graph_btns:
            b.setEnabled(False)                     # доступны только в режиме «Шаблон»
        self.fav_btn = icon_button('star', tr('pre.fav_button_tip'), self.toggle_fav, tr('pre.fav_title'))
        top2.addWidget(self.fav_btn)
        top2.addSpacing(4)
        top2.addWidget(icon_button('presets', tr('pre.bank_button_tip'), self.open_presets, tr('pre.win_title')))
        top2.addStretch(1)
        self.lang_labels = {c: c.upper() for c in core.LANGUAGES}
        self.lang_cmb = QComboBox()
        self.lang_cmb.addItems(list(self.lang_labels.values()))
        for i, c in enumerate(self.lang_labels):
            self.lang_cmb.setItemData(i, core.LANGUAGES.get(c, c), Qt.ItemDataRole.ToolTipRole)      # в списке — код, название в подсказке
        self.lang_cmb.setCurrentText(self.lang_labels.get(core.LANG, core.LANG))
        self.lang_cmb.setToolTip(tr('lang.tip') % core.LANGUAGES.get(core.LANG, core.LANG))
        self.lang_cmb.activated.connect(self._on_lang)
        top2.addWidget(self.lang_cmb)
        top2.addSpacing(6)
        top2.addWidget(icon_button('help', tr('manual.button_tip'), self.open_manual, tr('manual.button')))
        top2.addSpacing(4)
        top2.addWidget(icon_button('settings', tr('settings.button_tip'), self.open_settings, tr('settings.button')))
        root.addLayout(top2)
        QShortcut(QKeySequence('F1'), self, activated=self.open_manual)
        QShortcut(QKeySequence('F2'), self, activated=self.open_settings)
        QShortcut(QKeySequence('F3'), self, activated=self.toggle_vsig)

        # --- три колонки (растягивается и сжимается только средняя часть окна)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        sp = QWidget()
        spl = QHBoxLayout(sp)
        spl.setContentsMargins(6, 0, 6, 0)
        spl.addWidget(self.split)
        root.addWidget(sp, 1)

        # левая колонка — все фильтры
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(2)
        self.count_lbl = QLabel(tr('build_ui.27'))
        self.count_lbl.setFont(bold)
        ll.addWidget(self.count_lbl)
        self.search = QLineEdit()
        self.search.textChanged.connect(lambda _t: self.refilter())
        ll.addWidget(self.search)
        self.only_cb = QCheckBox(tr('gt.only_ok'))           # режим «Шаблон»: показывать только фильтры, подходящие для блока
        self.only_cb.setToolTip(tr('gt.only_ok_tip'))
        self.only_cb.setChecked(True)
        self.only_cb.toggled.connect(lambda _c: self.refilter())
        self.only_cb.setEnabled(False)                        # полочка есть всегда (геометрия не меняется); активна, только когда есть запрещённые
        ll.addWidget(self.only_cb)
        self.lb_bad = {}
        self.lb = QListWidget()
        self.lb.setMinimumWidth(fs(40))
        self.lb.currentRowChanged.connect(lambda _r: self.on_lb_select())
        self.lb.itemDoubleClicked.connect(lambda _i: self.add_selected())
        sc = QShortcut(QKeySequence(Qt.Key.Key_Return), self.lb)             # Enter тоже добавляет фильтр
        sc.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc.activated.connect(self.add_selected)
        ll.addWidget(self.lb, 1)
        self.add_btn = icon_button('add', tr('build_ui.28'), self.add_selected, tr('build_ui.29'))
        ll.addWidget(self._wide(self.add_btn))
        self.split.addWidget(left)

        # средняя колонка — цепочка и импорт
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(2)
        hdr = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        for val, key in (('chain', 'gt.mode_chain'), ('tpl', 'gt.mode_tpl')):
            mb = QPushButton(tr(key))
            mb.setCheckable(True)
            mb.setFont(bold)
            mb.setChecked(val == 'chain')
            mb.setToolTip(tr(key + '_tip'))
            mb.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            mb.clicked.connect(lambda _c=False, v=val: self.set_mode(v))
            self.mode_group.addButton(mb)
            hdr.addWidget(mb)
            self.mode_btns[val] = mb
        if not self.models:                      # без графового модуля режимов нет: остаётся прежний заголовок
            for mb in self.mode_btns.values():
                mb.hide()
            lbl = QLabel(tr('build_ui.30'))
            lbl.setFont(bold)
            hdr.addWidget(lbl)
        hdr.addStretch(1)
        # патронташ: A B C D и кнопка записи; левый щелчок — включить, правый — назначить пресет
        self.belt_btns = []
        for i in range(core.BELT_SIZE):
            b = QPushButton(core.BELT_LETTERS[i])
            b.setFont(bold)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda _c=False, i=i: self.belt_press(i))
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pt, i=i, b=b: self.slot_menu('belt', i, b.mapToGlobal(pt)))
            hdr.addWidget(b)
            self.belt_btns.append(b)
        hdr.addSpacing(6)
        self.rec_btn = QPushButton('●')
        self.rec_btn.setToolTip(tr('pre.rec_tip'))
        self.rec_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.rec_btn.clicked.connect(lambda _c=False: self.toggle_rec())
        hdr.addWidget(self.rec_btn)
        zw2 = QFontMetrics(bold).horizontalAdvance('0')
        for b in self.belt_btns + [self.rec_btn]:
            b.setFixedWidth(zw2 * 2 + 18)
        ml.addLayout(hdr)
        self._ml = ml
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([tr('build_ui.41'), tr('build_ui.42')])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.header().setStretchLastSection(True)
        self.tree.setColumnWidth(0, 44)
        self.tree.setMinimumHeight(fs(40))
        self.tree.itemSelectionChanged.connect(self.on_tree_select)
        self.tree.itemPressed.connect(self.on_tree_press)
        ml.addWidget(self.tree, 1)
        cb = QHBoxLayout()
        cb.setSpacing(2)
        for icon, tip, cmd in (('up', tr('build_ui.36'), lambda: self.move(-1)),
                               ('down', tr('build_ui.37'), lambda: self.move(1)),
                               ('toggle', tr('build_ui.38'), self.toggle_sel),
                               ('delete', tr('build_ui.39'), self.delete_sel),
                               ('clear', tr('build_ui.40'), self.clear_chain)):
            cb.addWidget(icon_button(icon, tip, cmd))
        cb.addStretch(1)
        ml.addLayout(cb)
        ml.addSpacing(10)
        lbl2 = QLabel()
        lbl2.setTextFormat(Qt.TextFormat.RichText)
        lbl2.setFont(bold)
        self.imp_lbl = lbl2
        self._sync_imp_label()
        ml.addWidget(lbl2)
        self.imp = QPlainTextEdit()
        self.imp.setFixedHeight(lines_height(self.imp, 4))
        ml.addWidget(self.imp)
        ib = QHBoxLayout()
        ib.addWidget(icon_button('replace', tr('build_ui.31'), lambda: self.do_import(True), tr('build_ui.32')))
        ib.addSpacing(6)
        ib.addWidget(icon_button('append', tr('build_ui.33'), lambda: self.do_import(False), tr('build_ui.34')))
        ib.addSpacing(2 * (ib.itemAt(0).widget().sizeHint().width() + 6))        # пропуск шириной в две кнопки
        self.wrap_btns = {}
        for key in WRAP_KEYS:
            b = icon_button(WRAP_ICON[key], '', lambda k=key: self.wrap_toggle(k), tr(WRAP_NAME[key]))
            b.setCheckable(False)
            if key == 'pre':
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda pt: self.wrap_variant_menu())
            self.wrap_btns[key] = b
            ib.addWidget(b)
            ib.addSpacing(6)
        ib.addStretch(1)
        ml.addLayout(ib)
        self.mid = mid
        bw = zw2 * 2 + 18 + 2 * 2                # наименьшая ширина колонки — десять кнопок патронташа в ряд
        # Явный минимум заменяет подсказку самой раскладки, поэтому берём бо́льшее из двух: на системах с более крупным шрифтом
        # (Windows) верхний ряд «Цепочка / Шаблон / A–D / ●» иначе вылезал за колонку и налезал на соседнюю.
        mid.setMinimumWidth(max(10 * bw, 120, mid.minimumSizeHint().width()))
        self.split.addWidget(mid)

        # правая колонка — параметры выбранного фильтра
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(2)
        lbl3 = QLabel(tr('build_ui.43'))
        lbl3.setFont(bold)
        rl.addWidget(lbl3)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.StyledPanel)
        rl.addWidget(self.scroll, 1)
        right.setMinimumWidth(fs(160))
        self.split.addWidget(right)
        for i, w in enumerate((2, 2, 4)):
            self.split.setStretchFactor(i, w)
        QTimer.singleShot(0, self._set_sashes)
        self._clear_params()

        # --- нижняя часть: итоговая цепочка, кнопки, строка состояния, журнал
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(6, 6, 6, 6)
        bl.setSpacing(2)
        lbl4 = QLabel(tr('build_ui.17'))
        lbl4.setFont(bold)
        bl.addWidget(lbl4)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setFixedHeight(lines_height(self.out, 3))
        bl.addWidget(self.out)
        brow = QHBoxLayout()
        brow.addWidget(icon_button('copy', tr('build_ui.18'), lambda: self.copy(self.chain_string()), tr('build_ui.19')))
        brow.addSpacing(6)
        brow.addWidget(icon_button('terminal', tr('build_ui.20'), self.copy_cmd, tr('build_ui.21')))
        brow.addSpacing(6)
        brow.addWidget(icon_button('save_chain', tr('build_ui.22'), self.save_chain_file, tr('build_ui.23')))
        brow.addSpacing(6)
        brow.addWidget(icon_button('load_chain', tr('build_ui.24'), self.load_chain_file, tr('build_ui.25')))
        brow.addSpacing(12)
        self.status = QLabel(tr('build_ui.26'))
        self.status.setStyleSheet('color: %s' % core.STATUS_COLOR)
        brow.addWidget(self.status, 1)
        # кнопка журнала — крайняя справа; цвет = важность последнего сообщения
        # кнопка обычная, как остальные; цвет показывает только ободок (рамка-подсветка вокруг неё)
        self.log_edge = QFrame()
        self.log_edge.setObjectName('logedge')
        el = QHBoxLayout(self.log_edge)
        el.setContentsMargins(2, 2, 2, 2)
        self.log_btn = icon_button('log', '', self.toggle_log, tr('log.title'))
        el.addWidget(self.log_btn)
        brow.addWidget(self.log_edge)
        bl.addLayout(brow)
        self.log_update()
        root.addWidget(bottom)
        if self.gm is not None:
            try:
                import ffmpeg_filter_lab_graph_qt as _gq
                self.gpanel = _gq.GraphPanel(self, mid)
                self._ml.insertWidget(1, self.gpanel)          # между строкой патронташа и списком цепочки
                self.gpanel.rebuild()
            except Exception as e:      # noqa: BLE001 — панель необязательна: без неё остаётся обычная цепочка
                self.gpanel = None
                import traceback
                self._init_log = ['graph panel: %s' % e]
                if os.environ.get('FFMPEG_LAB_DEBUG'):
                    traceback.print_exc()
        self.update_output()

    @staticmethod
    def _fix_width(w, key):
        """Фиксирует ширину флажка/кнопки по самому длинному тексту среди всех языков (ключ key файла переводов)."""
        fm = w.fontMetrics()
        longest = max([fm.horizontalAdvance(v) for v in core._TR.get(key, {}).values() if v] + [fm.horizontalAdvance(w.text())])
        w.setFixedWidth(w.sizeHint().width() - fm.horizontalAdvance(w.text()) + longest + 4)

    @staticmethod
    def _wide(btn):
        btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return btn

    def _small_edit(self, chars):
        e = QLineEdit()
        e.setFixedWidth(QFontMetrics(e.font()).horizontalAdvance('0') * (chars + 2))
        return e

    def _set_sashes(self):
        """Начальные доли колонок как в версии на Tk: границы на 20 % и 45 % ширины."""
        w = self.split.width()
        if w > 200:
            a, b = int(w * 0.20), int(w * 0.45)
            self.split.setSizes([a, b - a, w - b])

    def todo(self, what):
        self.status.setText('%s — %s' % (what, 'в версии на PySide6 появится на следующем этапе'))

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
        self.log_edge.setStyleSheet('QFrame#logedge { background: %s; border-radius: 4px; }' % core.LOG_EDGE[self.logbook.last_level()])
        b.setToolTip(self.logbook.tip())

    def log_clear(self):
        self.logbook.clear()
        self.log_update()

    def toggle_log(self):
        if self.logwin is not None and self.logwin.alive:
            self.logwin.close()
            return
        self.logwin = LogWindow(self)
        self.logwin.show()

    def copy(self, text):
        QApplication.clipboard().setText(text)
        self.status.setText(tr('copy.1'))

    def copy_cmd(self):
        name = os.path.basename(self.input) if self.input else 'input.wav'
        chain = self.chain_string()
        af = ' -af ' + shlex.quote(chain) if chain else ''
        self.copy('ffmpeg -i %s%s output.wav' % (shlex.quote(name), af))

    def on_message(self, kind, payload):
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
                self.status.setText(payload)
            elif kind == 'mic':
                self._on_mic(payload)
            elif kind == 'lvl':
                self._on_lvl(payload)
        except Exception as e:      # noqa: BLE001 — ошибка одного обработчика не должна останавливать цикл
            import traceback
            self.log(tr('poll.1') % (kind, e, traceback.format_exc()))

    def _load_specs_thread(self):
        try:
            vf = core.tool_version(self.ff)
            vp = core.tool_version(self.fp) if self.fp else None
            self.ff_ver = vf
            self.ver_text = 'ffmpeg %s' % (vf or '?') + (' · ffplay %s' % vp if self.fp else tr('load_specs_thread.1'))
            if vf and vp and vf.split('.')[:2] != vp.split('.')[:2]:
                self.q.put(('log', tr('load_specs_thread.2') % (vf, vp)))
            specs = core.load_specs(self.ff)
            self.q.put(('specs', specs))
            if not specs:
                raw = '\n'.join(getattr(core.list_audio_filters, 'raw', '').splitlines()[:14])
                self.q.put(('log', tr('specs.empty') % (getattr(core.list_audio_filters, 'seen', 0), raw)))
            elif core.load_specs.failed:
                self.q.put(('log', tr('specs.failed') % (len(core.load_specs.failed), '; '.join(
                    '%s (%s)' % f for f in core.load_specs.failed[:3]))))
        except Exception as e:      # noqa: BLE001
            self.q.put(('log', tr('load_specs_thread.3') % e))
            return
        try:
            dirs, missing = core.ladspa_dirs(core.LADSPA_CLI)
            if missing:
                self.q.put(('log', tr('load_specs_thread.4') + ', '.join(missing)))
            if dirs:
                os.environ['LADSPA_PATH'] = ':'.join(dirs)      # чтобы ffmpeg/ffplay находили библиотеки и по имени
            lspecs, st = core.scan_ladspa(self.ff, dirs)
            self.q.put(('ladspa', (lspecs, st, dirs)))
        except Exception as e:      # noqa: BLE001
            self.q.put(('log', tr('load_specs_thread.5') % e))
        try:
            dirs, missing = core.lv2_dirs(core.LV2_CLI)
            if missing:
                self.q.put(('log', tr('load_specs_thread.6') + ', '.join(missing)))
            if dirs:
                os.environ['LV2_PATH'] = ':'.join(dirs)         # чтобы ffmpeg/ffplay находили те же пакеты
            lspecs, st = core.scan_lv2(self.ff, dirs)
            self.q.put(('lv2', (lspecs, st, dirs)))
        except Exception as e:      # noqa: BLE001
            self.q.put(('log', tr('load_specs_thread.7') % e))
        self.q.put(('restore', None))

    def _on_specs(self, specs):
        self.specs = specs
        self.refilter()
        self.status.setText(tr('on_specs.1') % (self.ver_text, len(specs)))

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
        self.status.setText(tr('counts_status.1') % (
            self.ver_text, len(self.specs), (tr('counts_status.2') + extra[1:] + ')') if extra else ''))

    def _on_lv2(self, lspecs, st, dirs):
        self.specs.update(lspecs)
        self.refilter()
        if st['no_filter']:
            self.log(tr('on_lv2.1'))
            return
        if not st['bundles']:
            self.log(tr('on_lv2.2') % (', '.join(dirs) or tr('on_ladspa.3')))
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
        q = self.search.text().strip().lower()
        grp = lambda n: 1 if n.startswith('ladspa:') else 2 if n.startswith('lv2:') else 0      # noqa: E731
        bad = self.gpanel.forbidden() if self.gpanel else {}          # фильтры, запрещённые в выбранном блоке шаблона (имя -> причина)
        self.lb_bad = bad
        hide = bool(bad) and self.only_cb.isChecked()
        self.names = [n for n in sorted(self.specs, key=lambda n: (grp(n), n))
                      if (not q or q in n.lower() or q in self.specs[n].desc.lower()) and not (hide and n in bad)]
        self.lb.blockSignals(True)
        self.lb.clear()
        for n in self.names:
            it = QListWidgetItem(('⊘ ' if n in bad else '') + '%s — %s' % (n, self.specs[n].desc))
            if n in bad:                # «неактивный» пункт: серый, не выбирается; причина — в подсказке
                it.setFlags(Qt.ItemFlag.NoItemFlags)
                it.setForeground(QColor(core.HINT_COLOR))
                it.setToolTip(bad[n])
            self.lb.addItem(it)
        self.lb.blockSignals(False)
        self.only_cb.setEnabled(bool(bad))
        self.count_lbl.setText(tr('refilter.1') % len(self.names))
        self.on_lb_select()

    def block_reason(self, name):
        """Причина, по которой фильтр нельзя поставить в выбранный блок шаблона (или '')."""
        return self.lb_bad.get(name, '') if self.gpanel else ''

    def on_lb_select(self):
        """Кнопка «Добавить» неактивна, пока выделен фильтр, запрещённый для блока; причина пишется в строку состояния."""
        r = int(self.lb.currentRow())
        why = self.block_reason(self.names[r]) if 0 <= r < len(self.names) else ''
        self.add_btn.setEnabled(not why)
        if why:
            self.status.setText(why)

    # ---- файл и воспроизведение -------------------------------------------------
    def open_file(self):
        p, _ = QFileDialog.getOpenFileName(
            self, tr('build_ui.1'), '',
            '%s (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.wma *.mp4 *.mkv *.webm);;%s (*.*)' % (
                tr('open_file.1'), tr('open_file.2')))
        if p:
            self.set_input(p)

    # ---- запись с микрофона ------------------------------------------------------------------
    def _play_glow(self):
        on = self.player.running()
        if on != self._play_glow_on:
            self._play_glow_on = on
            self.play_edge.setStyleSheet('QFrame#playedge { background: %s; border-radius: 4px; }'
                                         % (core.PLAY_EDGE if on else 'transparent'))

    def _mic_refresh(self):
        """Список источников (заново при каждом открытии списка); выбранный запоминается в настройках."""
        src = core.mic_sources()
        cur = CFG.get('mic_source', '')
        self.mic_cmb.blockSignals(True)
        self.mic_cmb.clear()
        for code, label in src:
            self.mic_cmb.addItem(label, code)
        self.mic_cmb.setCurrentIndex(max(0, self.mic_cmb.findData(cur)))
        self.mic_cmb.blockSignals(False)

    def _mic_pick(self):
        CFG['mic_source'] = self.mic_cmb.currentData() or ''
        try:
            core.save_settings()
        except OSError as e:
            self.log(tr('lang.save_failed') % e)

    def _mic_icon(self, rec):
        ic = make_icon('stop' if rec else 'mic')
        if ic is not None:
            self.mic_btn.setIcon(ic)
        self.mic_btn.setToolTip(tr('mic.tip_stop') if rec else tr('mic.tip'))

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
            os.makedirs(core.RECORDINGS_DIR, exist_ok=True)
        except OSError:
            pass
        sec = int(CFG.get('mic_seconds', 10))
        out = os.path.join(core.RECORDINGS_DIR, time.strftime('mic_%Y%m%d_%H%M%S.wav'))
        self.mic.start(CFG.get('mic_source', ''), sec, out)
        self._mic_icon(True)
        self.status.setText(tr('mic.recording') % sec)

    def _on_mic(self, payload):
        ok, msg, path = payload
        self._mic_icon(False)
        if not ok:
            self.log(tr('mic.fail') + msg)
            self.status.setText(tr('mic.failed'))
            return
        self.set_input(path)
        self.status.setText(tr('mic.done') % os.path.basename(path))
        if self.fp:
            self.play()

    def set_input(self, path):
        self.input = os.path.abspath(path)
        self._clip_key = None
        self.file_lbl.setText(os.path.basename(path))
        self.status.setText(tr('set_input.1'))

    def prepare_source(self):
        s = core.to_number(self.start_edit.text()) or 0
        d = core.to_number(self.dur_edit.text())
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
        rc, msg = core.run(cmd)
        if rc != 0:
            self.log(tr('prepare_source.1') + msg)
            return None
        self._clip_key, self._clip_path = key, out
        return out

    def duration_of(self, path):
        if path not in self._durs:
            d = None
            if self.probe:
                _, out = core.run([self.probe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path])
                d = core.to_number(out.strip().splitlines()[-1]) if out.strip() else None
            self._durs[path] = d
        return self._durs[path]

    def play(self, resume=False):
        """resume=True — перезапуск после правки: продолжить примерно с того же места."""
        if not self.input:
            self.status.setText(tr('play.1'))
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
        byp = self.bypass.isChecked()
        chain = '' if byp else full
        lsig = full if (self.lvl.isChecked() and full) else None
        gain = 0.0
        if lsig:                                        # выравнивание громкости: нужны измерения оригинала и обработанного
            g = self.level_gains(src, full)
            if g is None:                               # меряем в фоне; звук (пере)запустится, когда измерение будет готово
                self._lvl_want, self._lvl_resume = (src, full), resume
                self.status.setText(tr('lvl.measuring'))
                return
            gain = g[0] if byp else g[1]
        af, extra = core.apply_gain(chain, gain)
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
        self.status.setText(txt)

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
            return core.level_gain(lo, lp)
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
                self._lvl[ko] = core.measure_lufs(self.ff, src, '', self.tmpdir)
            if kp not in self._lvl:
                self._lvl[kp] = core.measure_lufs(self.ff, src, full, self.tmpdir)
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

    def stop(self):
        self._lvl_want = None
        self.player.stop()
        self.status.setText(tr('stop.1'))

    def on_changed(self, *_):
        self.update_output()
        if self.auto.isChecked() and self.player.running():
            full = self.chain_string()
            chain = '' if self.bypass.isChecked() else full
            lsig = full if (self.lvl.isChecked() and full) else None
            if self._sig and self._sig[0] == chain and self._lvl_sig == lsig:
                return          # звучащая цепочка (и цепочка, по которой выровнена громкость) не изменилась — перезапуск не нужен
            self._restart_timer.start(400)

    def ff_major(self):
        m = re.match(r'[nN]?(\d+)\.', self.ff_ver or '')
        return int(m.group(1)) if m else None

    def save_chain_file(self):
        """Файл для ffmpeg: -filter_script:a (до 6.x) или -/filter:a (7.0+). Все параметры — явно."""
        insts = [i for i in self.eff_insts() if i.enabled]
        graph = self.graph_active()
        if graph and self.gpanel and not self.gpanel.allow_run():
            return
        if not insts and not graph:
            self.status.setText(tr('save_chain_file.1'))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr('build_ui.22'), os.path.join(core.FILTERS_DIR, 'filters.txt'), '%s (*.txt);;%s (*.*)' % (tr('save_chain_file.2'), tr('open_file.2')))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += '.txt'
        text = (self.chain_string() if graph else core.chain_string(insts, full=True, sep=',\n')) + '\n'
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
        self.status.setText(tr('save_chain_file.6') + path)
        if any(i.spec.lv2 for i in insts):
            use += (tr('save_chain_file.7') % (shlex.quote(':'.join(core.lv2_dirs(core.LV2_CLI)[0])), use.split('    (')[0]))
        self.log(tr('save_chain_file.8') % (path, len(insts), use), info=True)

    def load_chain_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr('build_ui.24'), core.FILTERS_DIR, '%s (*.txt *.ffscript);;%s (*.*)' % (tr('save_chain_file.2'), tr('open_file.2')))
        if not path:
            return
        try:
            with open(path, encoding='utf-8') as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            self.log(tr('load_chain_file.1') % e)
            return
        self.imp.setPlainText(text.strip())
        self.do_import(True)

    def save_result(self):
        if not self.input:
            self.status.setText(tr('play.1'))
            return
        if self.gpanel and not self.gpanel.allow_run():
            return
        base = os.path.splitext(os.path.basename(self.input))[0]
        path, _ = QFileDialog.getSaveFileName(
            self, tr('build_ui.15'), base + '_fx.wav',
            'WAV (*.wav);;FLAC (*.flac);;MP3 (*.mp3);;OGG (*.ogg);;%s (*.*)' % tr('save_result.1'))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += '.wav'
        cmd = [self.ff, '-y', '-hide_banner', '-loglevel', 'error', '-i', self.input, '-vn']
        chain = self.chain_string()
        if chain:
            cmd += ['-af', chain]
        cmd.append(path)
        self.status.setText(tr('save_result.2'))

        def work():
            rc, msg = core.run(cmd, timeout=3600)
            self.q.put(('status', tr('work.1') + path) if rc == 0 else ('log', tr('work.2') + msg))
        threading.Thread(target=work, daemon=True).start()

    def update_output(self):
        self.belt_refresh()
        self.out.setPlainText(self.chain_string() or tr('on_result.2'))
        if self.gpanel:
            self.gpanel.refresh()
        self._vs_hook()

    def _vs_hook(self):
        if self.vsig and self.vsig.alive:
            self.vsig.request()

    def toggle_abx(self):
        """Кнопка «ABX» вдавлена и подсвечена, пока окно теста открыто; повторное нажатие ничего не делает."""
        if self.abx and self.abx.alive:
            return                          # окно уже открыто: повторное нажатие ничего не делает
        self.abx = AbxWindow(self)
        self.abx.show()
        self.abx_refresh()

    def abx_refresh(self):
        b = getattr(self, 'abx_btn', None)
        if b is None:
            return
        on = bool(self.abx and self.abx.alive)
        base = self.palette().button().color().name()
        b.setStyleSheet(button_css(core.BELT_ON_BG if on else base, core.ICON_DARK if on else None, sunken=on))

    def toggle_vsig(self):
        if self.vsig and self.vsig.alive:
            self.vsig.close()
            return
        if not self.ff:
            self.status.setText(tr('toggle_vsig.1'))
            return
        try:
            self.vsig = SignalWindow(self)
            self.vsig.show()
        except Exception as e:      # noqa: BLE001 — показать причину в журнале, а не потерять в консоли
            import traceback
            self.vsig = None
            self.log(tr('toggle_vsig.2') % (e, traceback.format_exc()))
            self.status.setText(tr('toggle_vsig.3'))

    # ---- цепочка ------------------------------------------------------------------
    def eff_insts(self):
        """Всё, что реально звучит: рабочая цепочка (на этапе 2 сюда добавится пресет «патронташа»)."""
        if self.mode == 'tpl' and self.models:
            return list(self.chain)
        out = self.wrap_insts('pre') + list(self.chain) + (list(self.overlay[1]) if self.overlay else [])
        return out + self.wrap_insts('norm') + self.wrap_insts('lim')       # лимитер — самый последний

    def wrap_string(self, key):
        return WRAP_PRE_VARIANTS[self.wrap_pre_variant] if key == 'pre' else WRAP_FILTER[key]

    def wrap_insts(self, key):
        """Фильтры включённой кнопки (до/после цепочки) как список Inst; пусто, если кнопка выключена или фильтра нет в ffmpeg."""
        if not self.wrap.get(key) or not self.specs:
            return []
        ck = (key, self.wrap_string(key), len(self.specs))
        if ck not in self._wrap_cache:
            self._wrap_cache[ck] = core.parse_chain(self.wrap_string(key), self.specs)[0]
        return list(self._wrap_cache[ck])

    def wrap_toggle(self, key):
        self.wrap[key] = not self.wrap[key]
        name = tr(WRAP_NAME[key])
        if self.wrap[key] and not self.wrap_insts(key):
            self.status.setText(tr('wrap.missing') % name)
        else:
            self.status.setText(tr('wrap.added' if self.wrap[key] else 'wrap.removed') % name)
        self.wrap_refresh()
        self.on_changed()

    def wrap_state(self):
        """Состояние трёх кнопок для записи в пресет."""
        return {'pre': (self.wrap_pre_variant + 1) if self.wrap['pre'] else 0, 'norm': self.wrap['norm'], 'lim': self.wrap['lim']}

    def wrap_apply(self, w):
        """Пресет с записанным состоянием кнопок выставляет их так же; старый пресет без этих данных кнопки не трогает."""
        if not w:
            return
        self.wrap['pre'] = w['pre'] > 0
        if w['pre'] > 0:
            self.wrap_pre_variant = w['pre'] - 1
        self.wrap['norm'], self.wrap['lim'] = bool(w['norm']), bool(w['lim'])
        self.wrap_refresh()

    def wrap_variant_menu(self):
        spec = [('cmd', ('● ' if i == self.wrap_pre_variant else '○ ') + v, lambda i=i: self.wrap_set_variant(i))
                for i, v in enumerate(WRAP_PRE_VARIANTS)]
        popup_menu(self, spec, QCursor.pos())

    def wrap_set_variant(self, i):
        self.wrap_pre_variant = i
        self.wrap_refresh()
        self.on_changed()

    def wrap_refresh(self):
        base = self.palette().button().color().name()
        for key, b in self.wrap_btns.items():
            on = self.wrap[key]
            b.setStyleSheet(button_css(core.BELT_ON_BG if on else base, core.ICON_DARK if on else None, sunken=on))
            tip = '%s\n%s\n%s' % (tr(WRAP_NAME[key]), self.wrap_string(key), tr('wrap.state_on' if on else 'wrap.state_off'))
            if key == 'pre':
                tip += '\n' + tr('wrap.pre.alt') % WRAP_PRE_VARIANTS[1 - self.wrap_pre_variant]
            b.setToolTip(tip)

    def working_string(self):
        """Рабочая цепочка режима «Цепочка» (для перезапуска); дорожки шаблона сохраняются отдельно."""
        if self.models:
            return core.chain_string(self.models['chain'].lanes.get('main', []))
        return core.chain_string(self.chain)

    def graph_active(self):
        gm = self.gm
        return gm is not None and not (gm.template == 'stereo' and gm.raw is None)

    def graph_model(self):
        """Модель, которая реально звучит: в режиме «Шаблон» кнопки шумоподавления / нормализации / лимитера добавляются в начало блока
        Pre и в конец блока Post (копия модели, сам шаблон не меняется)."""
        gm = self.gm
        if gm is None or self.mode != 'tpl' or gm.raw is not None or not any(self.wrap.values()):
            return gm
        import copy
        m = copy.copy(gm)
        m.lanes = dict(gm.lanes)
        if 'pre' in m.lanes:
            m.lanes['pre'] = self.wrap_insts('pre') + list(gm.lanes['pre'])
        if 'post' in m.lanes:
            m.lanes['post'] = list(gm.lanes['post']) + self.wrap_insts('norm') + self.wrap_insts('lim')
        return m

    def chain_string(self):
        """Строка для -af: обычная цепочка (режим «Цепочка») либо граф шаблона (режим «Шаблон»)."""
        gm = self.gm
        if gm is None or (gm.template == 'stereo' and gm.raw is None):
            return core.chain_string(self.eff_insts())
        return self.G.build_graph(self.graph_model())

    def refresh_chain(self, select=None):
        self.tree.blockSignals(True)
        self.tree.clear()
        for i, inst in enumerate(self.chain):
            it = QTreeWidgetItem(['✓' if inst.enabled else '✗', '%d. %s' % (i + 1, inst.spec.name)])
            it.setTextAlignment(0, Qt.AlignmentFlag.AlignCenter)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        if select is not None and 0 <= select < len(self.chain):
            self.tree.setCurrentItem(self.tree.topLevelItem(select))      # вызовет on_tree_select
        else:
            self._clear_params()
        self.update_output()

    def selected_index(self):
        it = self.tree.selectedItems()
        return self.tree.indexOfTopLevelItem(it[0]) if it else None

    def add_selected(self):
        r = self.lb.currentRow()
        if r < 0 or r >= len(self.names):
            return
        why = self.block_reason(self.names[r])
        if why:
            self.status.setText(why)
            return
        self.chain.append(core.Inst(self.specs[self.names[r]]))
        self.refresh_chain(select=len(self.chain) - 1)
        self.on_changed()

    def on_tree_select(self):
        i = self.selected_index()
        if i is not None and i < len(self.chain):
            self.build_params(self.chain[i])
            if self.vsig and self.vsig.alive and self.vsig.scope_is_sel():
                self.vsig.request()

    def on_tree_press(self, item, column):
        if column == 0:                   # щелчок по колонке «вкл» переключает фильтр
            i = self.tree.indexOfTopLevelItem(item)
            if not self.chain[i].enabled and self.block_reason(self.chain[i].spec.name):
                self.status.setText(self.block_reason(self.chain[i].spec.name))
                return
            self.chain[i].enabled ^= True
            self.refresh_chain(select=i)
            self.on_changed()

    def toggle_sel(self):
        i = self.selected_index()
        if i is not None:
            if not self.chain[i].enabled and self.block_reason(self.chain[i].spec.name):
                self.status.setText(self.block_reason(self.chain[i].spec.name))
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

    def import_graph(self, text):
        """Вставлена строка шаблона (метки, «;»): разобрать, расставить части по дорожкам, переключить режим и тип шаблона.
        True — строка обработана (в том числе отказом с пояснением); False — это обычная линейная цепочка."""
        G = getattr(self, 'G', None)
        if not self.models or G is None:
            return False
        t = G._norm_graph(text)
        if ';' not in t and not re.search(r'\[[^\[\]]+\]', t):
            return False
        m, warns, why = G.parse_any(text, self.specs)
        for w in warns:
            self.log('⚠ ' + w)
        if m is None:
            self.log(why)
            self.status.setText(why)
            return True
        if m.template == 'stereo':
            return False
        gm = self.models['tpl']
        if self.mode == 'tpl' and (gm.raw is not None or any(gm.lanes.values())) \
                and not self.ask_yes(tr('ms.imp.replace') % G.template_label(m.template)):
            return True
        for lk, insts in m.lanes.items():
            self.gpanel.sanitize(insts, lk)
        self.gpanel.adopt(m)
        self.status.setText(tr('ms.imp.done') % G.template_label(m.template))
        return True

    def do_import(self, replace):
        if not self.specs:
            self.log(tr('do_import.1'))
            return
        if self.import_graph(self.imp.toPlainText()):
            return
        insts, warns = core.parse_chain(self.imp.toPlainText(), self.specs)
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
    def _clear_params(self):
        """Новая пустая прокручиваемая область (старое содержимое удаляется)."""
        self._rows = []
        inner = ParamsInner()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()       # не удаляем сразу: «↺» может вызывать пересборку изнутри собственного обработчика
        self.scroll.setWidget(inner)
        self._play = lay
        self.scroll.verticalScrollBar().setValue(0)

    def _label(self, text, color=None, font=None, wrap=True, margins=(8, 0, 8, 0)):
        lb = QLabel(text)
        lb.setWordWrap(wrap)
        if color:
            lb.setStyleSheet('color: %s' % color)
        if font:
            lb.setFont(font)
        lb.setContentsMargins(*margins)
        lb.setSizePolicy(QSizePolicy.Policy.Ignored if wrap else QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        return lb

    def reset_inst(self, inst):
        for o in inst.spec.options:
            inst.values[o.name] = o.default if o.default is not None else ''
        self.build_params(inst)
        self.on_changed()

    def build_params(self, inst):
        self._clear_params()
        lay, spec = self._play, inst.spec
        lay.addSpacing(8)
        lay.addWidget(self._label(spec.name, font=qfont(CFG['title_size'], True), wrap=False))
        lay.addWidget(self._label(spec.desc, color=core.STATUS_COLOR))
        rb = icon_button('reset', tr('build_params.1'), lambda: self.reset_inst(inst), tr('build_params.2'))
        holder = QHBoxLayout()
        holder.setContentsMargins(8, 6, 8, 6)
        holder.addWidget(rb)
        holder.addStretch(1)
        lay.addLayout(holder)
        shown = [o for o in spec.options if not o.hidden]
        if not shown:
            if 'AVOptions' in spec.raw and not spec.options:
                head = '\n'.join(spec.raw.splitlines()[:40])
                lay.addWidget(self._label(tr('build_params.3'), color=core.ERROR_COLOR))
                self.log(tr('build_params.4') % (spec.name, head))
            else:
                lay.addWidget(self._label(tr('build_params.5')))
        for o in shown:
            self._option_row(lay, inst, o)

    def _option_row(self, lay, inst, o):
        kind = core.option_kind(o)
        cur = inst.values.get(o.name, '')
        outer = ClickFrame()
        outer.setObjectName('row')
        outer.setStyleSheet('QFrame#row { border: %dpx solid transparent; }' % fs(2))
        ol = QVBoxLayout(outer)
        ol.setContentsMargins(fs(3), fs(3), fs(3), fs(3))
        ol.setSpacing(0)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnMinimumWidth(0, fs(85))
        grid.setColumnStretch(1, 1)
        title = o.name + (' (%s)' % '/'.join(o.names[1:]) if len(o.names) > 1 else '')
        if o.title:
            title = '%s  %s' % (o.name, o.title)
        base_color = CFG['param_name_color'] or core.TEXT_COLOR or ''
        lbl = ClickLabel(title)
        lbl.setFont(qfont(core.PARAM_NAME_SIZE, True))
        if base_color:
            lbl.setStyleSheet('color: %s' % base_color)
        grid.addWidget(lbl, 0, 0, Qt.AlignmentFlag.AlignLeft)
        focusable = []
        box = QHBoxLayout()
        box.setContentsMargins(4, 0, 4, 0)
        dflt = o.default if o.default is not None else ''
        sbox = QHBoxLayout()                     # строка под полем: ползунок всегда виден целиком
        sbox.setContentsMargins(0, 2, 0, 0)

        if kind == 'bool':
            chk = NoWheelCombo()                       # селектор «false / true»
            chk.addItems(['false', 'true'])
            dflt_b = o.default if o.default is not None else ''
            chk.setCurrentIndex(1 if core.truthy(cur if cur != '' else dflt_b) else 0)

            def on_bool(_i):
                inst.values[o.name] = chk.currentText()
                self.on_changed()
            chk.currentIndexChanged.connect(on_bool)
            box.addWidget(chk)
            box.addStretch(1)
            focusable.append(chk)
            setter = lambda s: chk.setCurrentIndex(1 if core.truthy(s) else 0)      # noqa: E731
        else:
            def on_str(text):
                inst.values[o.name] = text
                self.on_changed()
            if kind == 'enum':
                w = NoWheelCombo()
                w.setEditable(True)
                w.addItems(o.enum_names())
                w.setCurrentText(cur)
                w.currentTextChanged.connect(on_str)
                w.setMinimumContentsLength(20)
                box.addWidget(w)
                box.addStretch(1)
                focusable.append(w)
                setter = w.setCurrentText
            else:
                is_int = o.type in core.INTLIKE
                edit = NudgeEdit(lambda d, big: core.nudge_text(edit.text(), d, big, is_int, o.lo, o.hi))
                edit.setText(cur)
                edit.textChanged.connect(on_str)
                if kind == 'num':
                    edit.setFixedWidth(QFontMetrics(edit.font()).horizontalAdvance('0') * 16)
                    box.addWidget(edit)
                    box.addStretch(1)
                else:
                    box.addWidget(edit, 1)
                focusable.append(edit)
                sp = core.slider_spec(o) if kind == 'num' else None
                if sp:
                    focusable.insert(0, self._attach_slider(sbox, edit, o, sp, is_int))
                setter = edit.setText
        grid.addLayout(box, 0, 1)
        rb = QPushButton('↺')
        rb.setFixedWidth(QFontMetrics(rb.font()).horizontalAdvance('0') * 4)
        rb.setToolTip(tr('option_row.1') % (dflt if dflt not in (None, '') else tr('option_row.2')))
        rb.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        rb.clicked.connect(lambda _c=False: setter(dflt))
        grid.addWidget(rb, 0, 2)
        grid.addLayout(sbox, 1, 0, 1, 3)
        ol.addLayout(grid)

        hint = o.desc
        if kind == 'num' and o.lo is not None and o.hi is not None and abs(o.lo) < 1e9 and abs(o.hi) < 1e9:
            hint += '  [%g … %g]' % (o.lo, o.hi)
        if o.type == 'flags' and o.consts:
            hint += tr('option_row.3') + ', '.join(n for n, _, _ in o.consts) + tr('option_row.4')
        if dflt != '':
            hint += tr('option_row.5') % dflt
        if kind == 'num' or (kind == 'text' and core.to_number(dflt) is not None):
            hint += tr('option_row.6')
        if any(isinstance(w, LabSlider) for w in focusable):
            hint += tr('option_row.7')
        ol.addWidget(self._label(hint, color=core.HINT_COLOR, font=qfont(CFG['hint_size']),
                                 margins=(fs(30), 0, 8, fs(3))))
        row = {'frame': outer, 'label': lbl, 'title': title, 'base': base_color, 'focus': focusable}
        self._rows.append(row)
        if focusable:                        # щелчок по названию/пустому месту строки выбирает параметр
            first = focusable[0]
            lbl.on_click = outer.on_click = lambda w=first: w.setFocus()
        lay.addWidget(outer)

    def _on_focus(self, _old, new):
        """Подсветка выбранного параметра: цветная рамка и значок ▶ у строки, в которой фокус."""
        for r in self._rows:
            try:
                on = new is not None and any(w is new or w.isAncestorOf(new) for w in r['focus'])
                r['frame'].setStyleSheet('QFrame#row { border: %dpx solid %s; }' % (
                    fs(2), core.SELECTED_COLOR if on else 'transparent'))
                r['label'].setText(('▶ ' if on else '') + r['title'])
                r['label'].setStyleSheet('color: %s' % (core.SELECTED_COLOR if on else r['base']) if (on or r['base']) else '')
            except RuntimeError:        # виджет уже удалён вместе со старой панелью
                pass

    def _attach_slider(self, sbox, edit, o, sp, is_int):
        mode, lo, hi = sp
        lock = [False]

        def pos_to_val(t):
            f = t / 1000.0
            return lo * (hi / lo) ** f if mode == 'log' else lo + (hi - lo) * f

        def val_to_pos(v):
            if mode == 'log':
                f = math.log(v / lo) / math.log(hi / lo) if v > 0 else 0.0
            else:
                f = (v - lo) / (hi - lo)
            return max(0.0, min(1.0, f)) * 1000.0

        def step(direction, big=False):
            curv = core.to_number(edit.text())
            pos = val_to_pos(curv) if curv is not None else float(slider.value())
            v = pos_to_val(min(1000.0, max(0.0, pos + direction * (50.0 if big else 10.0))))
            v = round(v) if is_int else float('%.4g' % v)
            if is_int and curv is not None and v == round(curv):        # шаг мельче единицы — двигаем на 1
                v = round(curv) + direction * (max(1, round((hi - lo) / 10)) if big and mode == 'lin' else 1)
            v = max(lo, min(hi, v))
            edit.setText(core.fmt_num(v, is_int))

        slider = LabSlider(step, lambda: edit.setText(core.fmt_num(lo, is_int)), lambda: edit.setText(core.fmt_num(hi, is_int)))
        slider.setMinimumWidth(fs(160))

        def on_slider(pos):
            if lock[0]:
                return
            v = pos_to_val(float(pos))
            v = round(v) if is_int else float('%.4g' % v)
            cur = core.to_number(edit.text())
            if cur is not None and math.isclose(cur, v, rel_tol=2e-3, abs_tol=1e-12):
                return          # значение не изменилось (программная установка) — ничего не трогаем
            lock[0] = True
            try:
                edit.setText(core.fmt_num(v, is_int))
            finally:
                lock[0] = False

        def on_edit(_text=None):
            if lock[0]:
                return
            v = core.to_number(edit.text())
            if v is not None:
                lock[0] = True
                try:
                    slider.setValue(int(round(val_to_pos(v))))
                finally:
                    lock[0] = False

        slider.valueChanged.connect(on_slider)
        edit.textChanged.connect(on_edit)
        on_edit()
        sbox.addWidget(slider, 1)
        sbox.addSpacing(8)
        return slider


    # ---- патронташ, избранное, банк пресетов ----------------------------------------
    def _sig_of(self, pid):
        return core.insts_sig(core.items_insts(self.cstore.items[pid]['items'], self.specs)[0])

    def _chain_saved(self):
        """Рабочая цепочка совпадает с каким-то записанным пресетом (её не жалко заменить)."""
        if not self.specs:
            return False
        cur = core.insts_sig(self.chain)
        return any(self._sig_of(p) == cur for p in self.cstore.ids())

    def _dlg_parent(self):
        """Окно, из которого открыт диалог (например, окно банка пресетов): диалог привязывается к нему, а не к главному."""
        w = QApplication.activeWindow()
        while w is not None and isinstance(w, (QDialog, QMessageBox)) and w.parentWidget() is not None:
            w = w.parentWidget().window()
        return w if isinstance(w, QWidget) else self

    @staticmethod
    def _refocus(w):
        """После закрытия диалога вернуть фокус окну, из которого он был открыт."""
        def go():
            try:
                w.raise_()
                w.activateWindow()
            except RuntimeError:        # окно уже закрыто
                pass
        QTimer.singleShot(0, go)

    def ask_yes(self, text):
        par = self._dlg_parent()
        r = QMessageBox.question(par, tr('pre.win_title'), text) == QMessageBox.StandardButton.Yes
        self._refocus(par)
        return r

    def ask_alias(self, title, alias='', desc=''):
        par = self._dlg_parent()
        d = PresetDialog(par, title, alias, desc)
        d.exec()
        self._refocus(par)
        return d.result

    def belt_update(self):
        if self.mode == 'tpl' and self.gm is not None:
            self._tbelt_update()
            return
        base = self.palette().button().color().name()
        for i, b in enumerate(self.belt_btns):
            pid = self.cstore.at('belt', i)
            on = self.belt_on == i
            fg = (core.TEXT_COLOR or btn_text()) if pid else core.HINT_COLOR
            b.setStyleSheet(button_css(core.BELT_ON_BG if on else base, fg, sunken=on))
            if pid:
                p = self.cstore.items[pid]
                tip = '%s — %s' % (core.BELT_LETTERS[i], p['alias']) + ('\n' + core.loc(p['desc']) if p['desc'] else '')
                if on:
                    tip += '\n' + tr('pre.mode_load' if self.belt_mode == 'load' else 'pre.mode_over')
                tip += '\n' + tr('pre.belt_hint')
            else:
                tip = tr('pre.belt_tip_empty') % core.BELT_LETTERS[i]
            b.setToolTip(tip)
        self.rec_btn.setStyleSheet(button_css(core.REC_BG if self.rec else base, core.ICON_RED, sunken=self.rec))

    def belt_refresh(self):
        """Подсветка «загружено» гаснет, когда рабочая цепочка перестала совпадать с пресетом кнопки."""
        if self.mode != 'chain' or self.belt_on is None or self.belt_mode != 'load':
            return
        pid = self.cstore.at('belt', self.belt_on)
        if pid is None or not self.specs or self._sig_of(pid) != core.insts_sig(self.chain):
            self.belt_on = self.belt_mode = None
            self.belt_update()

    def toggle_rec(self):
        self.rec = not self.rec
        self.status.setText(tr('pre.rec_on_status') if self.rec else tr('build_ui.26'))
        self.belt_update()

    def belt_off(self):
        self.belt_on = self.belt_mode = self.overlay = None
        self.status.setText(tr('pre.belt_off'))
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
        base = self.palette().button().color().name()
        for i, b in enumerate(self.belt_btns):
            pid = self.store.at('belt', i)
            p = self.store.items[pid] if pid else None
            on = self.tcell_on == i
            fg = (core.TEXT_COLOR or btn_text()) if p else core.HINT_COLOR
            b.setStyleSheet(button_css(core.BELT_ON_BG if on else base, fg, sunken=on))
            if p:
                g = p.get('graph') or {}
                tip = '%s — %s' % (core.BELT_LETTERS[i], p['alias']) + ('\n' + core.loc(p['desc']) if p['desc'] else '') + \
                      '\n%s: %s' % (tr('gt.tb.kind'), self.G.template_label(g.get('template') or g.get('mode') or 'ms'))
                tip += '\n' + tr('gt.tb.hint')
            else:
                tip = tr('gt.tb.empty') % core.BELT_LETTERS[i]
            b.setToolTip(tip)
        self.rec_btn.setStyleSheet(button_css(core.REC_BG if self.rec else base, core.ICON_RED, sunken=self.rec))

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
            self.status.setText(tr('pre.slot_empty') % core.BELT_LETTERS[i])
            return
        self.load_preset(pid)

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
            self.status.setText(tr('gt.tb.empty_tpl'))
            return
        js = self._tpl_json()
        pid = self.store.at(kind, slot)
        if pid:
            if not self.ask_yes(tr('pre.overwrite') % self.store.items[pid]['alias']):
                return
            self.store.set_items(pid, [], graph=js)
        else:
            r = self.ask_alias(tr('pre.dlg_new') % core.place_name(kind, slot))
            if not r:
                return
            pid = self.store.add(r[0], r[1], [], kind, slot, graph=js)
        self.log(tr('pre.saved') % (core.place_name(kind, slot), self.store.items[pid]['alias']), info=True)
        if kind == 'belt':
            self._tmark(slot)
            self.belt_update()

    def _load_template(self, pid):
        """Режим «Шаблон»: шаблон из пресета (банк, избранное, кнопка A–D) заменяет текущий шаблон."""
        p = self.store.items.get(pid)
        if not p:
            return
        if not self.specs:
            self.status.setText(tr('pre.no_specs'))
            return
        gm = self.models['tpl']
        saved = self.tcell_on is not None and self._tsig_now() == self._tsig
        if (gm.raw is not None or any(gm.lanes.values())) and not saved and not self.ask_yes(tr('gt.tb.replace') % p['alias']):
            return
        m, warns = self.G.model_from_json(p.get('graph') or {}, self.specs)
        for w in warns:
            self.log(tr('pre.warn') % (p['alias'], w))
        if m.template == 'stereo':
            self.status.setText(tr('pre.no_filters') % p['alias'])
            return
        self.gpanel.adopt(m, mark=p['slot'] if p['kind'] == 'belt' else None)
        self.status.setText(tr('gt.tb.loaded') % (p['alias'], core.place_name(p['kind'], p['slot'])))

    def belt_press(self, i):
        if self.mode == 'tpl' and self.gm is not None:
            self.tbelt_press(i)
            return
        letter = core.BELT_LETTERS[i]
        if self.rec:                                  # режим записи: рабочая цепочка -> кнопка
            self.rec = False
            self.record_to('belt', i)
            self.belt_update()
            return
        pid = self.cstore.at('belt', i)
        if pid is None:
            self.status.setText(tr('pre.slot_empty') % letter)
            return
        if self.belt_on == i:                         # повторное нажатие выключает
            self.belt_off()
            return
        if not self.specs:
            self.status.setText(tr('pre.no_specs'))
            return
        p = self.cstore.items[pid]
        insts, warns = core.items_insts(p['items'], self.specs)
        for w in warns:
            self.log(tr('pre.warn') % (p['alias'], w))
        if not insts:
            self.status.setText(tr('pre.no_filters') % p['alias'])
            return
        if not self.chain or self._chain_saved():
            self.chain, self.overlay = insts, None
            self.belt_on, self.belt_mode = i, 'load'
            self.wrap_apply(p.get('wrap'))
            self.refresh_chain(select=0)
            self.status.setText(tr('pre.load_on') % (p['alias'], letter))
        else:
            self.overlay = (i, insts)
            self.belt_on, self.belt_mode = i, 'over'
            self.status.setText(tr('pre.over_on') % (p['alias'], letter))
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
                insts = core.items_insts(self.cstore.items[pid]['items'], self.specs)[0]
                changed = self.overlay is None or core.insts_sig(insts) != core.insts_sig(self.overlay[1])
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
            self.fav.show()

    def open_presets(self):
        if self.pwin and self.pwin.alive:
            self.pwin.show()
            self.pwin.raise_()
            self.pwin.activateWindow()
            return
        try:
            self.pwin = PresetsWindow(self)
            self.pwin.show()
        except Exception as e:      # noqa: BLE001
            import traceback
            if self.pwin is not None:
                self.pwin.alive = False
                self.pwin.deleteLater()
            self.pwin = None
            self.log('%s\n%s' % (e, traceback.format_exc()))

    def record_to(self, kind, slot):
        """Записать рабочую цепочку в место (belt/fav). Новый пресет требует алиас, существующий — подтверждения."""
        if self.mode == 'tpl' and self.gm is not None:
            self._record_template(kind, slot)
            return
        if not self.chain:
            self.status.setText(tr('pre.empty_chain'))
            return
        items = core.chain_items(self.chain)
        pid = self.store.at(kind, slot)
        if pid:
            if not self.ask_yes(tr('pre.overwrite') % self.store.items[pid]['alias']):
                return
            self.store.set_items(pid, items, self.wrap_state())
        else:
            r = self.ask_alias(tr('pre.dlg_new') % core.place_name(kind, slot))
            if not r:
                return
            pid = self.store.add(r[0], r[1], items, kind, slot, self.wrap_state())
        self.log(tr('pre.saved') % (core.place_name(kind, slot), self.store.items[pid]['alias']), info=True)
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
        if p['kind'] == 'belt':
            if self.belt_on != p['slot']:
                self.belt_press(p['slot'])
            return
        if not self.specs:
            self.status.setText(tr('pre.no_specs'))
            return
        insts, warns = core.items_insts(p['items'], self.specs)
        for w in warns:
            self.log(tr('pre.warn') % (p['alias'], w))
        if not insts:
            self.status.setText(tr('pre.no_filters') % p['alias'])
            return
        if self.gpanel:
            insts = self.gpanel.sanitize(insts)
        if self.chain and not self._chain_saved() and not self.ask_yes(tr('pre.replace_work') % p['alias']):
            return
        self.chain = insts
        self.wrap_apply(p.get('wrap'))
        self.refresh_chain(select=0)
        self.on_changed()
        self.status.setText(tr('pre.loaded') % p['alias'])

    def to_bank(self, pid, page=None):
        try:
            self.store.to_bank(pid, page)
        except ValueError:
            self.status.setText(tr('pre.page_full'))

    def assign_preset(self, pid, kind, slot):
        try:
            displaced = self.store.assign(pid, kind, slot)
        except ValueError:                            # страница банка заполнена
            self.status.setText(tr('pre.page_full'))
            return
        if displaced:
            self.log(tr('pre.displaced') % self.store.items[displaced]['alias'], info=True)
        elif self.store.last_deleted:
            self.log(tr('pre.displaced_del') % self.store.last_deleted, info=True)

    def update_preset_chain(self, pid):
        if self.mode == 'tpl' and self.gm is not None:
            if not self.can_record():
                self.status.setText(tr('gt.tb.empty_tpl'))
                return
            if self.ask_yes(tr('pre.overwrite') % self.store.items[pid]['alias']):
                self.store.set_items(pid, [], graph=self._tpl_json())
                self.log(tr('pre.updated') % self.store.items[pid]['alias'], info=True)
            return
        if not self.chain:
            self.status.setText(tr('pre.empty_chain'))
            return
        if self.ask_yes(tr('pre.overwrite') % self.store.items[pid]['alias']):
            self.store.set_items(pid, core.chain_items(self.chain), self.wrap_state())
            self.log(tr('pre.updated') % self.store.items[pid]['alias'], info=True)

    def new_preset_from_chain(self, page=None):
        """Новый пресет из рабочей цепочки — в банк, на показанную страницу (или ближайшую со свободным местом)."""
        tpl = self.mode == 'tpl' and self.gm is not None
        if not self.can_record():
            self.status.setText(tr('gt.tb.empty_tpl') if tpl else tr('pre.empty_chain'))
            return None
        page = self.bank_page if page is None else page
        if self.store.free_page(page) is None:
            self.status.setText(tr('pre.page_full'))
            return None
        r = self.ask_alias(tr('pre.dlg_new') % core.place_name('bank', page))
        if not r:
            return None
        if tpl:
            pid = self.store.add(r[0], r[1], [], 'bank', page, graph=self._tpl_json())
        else:
            pid = self.store.add(r[0], r[1], core.chain_items(self.chain), 'bank', page, self.wrap_state())
        self.log(tr('pre.saved') % (core.place_name(*self.store.place(pid)), r[0]), info=True)
        return pid

    def page_menu(self, page, pos):
        """Правый щелчок по пустой ячейке страницы банка: записать сюда рабочую цепочку или перенести пресет."""
        others = [i for i in self.store.ids() if self.store.place(i) != ('bank', page)]
        sub = [('cmd', '%d. %s — %s' % (i, self.store.items[i]['alias'], core.place_name(*self.store.place(i))),
                lambda i=i: self.assign_preset(i, 'bank', page)) for i in others]
        if not others:
            sub = [('cmd', tr('pre.m_no_other'), None, False)]
        popup_menu(self, [('cmd', self.record_label(), lambda: self.new_preset_from_chain(page), self.can_record()),
                          ('sub', tr('pre.m_move_here'), sub)], pos)

    def edit_preset(self, pid):
        p = self.store.items[pid]
        r = self.ask_alias(tr('pre.dlg_edit'), p['alias'], core.loc(p['desc']))
        if r:
            self.store.edit(pid, r[0], r[1])

    def delete_preset(self, pid):
        if self.ask_yes(tr('pre.delete_confirm') % self.store.items[pid]['alias']):
            self.store.remove(pid)

    def record_label(self):
        return tr('pre.m_record_tpl') if self.mode == 'tpl' and self.gm is not None else tr('pre.m_record')

    def pick_assign(self, kind, slot):
        """«Назначить пресет из банка»: окно со страницами банка, выбранный пресет встаёт на место."""
        d = BankPicker(self, self.store, self.bank_page, tr('pre.pick_title') % core.place_name(kind, slot))
        if d.exec() and d.result is not None:
            self.assign_preset(d.result, kind, slot)

    def free_slot(self, pid):
        """«Освободить место»: пресет из банка возвращается в банк, записанный прямо на место — удаляется (после подтверждения)."""
        p = self.store.items[pid]
        if p.get('home', True):
            self.to_bank(pid)
        elif self.ask_yes(tr('pre.free_del_confirm') % p['alias']):
            self.store.remove(pid)
            self.log(tr('pre.deleted') % p['alias'], info=True)

    def slot_menu(self, kind, slot, pos):
        """Правый щелчок по месту (кнопка патронташа, ячейка избранного): назначить пресет, записать цепочку, свойства."""
        pid = self.store.at(kind, slot)
        has_bank = any(self.store.items[p]['kind'] == 'bank' for p in self.store.ids())
        spec = [('cmd', self.record_label(), lambda: self.record_to(kind, slot), self.can_record()),
                ('cmd', tr('pre.m_assign'), lambda: self.pick_assign(kind, slot), has_bank)]     # список — только после выбора пункта
        if pid:
            spec += [('cmd', tr('pre.m_props'), lambda: self.edit_preset(pid)),
                     ('cmd', tr('pre.m_free') if self.store.items[pid].get('home', True) else tr('pre.m_free_del'),
                      lambda: self.free_slot(pid))]
        spec += [None, ('cmd', tr('pre.m_open_win'), self.open_presets)]
        popup_menu(self, spec, pos)

    def preset_menu(self, pid, pos):
        """Правый щелчок по пресету в окне пресетов."""
        spec = [('cmd', tr('pre.m_apply'), lambda: self.load_preset(pid))]
        for kind, size, key in (('belt', core.BELT_SIZE, 'pre.m_belt'), ('fav', self.store.fav_size, 'pre.m_fav')):
            items = []
            for s in range(size):
                occ = self.store.at(kind, s)
                tail = ' — ' + self.store.items[occ]['alias'] if occ else ''
                items.append(('cmd', core.place_name(kind, s) + tail, lambda s=s, kind=kind: self.assign_preset(pid, kind, s)))
            spec.append(('sub', tr(key), items))
        spec.append(('sub', tr('pre.m_bank'), [
            ('cmd', core.place_name('bank', pg) + ' — ' + self.store.page_name(pg),
             lambda pg=pg: self.assign_preset(pid, 'bank', pg)) for pg in range(self.store.n_pages)]))
        spec += [None, ('cmd', tr('pre.m_props'), lambda: self.edit_preset(pid)),
                 ('cmd', tr('pre.b_update'), lambda: self.update_preset_chain(pid)),
                 ('cmd', tr('pre.b_delete'), lambda: self.delete_preset(pid))]
        popup_menu(self, spec, pos)

    def _open_single(self, attr, factory):
        w = getattr(self, attr)
        if w is not None and w.alive:
            w.show()
            w.raise_()
            w.activateWindow()
            return
        try:
            w = factory()
            setattr(self, attr, w)
            w.show()
        except Exception as e:      # noqa: BLE001 — недостроенное окно не оставляем
            import traceback
            setattr(self, attr, None)
            self.log('%s\n%s' % (e, traceback.format_exc()))

    def open_settings(self):
        self._open_single('_settings', lambda: SettingsDialog(self))

    def open_manual(self):
        self._open_single('_manual', lambda: ManualWindow(self))

    def open_reference(self):
        self._open_single('_ref', lambda: ManualWindow(self, 'ref'))

    # ---- язык, перезапуск -------------------------------------------------------
    def _on_lang(self, _idx):
        text = self.lang_cmb.currentText()
        code = next((c for c, v in self.lang_labels.items() if v == text), core.LANG)
        if code == core.LANG:
            return
        cfg = dict(CFG)
        cfg['language'] = code
        self.save_and_restart(cfg)

    def save_and_restart(self, cfg):
        try:
            core.save_settings(cfg=cfg)
        except OSError as e:
            self.log(tr('lang.save_failed') % e)
            self.lang_cmb.setCurrentText(self.lang_labels.get(core.LANG, core.LANG))
            return
        state = {'input': self.input if self.input and os.path.isfile(self.input) else '',
                 'start': self.start_edit.text(), 'dur': self.dur_edit.text(), 'chain': self.working_string(),
                 'wrap': dict(self.wrap), 'wrap_pre': self.wrap_pre_variant, 'lvl': self.lvl.isChecked()}
        if self.models:
            tpl = self.models['tpl']
            state['mode'] = self.mode
            if tpl.raw is not None or any(tpl.lanes.values()) or tpl.template != 'ms':
                state['graph'] = self.G.model_to_json(tpl)
        try:
            if CFG is core.CFG and self.ff:
                self.reload_ui(cfg, state)           # без перезапуска процесса: новое окно открывается на месте старого
            else:
                self.status.setText(tr('lang.restart'))
                QApplication.processEvents()
                self.player.stop()
                core.restart_app(state)
        except Exception as e:      # noqa: BLE001
            import traceback
            self.log(tr('lang.restart_failed') % ('%s\n%s' % (e, traceback.format_exc())))

    def reload_ui(self, cfg, state):
        """Применяет новые настройки (язык, тема, шрифты, масштаб) без перезапуска: строит новое главное окно с тем же содержимым,
        показывает его на месте старого и закрывает старое. Открытые окна (пресеты, избранное, сигнал) открываются заново там же."""
        app = QApplication.instance()
        old_geo = self.geometry()
        old_scale = core.SCALE
        wins = {name: (getattr(self, name).geometry() if getattr(self, name) is not None and getattr(self, name).alive else None)
                for name in ('pwin', 'fav', 'vsig', 'logwin')}
        self.player.stop()
        CFG.clear()
        CFG.update(cfg)
        core.set_language(cfg.get('language', ''))
        core.SCALE = max(0.5, float(cfg['scale']))
        _ICONS.clear()
        setup_app(app)
        new = MainWindow(self.input if self.input and os.path.isfile(self.input) else None, reuse=(self, state))
        if abs(core.SCALE - old_scale) < 1e-9:
            new.setGeometry(old_geo)
        else:
            new.move(old_geo.topLeft())
        new.show()
        app._main = new
        for name, opener in (('pwin', new.open_presets), ('fav', new.toggle_fav), ('vsig', new.toggle_vsig), ('logwin', new.toggle_log)):
            geo = wins[name]
            if geo is not None:
                opener()
                w = getattr(new, name)
                if w is not None and abs(core.SCALE - old_scale) < 1e-9:
                    w.setGeometry(geo)
        app.setQuitOnLastWindowClosed(False)
        try:
            self.close()
        finally:
            app.setQuitOnLastWindowClosed(True)
        self.deleteLater()

    def _restore_state(self):
        st, self._restore = self._restore, None
        if not st:
            return
        inp = st.get('input')
        if inp and os.path.isfile(inp) and self.input != inp:
            self.set_input(inp)
        if st.get('wrap'):
            self.wrap.update({k: bool(v) for k, v in st['wrap'].items() if k in self.wrap})
            self.wrap_pre_variant = int(st.get('wrap_pre', 0)) % len(WRAP_PRE_VARIANTS)
            self.wrap_refresh()
            self.update_output()
        self.start_edit.setText(st.get('start', ''))
        self.dur_edit.setText(st.get('dur', ''))
        if 'lvl' in st:
            self.lvl.setChecked(bool(st['lvl']))
        if st.get('chain') and self.specs:
            self.imp.setPlainText(st['chain'])
            self.do_import(True)
        if st.get('graph') and self.specs and self.gpanel:
            self.gpanel.load_json(st['graph'], quiet=True, switch=False)
        if st.get('mode') == 'tpl':
            self.set_mode('tpl')
        self.log(tr('lang.restored'), info=True)

    def closeEvent(self, e):
        for w in (self.vsig, self.abx, self.fav, self.pwin, self.logwin, self._settings, self._manual, self._ref):
            if w is not None and w.alive:
                w.close()
        self.mic.stop()
        self.player.stop()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().closeEvent(e)


def main():
    import argparse
    ap = argparse.ArgumentParser(description='ffmpeg Filter Lab (PySide6)')
    ap.add_argument('file', nargs='?', help=tr('main.1'))
    ap.add_argument('--ffmpeg', metavar=tr('main.2'), help=tr('main.3'))
    ap.add_argument('--ffplay', metavar=tr('main.2'), help=tr('main.4'))
    ap.add_argument('--ffprobe', metavar=tr('main.2'), help=tr('main.5'))
    ap.add_argument('--ladspa', metavar=tr('main.6'), help=tr('main.7'))
    ap.add_argument('--lv2', metavar=tr('main.6'), help=tr('main.9'))
    ap.add_argument('--scale', type=float, default=None, help=tr('main.15'))
    ap.add_argument('--lang', metavar='CODE', help=tr('main.lang') % (', '.join(core.LANGUAGES) or 'ru, en'))
    a = ap.parse_args()
    core.TOOLS = core.resolve_tools(a.ffmpeg, a.ffplay, a.ffprobe)
    core.LADSPA_CLI = a.ladspa
    core.LV2_CLI = a.lv2
    core.SCALE = max(0.5, a.scale if a.scale else float(CFG['scale']))
    app = QApplication(sys.argv[:1])
    setup_app(app)
    if core.LANG_ERROR:
        print(core.LANG_ERROR, file=sys.stderr)
    win = MainWindow(a.file)
    win.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
