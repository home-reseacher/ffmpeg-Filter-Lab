#!/usr/bin/env python3
"""Панель графовых шаблонов для Tk-версии ffmpeg Filter Lab.

Подключается в App (ffmpeg_filter_lab.py) над списком цепочки. У App два рабочих состояния — «Цепочка» (обычная линейная,
модель 'stereo') и «Шаблон» (Mid/Side, L/R, …); кнопки режима переключают их, ничего не стирая. Рабочая цепочка App — это
ТЕКУЩАЯ ДОРОЖКА активной модели (App.chain -> модель.lanes[App.lane]), поэтому весь привычный интерфейс (список фильтров,
параметры, перемещение, импорт, пресеты, воспроизведение) работает с любой дорожкой без изменений. Панель даёт: выбор шаблона
(в режиме «Шаблон»), кнопки дорожек Pre / Mid / Side / Post (с записью рабочей цепочки по ● + кнопка блока), параметры шаблона,
«слушать отдельно», выравнивание задержек, индикатор проверки, «играть всё равно» и режим эксперта.

Логика (модель, правила, проверка) — в ffmpeg_filter_lab_graph.py без Tk, поэтому тот же код пригоден для Qt.
"""
import json
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import ffmpeg_filter_lab as core
import ffmpeg_filter_lab_graph as G

tr = core.tr


def short_label(key):
    """Короткое имя кнопки блока: Pre, Mid, Side, Post, L, R, Wet, номер полосы (3), 3 Mid, 3 Side."""
    m = re.fullmatch(r'b(\d+)(?:_(mid|side))?', key)
    if m:
        return m.group(1) + (' ' + m.group(2).capitalize() if m.group(2) else '')
    return {'pre': 'Pre', 'post': 'Post', 'mid': 'Mid', 'side': 'Side', 'left': 'L', 'right': 'R', 'wet': 'Wet', 'main': 'Main'}.get(key, key)


STATE_CHARS, STATE_MAX_LINES = 58, 8        # ширина и наибольшая высота (строк) поля итога проверки в окне параметров


def _num(text):
    """'1,5' / ' 2 ' -> float; ValueError для нечисла."""
    return float(str(text).strip().replace(',', '.'))


def _nums(text):
    return [_num(x) for x in re.split(r'[\s;]+|,(?=\s)', str(text).strip()) if x.strip()]


def _fmt(vals):
    return ' '.join('%g' % v for v in vals)


def _pad(vals, n):
    return (list(vals) + [0.0] * n)[:n]


