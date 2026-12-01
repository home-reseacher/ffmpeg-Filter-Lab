#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Панель графовых шаблонов для версии ffmpeg Filter Lab на PySide6 (порт ffmpeg_filter_lab_graph_tk.py).

Подключается в MainWindow (ffmpeg_filter_lab_qt.py) над списком цепочки. У MainWindow два рабочих состояния — «Цепочка» (обычная
линейная, модель 'stereo') и «Шаблон» (Mid/Side, L/R, …); кнопки режима переключают их, ничего не стирая. Рабочая цепочка окна —
это ТЕКУЩАЯ ДОРОЖКА активной модели (MainWindow.chain -> модель.lanes[MainWindow.lane]), поэтому весь привычный интерфейс (список
фильтров, параметры, перемещение, импорт, пресеты, воспроизведение) работает с любой дорожкой без изменений.

Панель даёт: выбор шаблона (в режиме «Шаблон»), кнопки дорожек Pre / Mid / Side / Post (с записью рабочей цепочки по ● + кнопка
блока), краткий итог проверки и отдельное окно «Параметры шаблона» (ширина/микс/полосы, обход, «слушать отдельно», выравнивание
задержек, «играть всё равно», режим эксперта).

Логика (модель, правила, проверка) — в ffmpeg_filter_lab_graph.py без Tk/Qt, тот же код, что у версии на Tk.
"""
import json
import os
import re

import ffmpeg_filter_lab as core
import ffmpeg_filter_lab_graph as G
from ffmpeg_filter_lab import tr

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel,
                               QFrame, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)


def short_label(key):
    """Короткое имя кнопки блока: Pre, Mid, Side, Post, L, R, Wet, номер полосы (3), 3 Mid, 3 Side."""
    m = re.fullmatch(r'b(\d+)(?:_(mid|side))?', key)
    if m:
        return m.group(1) + (' ' + m.group(2).capitalize() if m.group(2) else '')
    return {'pre': 'Pre', 'post': 'Post', 'mid': 'Mid', 'side': 'Side', 'left': 'L', 'right': 'R', 'wet': 'Wet', 'main': 'Main'}.get(key, key)


STATE_MAX_LINES = 8          # наибольшая высота (строк) поля итога проверки в окне параметров; дальше — прокрутка


def _num(text):
    """'1,5' / ' 2 ' -> float; ValueError для нечисла."""
    return float(str(text).strip().replace(',', '.'))


def _nums(text):
    return [_num(x) for x in re.split(r'[\s;]+|,(?=\s)', str(text).strip()) if x.strip()]


def _fmt(vals):
    return ' '.join('%g' % v for v in vals)


def _pad(vals, n):
    return (list(vals) + [0.0] * n)[:n]


def _clear_layout(lay):
    for i in reversed(range(lay.count())):
        it = lay.takeAt(i)
        w = it.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()


class GraphPanel(QWidget):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.lock = False                    # идёт программное заполнение полей: обработчики молчат
        self.report = None
        self._fb_key = self._fb = None
        self.lane_btns = {}
        self.frame = self
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.run_check)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(4)
        r1 = QHBoxLayout()
        r1.setSpacing(4)
        self.labels = {k: G.template_label(k) for k in G.TEMPLATE_ORDER if k != 'stereo'}      # «Стерео» — это режим «Цепочка»
        self.tpl_cb = QComboBox()
        self.tpl_cb.addItems(list(self.labels.values()))
        self.tpl_cb.setToolTip(tr('gt.tpl_tip'))
        self.tpl_cb.setEnabled(False)
        self.tpl_cb.activated.connect(self.pick_template)
        self.tpl_cb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        r1.addWidget(self.tpl_cb, 1)
        self.params_btn = QPushButton(tr('gt.params_btn'))
        self.params_btn.setToolTip(tr('gt.params_btn_tip'))
        self.params_btn.setEnabled(False)
        self.params_btn.clicked.connect(lambda _c=False: self.toggle_win())
        r1.addWidget(self.params_btn)
        lay.addLayout(r1)

        # В колонке остаются только селектор, кнопки блоков и короткий итог проверки; всё остальное — в отдельном окне
        # «Параметры шаблона», чтобы панель не вытесняла список фильтров и кнопки цепочки.
        self.lane_box = QWidget()
        self.lane_grid = QGridLayout(self.lane_box)
        self.lane_grid.setContentsMargins(0, 0, 0, 0)
        self.lane_grid.setSpacing(2)
        self.lane_group = QButtonGroup(self)
        self.lane_group.setExclusive(True)
        lay.addWidget(self.lane_box)

        # окно параметров (не модальное, по умолчанию скрыто)
        self.win = QDialog(app)
        self.win.setWindowTitle(tr('gt.params_title'))
        self.win.setModal(False)
        wl = QVBoxLayout(self.win)
        wl.setContentsMargins(8, 8, 8, 8)
        wl.setSpacing(4)
        self.par_box = QWidget()
        self.par_grid = QGridLayout(self.par_box)
        self.par_grid.setContentsMargins(0, 0, 0, 0)
        self.par_grid.setColumnStretch(1, 1)
        wl.addWidget(self.par_box)
        self.pv = {}

        opt = QGridLayout()                     # обход дорожки, соло, задержки
        opt.setContentsMargins(0, 4, 0, 0)
        self.bypass_cb = QCheckBox(tr('gt.lane_bypass'))
        self.bypass_cb.setToolTip(tr('gt.lane_bypass_tip'))
        self.bypass_cb.toggled.connect(lambda _c: self.pick_bypass())
        opt.addWidget(self.bypass_cb, 0, 0)
        opt.addWidget(QLabel(tr('gt.solo')), 0, 1, Qt.AlignmentFlag.AlignRight)
        self.solo_cb = QComboBox()
        self.solo_cb.setToolTip(tr('gt.solo_tip'))
        self.solo_cb.setMinimumContentsLength(18)
        self.solo_cb.activated.connect(self.pick_solo)
        opt.addWidget(self.solo_cb, 0, 2)
        opt.setColumnStretch(2, 1)
        self.delay_btn = QPushButton(tr('gt.delay_align'))
        self.delay_btn.setToolTip(tr('gt.delay_tip'))
        self.delay_btn.clicked.connect(lambda _c=False: self.align_delays())
        opt.addWidget(self.delay_btn, 1, 0)
        self.delay_rst = QPushButton(tr('gt.delay_reset'))
        self.delay_rst.clicked.connect(lambda _c=False: self.reset_delays())
        opt.addWidget(self.delay_rst, 1, 1)
        self.delay_lbl = QLabel('')
        self.delay_lbl.setWordWrap(True)
        self.delay_lbl.setStyleSheet('color: %s' % core.HINT_COLOR)
        opt.addWidget(self.delay_lbl, 1, 2)
        wl.addLayout(opt)

        r4 = QHBoxLayout()
        self.force_cb = QCheckBox(tr('gt.force'))
        self.force_cb.setToolTip(tr('gt.force_tip'))
        self.force_cb.toggled.connect(lambda _c: self.run_check())
        r4.addWidget(self.force_cb)
        r4.addSpacing(12)
        self.expert_cb = QCheckBox(tr('gt.expert'))
        self.expert_cb.setToolTip(tr('gt.expert_tip'))
        self.expert_cb.toggled.connect(lambda _c: self.toggle_expert())
        r4.addWidget(self.expert_cb)
        r4.addStretch(1)
        wl.addLayout(r4)

        # Итог проверки: высота подгоняется под число строк (не больше STATE_MAX_LINES), дальше — полоса прокрутки.
        self.state_lbl = QPlainTextEdit()
        self.state_lbl.setReadOnly(True)
        self.state_lbl.setFrameShape(QFrame.Shape.NoFrame)
        self.state_lbl.viewport().setAutoFillBackground(False)
        self.state_lbl.setMinimumWidth(core.fs(420))
        self._set_state('', core.HINT_COLOR)
        wl.addWidget(self.state_lbl)

        self.exp_box = QWidget()                 # режим эксперта (по умолчанию скрыт)
        el = QVBoxLayout(self.exp_box)
        el.setContentsMargins(0, 4, 0, 0)
        hint = QLabel(tr('gt.expert_hint'))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: %s' % core.HINT_COLOR)
        el.addWidget(hint)
        self.exp_text = QPlainTextEdit()
        self.exp_text.setFixedHeight(self.exp_text.fontMetrics().lineSpacing() * 4 + 16)
        el.addWidget(self.exp_text)
        eb = QHBoxLayout()
        b = QPushButton(tr('gt.expert_apply'))
        b.clicked.connect(lambda _c=False: self.expert_apply())
        eb.addWidget(b)
        eb.addStretch(1)
        b = QPushButton(tr('gt.expert_parse'))
        b.clicked.connect(lambda _c=False: self.expert_parse())
        eb.addWidget(b)
        el.addLayout(eb)
        wl.addWidget(self.exp_box)
        self.exp_box.hide()

        self.rebuild()

    # ---- доступ к модели -------------------------------------------------------------
    @property
    def gm(self):
        return self.app.gm                   # модель активного режима

    @property
    def tpl_model(self):
        return self.app.models['tpl']

    def in_tpl(self):
        return self.app.mode == 'tpl'

    def _is_graph(self):
        return not (self.gm.template == 'stereo' and self.gm.raw is None)

    # ---- что можно ставить в выбранный блок ----------------------------------------------
    def forbidden(self, lane=None):
        """{имя фильтра: причина} для фильтров, запрещённых правилами в блоке (по умолчанию в выбранном). В режиме «Цепочка»
        и в режиме эксперта пусто. Результат кэшируется."""
        app = self.app
        if not self.in_tpl() or self.gm.raw is not None or self.expert_cb.isChecked() or not app.specs:
            return {}
        lane = lane or app.lane
        key = (self.gm.template, lane, id(app.specs), len(app.specs))
        if self._fb_key != key:
            kind = self.gm.lane_kind(lane)
            out = {}
            for n, sp in app.specs.items():
                errs = [i for i in G.classify(sp, lane, kind) if i.level == 'error']
                if errs:
                    out[n] = errs[0].text
            self._fb_key, self._fb = key, out
        return self._fb

    def sanitize(self, insts, lane=None):
        """Вставка цепочки в блок (пресет, строка -af, запись ●): запрещённые для блока фильтры остаются в списке, но выключаются; в
        журнал пишется, какие именно."""
        lane = lane or self.app.lane
        bad = self.forbidden(lane)
        off = []
        for i in insts:
            if i.spec.name in bad and i.enabled:
                i.enabled = False
                off.append(i.spec.name)
        if off:
            self.app.log(tr('gt.sanitized') % (G.lane_label(lane), ', '.join(sorted(set(off)))), level='warn')
        return insts

    def default_lane(self, gm=None):
        gm = gm or self.gm
        keys = gm.lane_keys()
        if gm.template == 'stereo':
            return 'main'
        if gm.lanes.get('pre'):
            return 'pre'
        return next((k for k in keys if k not in ('pre', 'post')), keys[0])

    def set_lane(self, key):
        self.app.lane = key if key in self.gm.lanes else self.default_lane()

    # ---- построение -----------------------------------------------------------------
    def rebuild(self):
        """Перестраивает переключатель дорожек, поля параметров и список «соло» под текущий шаблон."""
        self.lock = True
        try:
            app, gm = self.app, self.gm
            tpl = self.in_tpl()
            self.tpl_cb.setCurrentText(self.labels[self.tpl_model.template])
            self.tpl_cb.setEnabled(tpl)
            for w in (self.force_cb, self.expert_cb, self.params_btn, self.bypass_cb):
                w.setEnabled(tpl)
            if not tpl:
                self.win.hide()
            self.lane_box.setVisible(tpl)
            for b in app.graph_btns:
                b.setEnabled(tpl)
            if app.lane not in gm.lanes:
                self.set_lane(self.default_lane())
            for b in self.lane_btns.values():
                self.lane_group.removeButton(b)
            _clear_layout(self.lane_grid)
            self.lane_btns = {}
            keys = gm.lane_keys()
            cols = min(6, max(1, len(keys)))
            for n, k in enumerate(keys):
                b = QPushButton(self._lane_text(k))
                b.setCheckable(True)
                b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
                b.setToolTip('%s\n%s' % (G.lane_label(k), tr('gt.lane_hint')))
                b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                b.clicked.connect(lambda _c=False, k=k: self.pick_lane(k))
                self.lane_group.addButton(b)
                self.lane_grid.addWidget(b, n // cols, n % cols)
                self.lane_btns[k] = b
            for c in range(cols):
                self.lane_grid.setColumnStretch(c, 1)
            self._sync_lane_checks()
            self._build_params()
            parts = gm.tpl.solo_parts(gm)
            self.solo_map = {tr('gt.solo_none') if p is None else G.lane_label(p): p for p in parts}
            self.solo_cb.clear()
            self.solo_cb.addItems(list(self.solo_map))
            self._sync_solo()
            multi = len(parts) > 1
            for w in (self.solo_cb, self.delay_btn, self.delay_rst):
                w.setEnabled(multi)
            self.bypass_cb.setChecked(app.lane in gm.bypass)
            self.exp_box.setVisible(tpl and self.expert_cb.isChecked())
            self.win.adjustSize()
        finally:
            self.lock = False
        self._delay_text()
        self.refresh()
        self.app.refilter()

    def _sync_lane_checks(self):
        for k, b in self.lane_btns.items():
            b.setChecked(k == self.app.lane)

    def _lane_text(self, key):
        n = len(self.gm.lanes.get(key, []))
        return short_label(key) + (' · %d' % n if n else '')

    def _build_params(self):
        _clear_layout(self.par_grid)
        self.pv = {}
        gm, p, t = self.gm, self.gm.params, self.gm.template
        rows = []
        if t == 'ms':
            rows.append(('width', tr('gt.p.width'), '%g' % p['width_db']))
        elif t == 'par':
            rows.append(('mix', tr('gt.p.mix'), '%g' % p['mix']))
        elif t in ('mb', 'msb'):
            rows.append(('bands', tr('gt.p.bands'), str(gm.bands)))
            rows.append(('split', tr('gt.p.split'), _fmt(p['split'])))
            rows.append(('order', tr('gt.p.order'), p['order']))
            rows.append(('gains', tr('gt.p.gains'), _fmt(_pad(p['gains'], gm.bands))))
            if t == 'msb':
                rows.append(('widths', tr('gt.p.widths'), _fmt(_pad(p['widths'], gm.bands))))
        for n, (key, label, val) in enumerate(rows):
            self.par_grid.addWidget(QLabel(label), n, 0)
            if key in ('order', 'bands'):
                w = QComboBox()
                w.addItems(list(G.ORDERS) if key == 'order' else ['2', '3', '4'])
                w.setCurrentText(str(val))
                w.activated.connect(lambda _i=0: self.apply_params())
                self.pv[key] = w
            else:
                w = QLineEdit(val)
                w.editingFinished.connect(self.apply_params)
                self.pv[key] = w
            w.setToolTip(tr('gt.p.tip'))
            self.par_grid.addWidget(w, n, 1)

    @staticmethod
    def _val(w):
        return w.currentText() if isinstance(w, QComboBox) else w.text()

    def _set_state(self, text, color):
        """Текст итога проверки в окне параметров; высота подгоняется под число строк, при большом числе — прокрутка."""
        t = self.state_lbl
        t.setStyleSheet('QPlainTextEdit { color: %s; background: transparent; }' % color)
        t.setPlainText(text)
        fm = t.fontMetrics()
        w = max(core.fs(300), t.viewport().width() if t.viewport().width() > 50 else core.fs(420)) - 6
        n = sum(max(1, -(-fm.horizontalAdvance(line) // w)) for line in text.split('\n')) if text else 1
        n = min(max(n, 1), STATE_MAX_LINES)
        t.setFixedHeight(fm.lineSpacing() * n + 2 * int(t.document().documentMargin()) + 4)
        if self.win.isVisible():
            self.win.adjustSize()

    def _sync_solo(self):
        cur = self.gm.solo
        for i, (label, part) in enumerate(self.solo_map.items()):
            if part == cur:
                self.solo_cb.setCurrentIndex(i)
                return
        self.solo_cb.setCurrentIndex(0)

    def _delay_text(self):
        d = self.gm.delay_ms
        self.delay_lbl.setText((tr('gt.delay_set') % ', '.join('%s %g' % (G.lane_label(k), v) for k, v in sorted(d.items()))) if d else '')

    # ---- обработчики ----------------------------------------------------------------
    def changed(self, rebuild=False):
        if rebuild:
            self.rebuild()
        self.app.refresh_chain(select=self.app.selected_index())
        self.app.on_changed()

    def pick_template(self, _i=None):
        text = self.tpl_cb.currentText()
        key = next((k for k, v in self.labels.items() if v == text), None)
        gm = self.tpl_model
        if not self.in_tpl() or key is None or key == gm.template:
            return
        lost = any(gm.lanes.get(k) for k in gm.lane_keys() if k not in ('main', 'pre', 'post'))
        if lost and not self.app.ask_yes(tr('gt.tpl_lost')):
            self.tpl_cb.setCurrentText(self.labels[gm.template])
            return
        gm.set_template(key)
        self.expert_cb.blockSignals(True)
        self.expert_cb.setChecked(False)
        self.expert_cb.blockSignals(False)
        self.exp_box.hide()
        self.set_lane(self.default_lane())
        self.changed(rebuild=True)

    def toggle_win(self):
        """Окно «Параметры шаблона»: ширина/микс/полосы, «слушать», обход, задержки, «играть всё равно», режим эксперта."""
        if not self.in_tpl():
            return
        if self.win.isVisible():
            self.win.hide()
        else:
            self.win.show()
            self.win.raise_()
            self.win.activateWindow()

    def on_mode(self):
        """Переключили «Цепочка» / «Шаблон»."""
        self.rebuild()
        self.run_check()

    def record_lane(self, key):
        """● + кнопка блока: рабочая цепочка режима «Цепочка» записывается в блок шаблона (копией — один и тот же набор можно записать
        в несколько блоков)."""
        app, gm = self.app, self.gm
        src = app.models['chain'].lanes.get('main', [])
        if not src:
            app.status.setText(tr('pre.empty_chain'))
            return
        name = G.lane_label(key)
        if gm.lanes.get(key) and not app.ask_yes(tr('gt.rec_lane_overwrite') % name):
            return
        gm.lanes[key] = self.sanitize(core.items_insts(core.chain_items(src), app.specs)[0], key)
        app.status.setText(tr('gt.rec_lane_done') % (len(gm.lanes[key]), name))
        if key == app.lane:
            app.refresh_chain()
        app.on_changed()

    def pick_lane(self, key):
        if self.lock:
            return
        if self.app.rec and self.in_tpl():
            self.app.rec = False
            self._sync_lane_checks()
            self.record_lane(key)
            self.app.belt_update()
            return
        self.app.lane = key
        self.lock = True
        self.bypass_cb.setChecked(key in self.gm.bypass)
        self.lock = False
        self.app.refresh_chain()
        self.app.refilter()

    def pick_bypass(self):
        if self.lock:
            return
        (self.gm.bypass.add if self.bypass_cb.isChecked() else self.gm.bypass.discard)(self.app.lane)
        self.app.on_changed()

    def pick_solo(self, _i=None):
        if self.lock:
            return
        self.gm.solo = self.solo_map.get(self.solo_cb.currentText())
        self.app.on_changed()

    def apply_params(self):
        if self.lock or not self.pv:
            return
        gm, p, t = self.gm, self.gm.params, self.gm.template
        before = G.skeleton_text(gm.tpl.skeleton(gm)) if t != 'stereo' else ''
        rebuild = False
        v = lambda k: self._val(self.pv[k])      # noqa: E731
        try:
            if t == 'ms':
                p['width_db'] = _num(v('width'))
            elif t == 'par':
                p['mix'] = _num(v('mix'))
            elif t in ('mb', 'msb'):
                n = int(v('bands'))
                if n != gm.bands:
                    gm.set_bands(n)
                    rebuild = True
                else:
                    sp = _nums(v('split'))
                    if len(sp) != n - 1:
                        self.app.status.setText(tr('gt.err.split_count') % (n - 1))
                        self._build_params()
                        return
                    p['split'] = sp
                p['order'] = v('order')
                if not rebuild:
                    p['gains'] = _pad(_nums(v('gains')), n)
                    if t == 'msb':
                        p['widths'] = _pad(_nums(v('widths')), n)
        except ValueError:
            self.app.status.setText(tr('gt.err.number'))
            self._build_params()
            return
        gm.sync_lanes()
        after = G.skeleton_text(gm.tpl.skeleton(gm))
        if rebuild:
            self.set_lane(self.app.lane)
            self.rebuild()
            self.app.refresh_chain()
        if after != before or rebuild:
            self.app.on_changed()
        self.refresh()

    # ---- задержки ---------------------------------------------------------------------
    def align_delays(self):
        app = self.app
        if not app.ff:
            app.status.setText(tr('gt.delay_noff'))
            return
        self.gm.delay_ms = {}
        delays, _lat = G.suggest_delays(app.ff, self.gm)
        if not delays:
            app.status.setText(tr('gt.delay_none'))
        else:
            self.gm.delay_ms = delays
        self._delay_text()
        app.on_changed()

    def reset_delays(self):
        self.gm.delay_ms = {}
        self._delay_text()
        self.app.on_changed()

    # ---- проверка ---------------------------------------------------------------------
    def refresh(self):
        """Вызывается из MainWindow.update_output: подписи дорожек и (с задержкой) индикатор проверки."""
        for k, b in self.lane_btns.items():
            b.setText(self._lane_text(k))
        if self.in_tpl():
            self.app.belt_update()
        self._timer.start(350)

    def run_check(self):
        self._timer.stop()
        gm, app = self.gm, self.app
        if not self._is_graph():
            self.report = None
            self._set_state('', core.HINT_COLOR)
            return None
        self.report = G.check(app.ff, app.graph_model(), app.specs, dry=bool(app.ff))
        rep = self.report
        head = rep.summary()
        if rep.errors and self.force_cb.isChecked():
            head += ' ' + tr('gt.forced')
        body = '\n'.join(rep.lines())
        self._set_state(('✗ ' if rep.errors else '⚠ ' if rep.warnings else '✓ ') + head + ('\n' + body if body else ''),
                        core.ERROR_COLOR if rep.errors else core.HINT_COLOR)
        return rep

    def allow_run(self):
        """Можно ли сейчас играть/сохранять. Блокировка при ошибках, если не включено «играть всё равно»."""
        if not self._is_graph():
            return True
        rep = self.run_check()
        if rep is None or rep.can_run(self.force_cb.isChecked()):
            return True
        self.app.player.stop()
        self.app.status.setText(rep.summary())
        self.app.log('\n'.join(rep.lines()))
        return False

    # ---- режим эксперта -----------------------------------------------------------------
    def toggle_expert(self):
        if not self.in_tpl():
            self.expert_cb.blockSignals(True)
            self.expert_cb.setChecked(False)
            self.expert_cb.blockSignals(False)
            return
        on = self.expert_cb.isChecked()
        self.exp_box.setVisible(on)
        if on:
            self.exp_text.setPlainText(G.build_graph(self.gm) if self._is_graph() else self.app.chain_string())
        elif self.gm.raw is not None:
            self.gm.raw = None
            self.changed(rebuild=True)
        QTimer.singleShot(0, self.app.refilter)
        self.win.adjustSize()

    def expert_apply(self):
        text = re.sub(r'\s*\[[^\[\]]+\]\s*$', '', G._norm_graph(self.exp_text.toPlainText()))
        self.gm.raw = text or None
        self.changed()

    def expert_parse(self):
        app = self.app
        if not app.specs:
            app.log(tr('do_import.1'))
            return
        txt = self.exp_text.toPlainText()
        m, warns, why = G.parse_any(txt, app.specs)
        for w in warns:
            app.log('⚠ ' + w)
        if m is None:
            errs = G.graph_check(txt)
            app.log('\n'.join(errs) if errs else why)
            return
        self.adopt(m)
        app.log(tr('gt.parsed') % G.template_label(m.template), info=True)

    def adopt(self, model, mark=None, switch=True):
        """Принять готовую модель (после разбора строки, загрузки файла или ячейки патронташа). Линейная цепочка уходит в режим
        «Цепочка», остальные шаблоны — в режим «Шаблон»; switch=False режим не переключает (восстановление после перезапуска)."""
        app = self.app
        target = 'chain' if model.template == 'stereo' else 'tpl'
        app.models[target] = model
        app.lane_sel[target] = self.default_lane(model)
        self.expert_cb.blockSignals(True)
        self.expert_cb.setChecked(False)
        self.expert_cb.blockSignals(False)
        self.exp_box.hide()
        if target != app.mode and switch:
            app.set_mode(target)
        elif target == app.mode:
            self.changed(rebuild=True)
        else:
            self.rebuild()
        if mark is not None:
            app._tmark(mark)
            app.belt_update()

    # ---- файл ---------------------------------------------------------------------------
    def save_json(self):
        path, _ = QFileDialog.getSaveFileName(self.app, tr('gt.save_tip'), os.path.join(core.TEMPLATES_DIR, 'graph.json'),
                                              '%s (*.json);;%s (*.*)' % (tr('gt.file_type'), tr('open_file.2')))
        if not path:
            return
        if not re.search(r'\.[^/\\]+$', path):
            path += '.json'
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(G.model_to_json(self.gm), f, ensure_ascii=False, indent=1)
        except OSError as e:
            self.app.log(tr('gt.file_err') % e)
            return
        self.app.status.setText(tr('gt.saved') + path)

    def load_json_file(self):
        path, _ = QFileDialog.getOpenFileName(self.app, tr('gt.load_tip'), core.TEMPLATES_DIR,
                                              '%s (*.json);;%s (*.*)' % (tr('gt.file_type'), tr('open_file.2')))
        if not path:
            return
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            self.app.log(tr('gt.file_err') % e)
            return
        self.load_json(data)

    def load_json(self, data, quiet=False, switch=True):
        if not self.app.specs:
            self.app.log(tr('do_import.1'))
            return
        m, warns = G.model_from_json(data, self.app.specs)
        for w in warns:
            self.app.log('⚠ ' + w)
        self.adopt(m, switch=switch)
        if not quiet:
            self.app.status.setText(tr('gt.loaded'))