class GraphPanel:
    def __init__(self, app, parent):
        self.app = app
        self.lock = False                    # идёт программное заполнение полей: обработчики молчат
        self.report = None
        self._after = None
        self._fb_key = self._fb = None
        self.lane_btns = {}
        self.f = ttk.Frame(parent, padding=(0, 2))
        self.frame = self.f
        f = self.f
        f.columnconfigure(0, weight=1)

        r1 = ttk.Frame(f)
        r1.grid(row=0, column=0, sticky='ew')
        self.labels = {k: G.template_label(k) for k in G.TEMPLATE_ORDER if k != 'stereo'}      # «Стерео» — это режим «Цепочка»
        self.tpl_var = tk.StringVar(value=self.labels[self.tpl_model.template])
        self.tpl_cb = ttk.Combobox(r1, textvariable=self.tpl_var, values=list(self.labels.values()), state='disabled',
                                   width=max(len(v) for v in self.labels.values()))
        self.tpl_cb.pack(side='left', fill='x', expand=True)
        self.tpl_cb.bind('<<ComboboxSelected>>', self.pick_template)
        self.tpl_cb.tip = core.Tooltip(self.tpl_cb, tr('gt.tpl_tip'))
        self.params_btn = ttk.Button(r1, text=tr('gt.params_btn'), command=self.toggle_win, state='disabled')
        self.params_btn.pack(side='left', padx=(4, 0))
        self.params_btn.tip = core.Tooltip(self.params_btn, tr('gt.params_btn_tip'))

        # В колонке остаются только селектор, кнопки блоков и короткий итог проверки; всё остальное — в отдельном окне
        # «Параметры шаблона», чтобы панель не вытесняла список фильтров и кнопки цепочки.
        self.lane_box = ttk.Frame(f)
        self.lane_box.grid(row=1, column=0, sticky='ew', pady=(4, 0))
        self.lane_var = tk.StringVar(value=app.lane)

        self.win = tk.Toplevel(app.root)
        self.win.title(tr('gt.params_title'))
        self.win.withdraw()
        self.win.protocol('WM_DELETE_WINDOW', self.win.withdraw)
        self.win.bind('<Escape>', lambda _e: self.win.withdraw())
        pf = ttk.Frame(self.win, padding=8)
        pf.pack(fill='both', expand=True)
        pf.columnconfigure(0, weight=1)
        self.pf = pf

        self.par_box = ttk.Frame(pf)
        self.par_box.grid(row=0, column=0, sticky='ew', pady=(0, 4))
        self.pv = {}

        self.opt_box = ttk.Frame(pf)              # обход дорожки, соло, задержки
        self.opt_box.grid(row=1, column=0, sticky='ew', pady=(4, 0))
        self.bypass_var = tk.BooleanVar(value=False)
        self.bypass_cb = ttk.Checkbutton(self.opt_box, text=tr('gt.lane_bypass'), variable=self.bypass_var, command=self.pick_bypass)
        self.bypass_cb.grid(row=0, column=0, sticky='w')
        self.bypass_cb.tip = core.Tooltip(self.bypass_cb, tr('gt.lane_bypass_tip'))
        ttk.Label(self.opt_box, text=tr('gt.solo')).grid(row=0, column=1, sticky='e', padx=(10, 2))
        self.solo_var = tk.StringVar()
        self.solo_cb = ttk.Combobox(self.opt_box, textvariable=self.solo_var, state='readonly', width=22)
        self.solo_cb.grid(row=0, column=2, sticky='ew')
        self.solo_cb.bind('<<ComboboxSelected>>', self.pick_solo)
        self.solo_cb.tip = core.Tooltip(self.solo_cb, tr('gt.solo_tip'))
        self.opt_box.columnconfigure(2, weight=1)
        self.delay_btn = ttk.Button(self.opt_box, text=tr('gt.delay_align'), command=self.align_delays)
        self.delay_btn.grid(row=1, column=0, sticky='w', pady=(4, 0))
        self.delay_btn.tip = core.Tooltip(self.delay_btn, tr('gt.delay_tip'))
        self.delay_rst = ttk.Button(self.opt_box, text=tr('gt.delay_reset'), command=self.reset_delays)
        self.delay_rst.grid(row=1, column=1, sticky='w', padx=(10, 0), pady=(4, 0))
        self.delay_lbl = ttk.Label(self.opt_box, text='', foreground=core.HINT_COLOR, wraplength=core.fs(260))
        self.delay_lbl.grid(row=1, column=2, sticky='w', padx=6, pady=(4, 0))

        r4 = ttk.Frame(pf)
        r4.grid(row=2, column=0, sticky='ew', pady=(4, 0))
        self.force_var = tk.BooleanVar(value=False)
        self.force_cb = ttk.Checkbutton(r4, text=tr('gt.force'), variable=self.force_var, command=self.run_check)
        self.force_cb.pack(side='left')
        self.force_cb.tip = core.Tooltip(self.force_cb, tr('gt.force_tip'))
        self.expert_var = tk.BooleanVar(value=False)
        self.expert_cb = ttk.Checkbutton(r4, text=tr('gt.expert'), variable=self.expert_var, command=self.toggle_expert)
        self.expert_cb.pack(side='left', padx=12)
        self.expert_cb.tip = core.Tooltip(self.expert_cb, tr('gt.expert_tip'))

        # Итог проверки: высота подгоняется под число строк (не больше STATE_MAX_LINES), дальше — полоса прокрутки.
        sf = ttk.Frame(pf)
        sf.grid(row=3, column=0, sticky='ew', pady=(4, 0))
        sf.columnconfigure(0, weight=1)
        self.state_lbl = tk.Text(sf, width=STATE_CHARS, height=1, wrap='word', state='disabled', borderwidth=0, highlightthickness=0,
                                 background=ttk.Style().lookup('TFrame', 'background') or self.win.cget('background'))
        self.state_sb = ttk.Scrollbar(sf, orient='vertical', command=self.state_lbl.yview)
        self.state_lbl.configure(yscrollcommand=self.state_sb.set)
        self.state_lbl.grid(row=0, column=0, sticky='ew')
        self._set_state('', core.HINT_COLOR)

        self.exp_box = ttk.Frame(pf)              # режим эксперта (по умолчанию скрыт)
        self.exp_box.columnconfigure(0, weight=1)
        ttk.Label(self.exp_box, text=tr('gt.expert_hint'), foreground=core.HINT_COLOR, wraplength=core.fs(420),
                  justify='left').grid(row=0, column=0, columnspan=2, sticky='w')
        self.exp_text = tk.Text(self.exp_box, height=4, width=20, wrap='word')
        self.exp_text.grid(row=1, column=0, columnspan=2, sticky='ew', pady=2)
        b = ttk.Button(self.exp_box, text=tr('gt.expert_apply'), command=self.expert_apply)
        b.grid(row=2, column=0, sticky='w')
        b = ttk.Button(self.exp_box, text=tr('gt.expert_parse'), command=self.expert_parse)
        b.grid(row=2, column=1, sticky='e')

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
        if not self.in_tpl() or self.gm.raw is not None or self.expert_var.get() or not app.specs:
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
        """Вставка цепочки в блок (пресет, строка -af, запись ●): запрещённые для блока фильтры остаются в списке, но выключаются; в журнал
        пишется, какие именно."""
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
        self.lane_var.set(self.app.lane)

    # ---- построение -----------------------------------------------------------------
    def rebuild(self):
        """Перестраивает переключатель дорожек, поля параметров и список «соло» под текущий шаблон."""
        self.lock = True
        try:
            gm = self.gm
            tpl = self.in_tpl()
            self.tpl_var.set(self.labels[self.tpl_model.template])
            self.tpl_cb.configure(state='readonly' if tpl else 'disabled')
            for w in (self.force_cb, self.expert_cb):
                w.configure(state='normal' if tpl else 'disabled')
            self.params_btn.configure(state='normal' if tpl else 'disabled')
            if not tpl:
                self.win.withdraw()
            for b in self.app.graph_btns:
                b.configure(state='normal' if tpl else 'disabled')
            if self.app.lane not in gm.lanes:
                self.set_lane(self.default_lane())
            for w in self.lane_box.winfo_children():
                w.destroy()
            self.lane_btns = {}
            keys = gm.lane_keys()
            cols = min(6, max(1, len(keys)))
            for n, k in enumerate(keys):
                b = ttk.Radiobutton(self.lane_box, style='Toolbutton', text=self._lane_text(k), value=k,
                                    variable=self.lane_var, command=self.pick_lane)
                b.grid(row=n // cols, column=n % cols, sticky='ew', padx=1, pady=1)
                b.tip = core.Tooltip(b, '%s\n%s' % (G.lane_label(k), tr('gt.lane_hint')))
                self.lane_btns[k] = b
            for c in range(cols):
                self.lane_box.columnconfigure(c, weight=1, uniform='lanes')
            self.lane_var.set(self.app.lane)
            self._build_params()
            parts = gm.tpl.solo_parts(gm)
            self.solo_map = {tr('gt.solo_none') if p is None else G.lane_label(p): p for p in parts}
            self.solo_cb.configure(values=list(self.solo_map))
            self._sync_solo()
            multi = len(parts) > 1
            for w in (self.solo_cb, self.delay_btn, self.delay_rst):
                w.configure(state='readonly' if (w is self.solo_cb and multi) else ('normal' if multi else 'disabled'))
            self.bypass_cb.configure(state='normal' if tpl else 'disabled')
            self.bypass_var.set(self.app.lane in gm.bypass)
            if tpl:
                self.lane_box.grid()
                self.par_box.grid()
                self.opt_box.grid()
            else:
                self.lane_box.grid_remove()
                self.par_box.grid_remove()
                self.opt_box.grid_remove()
            if tpl and self.expert_var.get():
                self.exp_box.grid(row=4, column=0, sticky='ew', pady=(4, 0))
            else:
                self.exp_box.grid_remove()
            self.lane_box.update_idletasks()
        finally:
            self.lock = False
        self._delay_text()
        self.refresh()
        self.app.refilter()

    def _lane_text(self, key):
        n = len(self.gm.lanes.get(key, []))
        return short_label(key) + (' · %d' % n if n else '')

    def _build_params(self):
        for w in self.par_box.winfo_children():
            w.destroy()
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
        self.par_box.columnconfigure(1, weight=1)
        for n, (key, label, val) in enumerate(rows):
            ttk.Label(self.par_box, text=label).grid(row=n, column=0, sticky='w', padx=(0, 6))
            var = tk.StringVar(value=val)
            self.pv[key] = var
            if key == 'order':
                w = ttk.Combobox(self.par_box, textvariable=var, values=list(G.ORDERS), state='readonly', width=6)
                w.bind('<<ComboboxSelected>>', self.apply_params)
                w.grid(row=n, column=1, sticky='w', pady=1)
            elif key == 'bands':
                w = ttk.Combobox(self.par_box, textvariable=var, values=['2', '3', '4'], state='readonly', width=4)
                w.bind('<<ComboboxSelected>>', self.apply_params)
                w.grid(row=n, column=1, sticky='w', pady=1)
            else:
                w = ttk.Entry(self.par_box, textvariable=var, width=18)
                w.bind('<Return>', self.apply_params)
                w.bind('<FocusOut>', self.apply_params)
                w.grid(row=n, column=1, sticky='ew', pady=1)
            w.tip = core.Tooltip(w, tr('gt.p.tip'))

    def _set_state(self, text, color):
        """Текст итога проверки в окне параметров; высота окна подгоняется под число строк, при большом числе — прокрутка."""
        t = self.state_lbl
        t.configure(state='normal', foreground=color)
        t.delete('1.0', 'end')
        t.insert('1.0', text)
        t.configure(state='disabled')
        n = sum(max(1, -(-len(line) // (STATE_CHARS - 2))) for line in text.split('\n')) if text else 1
        t.configure(height=min(max(n, 1), STATE_MAX_LINES))
        if n > STATE_MAX_LINES:
            self.state_sb.grid(row=0, column=1, sticky='ns')
        else:
            self.state_sb.grid_remove()
        t.yview_moveto(0)

    def _sync_solo(self):
        cur = self.gm.solo
        for label, part in self.solo_map.items():
            if part == cur:
                self.solo_var.set(label)
                return
        self.solo_var.set(next(iter(self.solo_map)))

    def _delay_text(self):
        d = self.gm.delay_ms
        self.delay_lbl.configure(text=(tr('gt.delay_set') % ', '.join('%s %g' % (G.lane_label(k), v) for k, v in sorted(d.items()))) if d else '')

    # ---- обработчики ----------------------------------------------------------------
    def changed(self, rebuild=False):
        if rebuild:
            self.rebuild()
        self.app.refresh_chain(select=self.app.selected_index())
        self.app.on_changed()

    def pick_template(self, _e=None):
        key = next((k for k, v in self.labels.items() if v == self.tpl_var.get()), None)
        gm = self.tpl_model
        if not self.in_tpl() or key is None or key == gm.template:
            return
        lost = any(gm.lanes.get(k) for k in gm.lane_keys() if k not in ('main', 'pre', 'post'))
        if lost and not messagebox.askyesno(tr('gt.title'), tr('gt.tpl_lost'), parent=self.app.root):
            self.tpl_var.set(self.labels[gm.template])
            return
        gm.set_template(key)
        self.expert_var.set(False)
        self.exp_box.grid_remove()
        self.set_lane(self.default_lane())
        self.changed(rebuild=True)

    def toggle_win(self):
        """Окно «Параметры шаблона»: ширина/микс/полосы, «слушать», обход, задержки, «играть всё равно», режим эксперта."""
        if not self.in_tpl():
            return
        if self.win.state() == 'withdrawn':
            self.win.deiconify()
            self.win.lift()
        else:
            self.win.withdraw()

    def on_mode(self):
        """Переключили «Цепочка» / «Шаблон»."""
        self.rebuild()
        self.run_check()

    def record_lane(self, key):
        """● + кнопка блока: рабочая цепочка режима «Цепочка» записывается в блок шаблона (копией — один и тот же набор можно записать в несколько блоков)."""
        app, gm = self.app, self.gm
        src = app.models['chain'].lanes.get('main', [])
        if not src:
            app.status.set(tr('pre.empty_chain'))
            return
        name = G.lane_label(key)
        if gm.lanes.get(key) and not messagebox.askyesno(tr('gt.title'), tr('gt.rec_lane_overwrite') % name, parent=app.root):
            return
        gm.lanes[key] = self.sanitize(core.items_insts(core.chain_items(src), app.specs)[0], key)
        app.status.set(tr('gt.rec_lane_done') % (len(gm.lanes[key]), name))
        if key == app.lane:
            app.refresh_chain()
        app.on_changed()

    def pick_lane(self):
        if self.lock:
            return
        if self.app.rec and self.in_tpl():
            key = self.lane_var.get()
            self.lane_var.set(self.app.lane)
            self.app.rec = False
            self.record_lane(key)
            self.app.belt_update()
            return
        self.app.lane = self.lane_var.get()
        self.bypass_var.set(self.app.lane in self.gm.bypass)
        self.app.refresh_chain()
        self.app.refilter()

    def pick_bypass(self):
        if self.lock:
            return
        (self.gm.bypass.add if self.bypass_var.get() else self.gm.bypass.discard)(self.app.lane)
        self.app.on_changed()

    def pick_solo(self, _e=None):
        if self.lock:
            return
        self.gm.solo = self.solo_map.get(self.solo_var.get())
        self.app.on_changed()

    def apply_params(self, _e=None):
        if self.lock or not self.pv:
            return
        gm, p, t = self.gm, self.gm.params, self.gm.template
        before = G.skeleton_text(gm.tpl.skeleton(gm)) if t != 'stereo' else ''
        rebuild = False
        try:
            if t == 'ms':
                p['width_db'] = _num(self.pv['width'].get())
            elif t == 'par':
                p['mix'] = _num(self.pv['mix'].get())
            elif t in ('mb', 'msb'):
                n = int(self.pv['bands'].get())
                if n != gm.bands:
                    gm.set_bands(n)
                    rebuild = True
                else:
                    sp = _nums(self.pv['split'].get())
                    if len(sp) != n - 1:
                        self.app.status.set(tr('gt.err.split_count') % (n - 1))
                        self._build_params()
                        return
                    p['split'] = sp
                p['order'] = self.pv['order'].get()
                if not rebuild:
                    p['gains'] = _pad(_nums(self.pv['gains'].get()), n)
                    if t == 'msb':
                        p['widths'] = _pad(_nums(self.pv['widths'].get()), n)
        except ValueError:
            self.app.status.set(tr('gt.err.number'))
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
            app.status.set(tr('gt.delay_noff'))
            return
        self.gm.delay_ms = {}
        delays, lat = G.suggest_delays(app.ff, self.gm)
        if not delays:
            app.status.set(tr('gt.delay_none'))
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
        """Вызывается из App.update_output: подписи дорожек и (с задержкой) индикатор проверки."""
        for k, b in self.lane_btns.items():
            try:
                b.configure(text=self._lane_text(k))
            except tk.TclError:
                return
        if self.in_tpl():
            self.app.belt_update()
        self._schedule_check()

    def _schedule_check(self):
        if self._after:
            self.app.root.after_cancel(self._after)
        self._after = self.app.root.after(350, self.run_check)

    def run_check(self):
        self._after = None
        gm, app = self.gm, self.app
        if not self._is_graph():
            self.report = None
            self._set_state('', core.HINT_COLOR)
            return None
        self.report = G.check(app.ff, gm, app.specs, dry=bool(app.ff))
        rep = self.report
        head = rep.summary()
        if rep.errors and self.force_var.get():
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
        if rep is None or rep.can_run(self.force_var.get()):
            return True
        self.app.player.stop()
        self.app.status.set(rep.summary())
        self.app.log('\n'.join(rep.lines()))
        return False

    # ---- режим эксперта -----------------------------------------------------------------
    def toggle_expert(self):
        if not self.in_tpl():
            self.expert_var.set(False)
            return
        self.app.root.after_idle(self.app.refilter)
        if self.expert_var.get():
            self.exp_box.grid(row=4, column=0, sticky='ew', pady=(4, 0))
            self.exp_text.delete('1.0', 'end')
            self.exp_text.insert('1.0', G.build_graph(self.gm) if self._is_graph() else self.app.chain_string())
        else:
            self.exp_box.grid_remove()
            if self.gm.raw is not None:
                self.gm.raw = None
                self.changed(rebuild=True)

    def expert_apply(self):
        text = re.sub(r'\s*\[[^\[\]]+\]\s*$', '', G._norm_graph(self.exp_text.get('1.0', 'end')))
        self.gm.raw = text or None
        self.changed()

    def expert_parse(self):
        app = self.app
        if not app.specs:
            app.log(tr('do_import.1'))
            return
        m, warns, why = G.parse_any(self.exp_text.get('1.0', 'end'), app.specs)
        for w in warns:
            app.log('⚠ ' + w)
        if m is None:
            errs = G.graph_check(self.exp_text.get('1.0', 'end'))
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
        self.expert_var.set(False)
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
        path = filedialog.asksaveasfilename(initialdir=core.TEMPLATES_DIR, defaultextension='.json', initialfile='graph.json',
                                            filetypes=[(tr('gt.file_type'), '*.json'), (tr('open_file.2'), '*.*')])
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(G.model_to_json(self.gm), f, ensure_ascii=False, indent=1)
        except OSError as e:
            self.app.log(tr('gt.file_err') % e)
            return
        self.app.status.set(tr('gt.saved') + path)

    def load_json_file(self):
        path = filedialog.askopenfilename(initialdir=core.TEMPLATES_DIR, filetypes=[(tr('gt.file_type'), '*.json'), (tr('open_file.2'), '*.*')])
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
            self.app.status.set(tr('gt.loaded'))
