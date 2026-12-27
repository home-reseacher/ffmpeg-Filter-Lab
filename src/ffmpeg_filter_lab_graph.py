#!/usr/bin/env python3
"""Графовые шаблоны для ffmpeg Filter Lab (Mid/Side, L/R, параллельная обработка, многополосная): ядро без Tk и Qt.

Обычная цепочка фильтров линейна, а эти режимы — графы с ветвлением. Оператор граф не собирает: топология (asplit, pan,
acrossover, метки, amerge, декодер) создаётся по ФИКСИРОВАННОМУ шаблону, а оператор заполняет только «дорожки» —
обычные линейные списки фильтров (Inst из ffmpeg_filter_lab). Шаблонов конечное число:

    stereo — одна дорожка main: привычная линейная цепочка
    ms     — Mid/Side:   pre → [mid | side] → post                       M = (L+R)/2, S = (L−R)/2
    lr     — L/R раздельно: pre → [left | right] → post
    par    — параллельная обработка: pre → [сухой | wet] с микшем → post (параллельная компрессия и т. п.)
    mb     — многополосная (2–4 полосы, кроссовер Линквица–Райли): pre → [b1 … bn] → post
    msb    — Mid/Side внутри каждой полосы: pre → [b1 mid/side … bn mid/side] → post

Граф годится и для -af (ffplay, ffmpeg), и для -filter_complex: один вход и один выход.

Защита от грубых ошибок: топология не редактируется; в дорожки попадают только фильтры «один вход — один выход»; таблица правил
по фильтрам (validate); структурная проверка строки графа (graph_check); пробный прогон ffmpeg (dry_run); запуск блокируется при
ошибках, но Report.can_run(force=True) разрешает «всё равно попробовать»; режим эксперта — произвольный граф (GraphModel.raw)
с проверками структуры и пробным прогоном, но без правил по фильтрам.

Один источник истины для сборки и разбора — «скелет» шаблона (Template.skeleton): список сегментов графа с вставками
(литералы, дорожки, параметры). По нему строится строка и по нему же распознаётся чужая строка (parse_graph).

Самопроверка на реальном ffmpeg:  python3 ffmpeg_filter_lab_graph.py --selftest [--ffmpeg путь]
"""
import array
import re
import subprocess
import sys

import ffmpeg_filter_lab as core

tr = core.tr

MID_PAN = 'pan=mono|c0=0.5*c0+0.5*c1'
SIDE_PAN = 'pan=mono|c0=0.5*c0-0.5*c1'
MS_DECODE_PAN = 'pan=stereo|c0=c0+c1|c1=c0-c1'
DECODE = 'amerge=inputs=2,' + MS_DECODE_PAN
STEREO_IN = 'aformat=channel_layouts=stereo'      # моно-вход расширяется до стерео; для стерео ничего не меняет

# ---------------------------------------------------------------------------------------------------------
#  Правила для фильтров
# ---------------------------------------------------------------------------------------------------------
# Меняют частоту дискретизации, число каналов или длительность: ветви не сойдутся, поэтому в ветвях запрещены.
FORBIDDEN_IN_BRANCH = {
    'aresample', 'asetrate', 'atempo', 'pan', 'channelmap', 'aformat', 'atrim', 'areverse', 'apad', 'asetnsamples',
    'aloop', 'silenceremove', 'asetpts', 'rubberband', 'channelsplit', 'amerge', 'amix', 'join', 'asplit', 'aselect',
    'adrawgraph', 'aphasemeter', 'showspectrum', 'showwaves', 'acrossover',
}
# Меняют число каналов: в pre ломают разделение (на вход ждётся стерео).
CHANNEL_CHANGERS = {'pan', 'channelmap', 'channelsplit', 'amerge', 'join', 'aformat'}
# Работают только со стерео (в моно-дорожках смысла не имеют).
STEREO_ONLY = {'stereotools', 'extrastereo', 'stereowiden', 'crossfeed', 'earwax', 'haas', 'bs2b', 'sofalizer',
               'headphone', 'surround', 'apulsator'}
# Вносят задержку (lookahead, окна, КИХ): ветви могут разойтись по времени.
LATENCY = {'alimiter', 'loudnorm', 'adelay', 'afftdn', 'arnndn', 'anlmdn', 'afir', 'firequalizer', 'compand',
           'dynaudnorm', 'speechnorm', 'deesser', 'adeclick', 'adeclip'}

ORDERS = ('2nd', '4th', '6th', '8th', '10th', '12th', '14th', '16th', '18th', '20th')
SPLIT_DEFAULTS = {2: [1000.0], 3: [200.0, 2000.0], 4: [120.0, 800.0, 5000.0]}
SPLIT_MIN, SPLIT_MAX = 20.0, 20000.0
FIXED_LANES = ('main', 'pre', 'post', 'mid', 'side', 'left', 'right', 'wet')


def _num(v):
    return '%g' % v


def _delay(ms):
    return 'adelay=delays=%g:all=1' % ms


def lane_label(key):
    """Подпись дорожки для интерфейса: «Mid», «Полоса 2», «Полоса 3 · Side» и т. п."""
    m = re.fullmatch(r'b(\d+)(?:_(mid|side))?', key)
    if m:
        if m.group(2):
            return tr('ms.lane.band_' + m.group(2)) % int(m.group(1))
        return tr('ms.lane.band') % int(m.group(1))
    return tr('ms.lane.' + key)


# ---------------------------------------------------------------------------------------------------------
#  Скелет графа: сегменты со вставками
# ---------------------------------------------------------------------------------------------------------
# Сегмент: (входные метки, части, выходные метки). Часть:
#   ('lit', 'текст')                      — фиксированный фильтр
#   ('chain', ключ, 'текст')              — дорожка (любое число фильтров; пусто — ничего)
#   ('par', имя, 'текст', 'регулярка')    — параметр шаблона (регулярка с именованными группами для разбора)
def _relabel(segs):
    """Метки по порядку первого появления -> x1, x2, …"""
    mp = {}

    def lab(n):
        if n not in mp:
            mp[n] = 'x%d' % (len(mp) + 1)
        return mp[n]
    return [([lab(i) for i in ins], parts, [lab(o) for o in outs]) for ins, parts, outs in segs]


def _seg_text(seg):
    ins, parts, outs = seg
    body = ','.join(p[2] if p[0] in ('chain', 'par') else p[1] for p in parts if (p[2] if p[0] in ('chain', 'par') else p[1]))
    return ''.join('[%s]' % i for i in ins) + (body or 'anull') + ''.join('[%s]' % o for o in outs)


def skeleton_text(segs):
    return ';'.join(_seg_text(s) for s in _relabel(segs))


def _match_seg(skel, ins, body, outs):
    """Один сегмент скелета против сегмента текста -> (словарь дорожек {ключ: 'текст'}, словарь параметров) или None."""
    sins, parts, souts = skel
    if sins != ins or souts != outs:
        return None
    toks = [t.strip() for t in core.split_top(body, ',') if t.strip()]
    if toks == ['anull']:
        toks = []
    ci = [i for i, p in enumerate(parts) if p[0] == 'chain']
    if len(ci) > 1:
        return None
    lead = parts[:ci[0]] if ci else parts
    trail = parts[ci[0] + 1:] if ci else []
    if len(toks) < len(lead) + len(trail):
        return None
    chains, params = {}, {}

    def one(part, tok):
        if part[0] == 'lit':
            return re.sub(r'\s+', '', tok) == re.sub(r'\s+', '', part[1])
        m = re.fullmatch(part[3], tok)
        if not m:
            return False
        params.update(m.groupdict())
        return True
    for p, tok in zip(lead, toks):
        if not one(p, tok):
            return None
    tail_toks = toks[len(toks) - len(trail):] if trail else []
    for p, tok in zip(trail, tail_toks):
        if not one(p, tok):
            return None
    if ci:
        chains[parts[ci[0]][1]] = ','.join(toks[len(lead):len(toks) - len(trail)])
    return chains, params


def _split_seg(seg):
    """'[a][b]f1,f2[c]' -> (['a', 'b'], 'f1,f2', ['c'])."""
    seg = seg.strip()
    lab = r'\[[^\[\]]+\]'
    m_in = re.match(r'^((?:\s*%s)*)' % lab, seg)
    ins = re.findall(r'\[([^\[\]]+)\]', m_in.group(1))
    rest = seg[m_in.end():]
    m_out = re.search(r'((?:%s\s*)*)$' % lab, rest)
    outs = re.findall(r'\[([^\[\]]+)\]', m_out.group(1))
    return ins, rest[:m_out.start()].strip(), outs


def _norm_graph(text):
    t = re.sub(r'\s*[\r\n]+\s*', '', (text or '').strip())
    t = re.sub(r'^-(?:filter_complex|lavfi|af|filter:a)\s+', '', t)
    if len(t) >= 2 and t[0] == t[-1] and t[0] in '"\'':
        t = t[1:-1]
    return t.strip()


def match_skeleton(skel, text):
    """Строка графа против скелета -> (дорожки {ключ: текст}, параметры) или None. Метки сравниваются после канонизации."""
    t = re.sub(r'\s*\[[^\[\]]+\]\s*$', '', _norm_graph(text)) if _norm_graph(text).endswith(']') else _norm_graph(text)
    raw = [_split_seg(s) for s in core.split_top(t, ';') if s.strip()]
    skel = _relabel(skel)
    if len(raw) != len(skel):
        return None
    if raw and not raw[0][0] and not _nospace(raw[0][1]).startswith(STEREO_IN):
        raw[0] = (raw[0][0], STEREO_IN + ',' + raw[0][1], raw[0][2])     # ручная запись без aformat: считаем, что он есть
    mp, canon = {}, []
    for ins, body, outs in raw:
        def lab(n):
            if n not in mp:
                mp[n] = 'x%d' % (len(mp) + 1)
            return mp[n]
        canon.append(([lab(i) for i in ins], body, [lab(o) for o in outs]))
    chains, params = {}, {}
    for sk, (ins, body, outs) in zip(skel, canon):
        r = _match_seg(sk, ins, body, outs)
        if r is None:
            return None
        chains.update(r[0])
        params.update(r[1])
    return chains, params


# ---------------------------------------------------------------------------------------------------------
#  Модель
# ---------------------------------------------------------------------------------------------------------
class GraphModel:
    """Дорожки и параметры выбранного шаблона. lanes: ключ -> список Inst. raw — готовая строка графа (режим эксперта)."""

    def __init__(self, template='ms'):
        if template not in TEMPLATES:
            raise ValueError(template)
        self.template = template
        self.params = dict(TEMPLATES[template].defaults())
        self.lanes = {}
        self.solo = None             # часть, которую слушаем отдельно (см. Template.solo_parts)
        self.bypass = set()          # ключи дорожек, фильтры которых временно не применяются
        self.delay_ms = {}           # компенсация задержки по «листьям» (см. Template.leaves), мс
        self.raw = None              # строка графа в режиме эксперта
        self.sync_lanes()

    # ---- совместимость с первой версией модуля (Mid/Side) ----
    @property
    def mode(self):
        return self.template

    @property
    def width_db(self):
        return float(self.params.get('width_db', 0.0))

    @width_db.setter
    def width_db(self, v):
        self.params['width_db'] = float(v)

    @property
    def tpl(self):
        return TEMPLATES[self.template]

    def lane_specs(self):
        """[(ключ, 'stereo'|'mono'), …] в порядке показа."""
        return self.tpl.lane_specs(self)

    def lane_keys(self):
        return [k for k, _ in self.lane_specs()]

    def lane_kind(self, key):
        return dict(self.lane_specs()).get(key, 'stereo')

    def sync_lanes(self):
        """Подгоняет словарь дорожек под шаблон и параметры (число полос и т. п.); существующие цепочки сохраняются."""
        keys = self.lane_keys()
        self.lanes = {k: self.lanes.get(k, []) for k in keys}
        self.bypass &= set(keys)
        self.delay_ms = {k: v for k, v in self.delay_ms.items() if k in self.tpl.leaves(self)}
        if self.solo not in self.tpl.solo_parts(self):
            self.solo = None

    def set_template(self, template):
        """Смена шаблона: стерео-цепочка переносится в pre (и обратно в main); остальные дорожки сбрасываются."""
        if template == self.template:
            return
        old = self.lanes
        self.template = template
        self.params = dict(TEMPLATES[template].defaults())
        self.lanes = {}
        self.solo, self.bypass, self.delay_ms, self.raw = None, set(), {}, None
        self.sync_lanes()
        if template == 'stereo':
            self.lanes['main'] = list(old.get('main', [])) + list(old.get('pre', [])) + list(old.get('post', []))
        else:
            self.lanes['pre'] = list(old.get('pre', [])) + list(old.get('main', []))
            self.lanes['post'] = list(old.get('post', []))

    set_mode = set_template

    def set_bands(self, n):
        """Число полос (2–4) для mb/msb: границы по умолчанию, лишние дорожки отбрасываются."""
        if self.template not in ('mb', 'msb') or n not in SPLIT_DEFAULTS:
            raise ValueError(n)
        self.params['split'] = list(SPLIT_DEFAULTS[n])
        self.params['gains'] = (list(self.params['gains']) + [0.0] * 4)[:n]
        self.params['widths'] = (list(self.params['widths']) + [0.0] * 4)[:n]
        self.sync_lanes()

    @property
    def bands(self):
        return len(self.params.get('split', [])) + 1

    def insts(self, key):
        return [i for i in self.lanes.get(key, []) if i.enabled and key not in self.bypass]


MsModel = GraphModel


def _chain(model, key, head=(), tail=()):
    """Текст дорожки: задержка (компенсация) + фильтры оператора + оформление (ширина, усиление, глушение)."""
    parts = list(head)
    s = core.chain_string(model.insts(key))
    if s:
        parts.append(s)
    parts += list(tail)
    return ','.join(parts)


def _leaf_delay(model, key):
    return [_delay(model.delay_ms[key])] if model.delay_ms.get(key) else []


def _muted(model, part_key):
    """Глушить ли часть part_key при соло другой части."""
    return model.solo is not None and model.solo != part_key


def _pre(model):
    return core.chain_string(model.insts('pre'))


def _post(model):
    return core.chain_string(model.insts('post'))


# ---------------------------------------------------------------------------------------------------------
#  Шаблоны
# ---------------------------------------------------------------------------------------------------------
class Template:
    key = ''

    def defaults(self):
        return {}

    def lane_specs(self, m):
        raise NotImplementedError

    def leaves(self, m):
        """Ветви, которые сводятся вместе (их задержки должны совпадать)."""
        return []

    def solo_parts(self, m):
        return [None]

    def skeleton(self, m):
        raise NotImplementedError

    def read(self, chains, params, specs, m):
        """Разбор: дополняет модель m тем, что не лежит в дорожках (параметры, задержки). False — не удалось."""
        return True

    def check_params(self, m):
        return []

    def candidates(self, text):
        """Модели-заготовки, под которые стоит попробовать скелет при разборе чужой строки."""
        return [GraphModel(self.key)]


class StereoT(Template):
    key = 'stereo'

    def lane_specs(self, m):
        return [('main', 'stereo')]


class MidSideT(Template):
    key = 'ms'

    def defaults(self):
        return {'width_db': 0.0}

    def lane_specs(self, m):
        return [('pre', 'stereo'), ('mid', 'mono'), ('side', 'mono'), ('post', 'stereo')]

    def leaves(self, m):
        return ['mid', 'side']

    def solo_parts(self, m):
        return [None, 'mid', 'side']

    def skeleton(self, m):
        mid_tail, side_tail = [], []
        if m.width_db:
            side_tail.append('volume=%sdB' % _num(m.width_db))
        if _muted(m, 'mid'):
            mid_tail.append('volume=0')
        if _muted(m, 'side'):
            side_tail.append('volume=0')
        return [([], [('lit', STEREO_IN), ('chain', 'pre', _pre(m)), ('lit', 'asplit=2')], ['l', 'r']),
                (['l'], [('lit', MID_PAN)], ['m']),
                (['r'], [('lit', SIDE_PAN)], ['s']),
                (['m'], [('chain', 'mid', _chain(m, 'mid', _leaf_delay(m, 'mid'), mid_tail))], ['m2']),
                (['s'], [('chain', 'side', _chain(m, 'side', _leaf_delay(m, 'side'), side_tail))], ['s2']),
                (['m2', 's2'], [('lit', 'amerge=inputs=2'), ('lit', MS_DECODE_PAN), ('chain', 'post', _post(m))], [])]


class LeftRightT(Template):
    key = 'lr'

    def lane_specs(self, m):
        return [('pre', 'stereo'), ('left', 'mono'), ('right', 'mono'), ('post', 'stereo')]

    def leaves(self, m):
        return ['left', 'right']

    def solo_parts(self, m):
        return [None, 'left', 'right']

    def skeleton(self, m):
        lt = ['volume=0'] if _muted(m, 'left') else []
        rt = ['volume=0'] if _muted(m, 'right') else []
        return [([], [('lit', STEREO_IN), ('chain', 'pre', _pre(m)), ('lit', 'asplit=2')], ['a', 'b']),
                (['a'], [('lit', 'pan=mono|c0=c0')], ['c']),
                (['b'], [('lit', 'pan=mono|c0=c1')], ['d']),
                (['c'], [('chain', 'left', _chain(m, 'left', _leaf_delay(m, 'left'), lt))], ['e']),
                (['d'], [('chain', 'right', _chain(m, 'right', _leaf_delay(m, 'right'), rt))], ['f']),
                (['e', 'f'], [('lit', 'amerge=inputs=2'), ('lit', 'pan=stereo|c0=c0|c1=c1'), ('chain', 'post', _post(m))], [])]


class ParallelT(Template):
    """Параллельная обработка: сухой сигнал и обработанная копия (wet) складываются; mix — доля wet в процентах."""
    key = 'par'
    GAIN = r'volume=(?P<%s>[-+0-9.eE]+)'

    def defaults(self):
        return {'mix': 50.0}

    def lane_specs(self, m):
        return [('pre', 'stereo'), ('wet', 'stereo'), ('post', 'stereo')]

    def leaves(self, m):
        return ['wet', 'dry']              # dry — неявная ветвь (сухой сигнал), в дорожках её нет

    def solo_parts(self, m):
        return [None, 'dry', 'wet']

    def skeleton(self, m):
        w = min(1.0, max(0.0, float(m.params['mix']) / 100.0))
        gw, gd = (0.0 if _muted(m, 'wet') else w), (0.0 if _muted(m, 'dry') else 1.0 - w)
        return [([], [('lit', STEREO_IN), ('chain', 'pre', _pre(m)), ('lit', 'asplit=2')], ['a', 'b']),
                (['a'], [('chain', '_dry', ','.join(_leaf_delay(m, 'dry'))), ('par', 'dry', 'volume=%s' % _num(gd), self.GAIN % 'dry')], ['c']),
                (['b'], [('chain', 'wet', _chain(m, 'wet', _leaf_delay(m, 'wet'))), ('par', 'wetg', 'volume=%s' % _num(gw), self.GAIN % 'wetg')], ['d']),
                (['c', 'd'], [('lit', 'amerge=inputs=2'), ('lit', 'pan=stereo|c0=c0+c2|c1=c1+c3'), ('chain', 'post', _post(m))], [])]

    def read(self, chains, params, specs, m):
        try:
            gw, gd = float(params['wetg']), float(params['dry'])
        except (KeyError, ValueError):
            return False
        if abs(gw + gd - 1.0) > 1e-6:      # соло или нестандартные коэффициенты: безопаснее как граф эксперта
            return False
        m.params['mix'] = round(gw * 100.0, 4)
        extra = [t for t in core.split_top(chains.get('_dry', ''), ',') if t.strip()]
        if extra:
            mt = re.fullmatch(r'adelay=delays=([\d.]+):all=1', extra[0].strip())
            if len(extra) != 1 or not mt:
                return False
            m.delay_ms['dry'] = float(mt.group(1))
        return True

    def check_params(self, m):
        out = []
        if not 0.0 <= float(m.params['mix']) <= 100.0:
            out.append(Issue('error', 'mix', tr('ms.issue.mix')))
        return out


class MultibandT(Template):
    key = 'mb'
    XO = r'acrossover=split=(?P<split>[0-9.]+(?: [0-9.]+)*):order=(?P<order>\d+th|2nd)'

    def defaults(self):
        return {'split': list(SPLIT_DEFAULTS[3]), 'order': '4th', 'gains': [0.0] * 3, 'widths': [0.0] * 3}

    def lane_specs(self, m):
        n = m.bands
        return [('pre', 'stereo')] + [('b%d' % k, 'stereo') for k in range(1, n + 1)] + [('post', 'stereo')]

    def leaves(self, m):
        return ['b%d' % k for k in range(1, m.bands + 1)]

    def solo_parts(self, m):
        return [None] + self.leaves(m)

    def xo_text(self, m):
        return 'acrossover=split=%s:order=%s' % (' '.join(_num(f) for f in m.params['split']), m.params['order'])

    def band_tail(self, m, k):
        g = m.params['gains'][k - 1] if k - 1 < len(m.params['gains']) else 0.0
        t = ['volume=%sdB' % _num(g)] if g else []
        if _muted(m, 'b%d' % k):
            t.append('volume=0')
        return t

    def skeleton(self, m):
        n = m.bands
        segs = [([], [('lit', STEREO_IN), ('chain', 'pre', _pre(m)), ('par', 'xo', self.xo_text(m), self.XO)], ['i%d' % k for k in range(1, n + 1)])]
        for k in range(1, n + 1):
            key = 'b%d' % k
            segs.append((['i%d' % k], [('chain', key, _chain(m, key, _leaf_delay(m, key), self.band_tail(m, k)))], ['o%d' % k]))
        pan = 'pan=stereo|c0=%s|c1=%s' % ('+'.join('c%d' % (2 * k) for k in range(n)), '+'.join('c%d' % (2 * k + 1) for k in range(n)))
        segs.append((['o%d' % k for k in range(1, n + 1)], [('lit', 'amerge=inputs=%d' % n), ('lit', pan), ('chain', 'post', _post(m))], []))
        return segs

    def read(self, chains, params, specs, m):
        try:
            m.params['split'] = [float(x) for x in params['split'].split()]
            m.params['order'] = params['order']
        except (KeyError, ValueError):
            return False
        m.params['gains'] = [0.0] * m.bands
        m.params['widths'] = [0.0] * m.bands
        return True

    def check_params(self, m):
        out, sp = [], m.params['split']
        if not 1 <= len(sp) <= 3:
            out.append(Issue('error', 'bands', tr('ms.issue.bands')))
        if m.params['order'] not in ORDERS:
            out.append(Issue('error', 'order', tr('ms.issue.order') % m.params['order']))
        if any(not SPLIT_MIN <= f <= SPLIT_MAX for f in sp) or any(b <= a for a, b in zip(sp, sp[1:])):
            out.append(Issue('error', 'split', tr('ms.issue.split') % (_num(SPLIT_MIN), _num(SPLIT_MAX))))
        return out

    def candidates(self, text):
        out = []
        for n in (2, 3, 4):
            m = GraphModel(self.key)
            m.set_bands(n)
            out.append(m)
        return out


class MidSideBandT(MultibandT):
    """Mid/Side внутри каждой полосы: ширина (усиление Side) и обработка Mid/Side настраиваются по полосам."""
    key = 'msb'

    def lane_specs(self, m):
        out = [('pre', 'stereo')]
        for k in range(1, m.bands + 1):
            out += [('b%d_mid' % k, 'mono'), ('b%d_side' % k, 'mono')]
        return out + [('post', 'stereo')]

    def leaves(self, m):
        return ['b%d_%s' % (k, s) for k in range(1, m.bands + 1) for s in ('mid', 'side')]

    def solo_parts(self, m):
        return [None] + ['b%d' % k for k in range(1, m.bands + 1)]

    def skeleton(self, m):
        n = m.bands
        segs = [([], [('lit', STEREO_IN), ('chain', 'pre', _pre(m)), ('par', 'xo', self.xo_text(m), self.XO)], ['i%d' % k for k in range(1, n + 1)])]
        for k in range(1, n + 1):
            wd = m.params['widths'][k - 1] if k - 1 < len(m.params['widths']) else 0.0
            mk, sk = 'b%d_mid' % k, 'b%d_side' % k
            segs += [(['i%d' % k], [('lit', 'asplit=2')], ['p%d' % k, 'q%d' % k]),
                     (['p%d' % k], [('lit', MID_PAN)], ['r%d' % k]),
                     (['q%d' % k], [('lit', SIDE_PAN)], ['t%d' % k]),
                     (['r%d' % k], [('chain', mk, _chain(m, mk, _leaf_delay(m, mk)))], ['u%d' % k]),
                     (['t%d' % k], [('chain', sk, _chain(m, sk, _leaf_delay(m, sk), ['volume=%sdB' % _num(wd)] if wd else []))], ['v%d' % k]),
                     (['u%d' % k, 'v%d' % k], [('lit', 'amerge=inputs=2'), ('lit', MS_DECODE_PAN), ('chain', '_out%d' % k, ','.join(self.band_tail(m, k)))],
                      ['o%d' % k])]
        pan = 'pan=stereo|c0=%s|c1=%s' % ('+'.join('c%d' % (2 * k) for k in range(n)), '+'.join('c%d' % (2 * k + 1) for k in range(n)))
        segs.append((['o%d' % k for k in range(1, n + 1)], [('lit', 'amerge=inputs=%d' % n), ('lit', pan), ('chain', 'post', _post(m))], []))
        return segs

    def read(self, chains, params, specs, m):
        if not MultibandT.read(self, chains, params, specs, m):
            return False
        for k in range(1, m.bands + 1):
            toks = [t.strip() for t in core.split_top(chains.get('_out%d' % k, ''), ',') if t.strip()]
            if not toks:
                continue
            mt = re.fullmatch(r'volume=([-+0-9.eE]+)dB', toks[0])
            if len(toks) != 1 or not mt:
                return False
            m.params['gains'][k - 1] = float(mt.group(1))
        return True


TEMPLATES = {t.key: t for t in (StereoT(), MidSideT(), LeftRightT(), ParallelT(), MultibandT(), MidSideBandT())}
TEMPLATE_ORDER = ('stereo', 'ms', 'lr', 'par', 'mb', 'msb')
MODES = TEMPLATE_ORDER


def template_label(key):
    return tr('ms.tpl.' + key)


# ---------------------------------------------------------------------------------------------------------
#  Сборка графа
# ---------------------------------------------------------------------------------------------------------
def build_graph(model, full=False):
    """Строка графа для -af / -filter_complex. 'stereo' — обычная цепочка (пустая — пустая строка)."""
    if model.raw is not None:
        return model.raw
    if model.template == 'stereo':
        return core.chain_string(model.insts('main'), full)
    return skeleton_text(model.tpl.skeleton(model))


def command_line(ff, infile, outfile, model, codec='pcm_s24le'):
    """Команда ffmpeg с -filter_complex: метка [out] и -map."""
    g = build_graph(model) or 'anull'
    return [ff, '-y', '-hide_banner', '-i', infile, '-filter_complex', g + '[out]', '-map', '[out]', '-c:a', codec, outfile]


# ---------------------------------------------------------------------------------------------------------
#  Структурная проверка и разбор
# ---------------------------------------------------------------------------------------------------------
def graph_check(text):
    """Структурная проверка строки графа -> список сообщений об ошибках (пустой, если всё в порядке)."""
    t = _norm_graph(text)
    if not t:
        return [tr('ms.struct.empty')]
    errs, produced, consumed = [], {}, {}
    segs = [s for s in core.split_top(t, ';') if s.strip()]
    open_in = open_out = 0
    for n, seg in enumerate(segs):
        ins, body, outs = _split_seg(seg)
        if not body:
            errs.append(tr('ms.struct.empty_seg') % (n + 1))
        if not ins:
            open_in += 1
            if n != 0:
                errs.append(tr('ms.struct.open_in') % (n + 1))
        if not outs:
            open_out += 1
            if n != len(segs) - 1:
                errs.append(tr('ms.struct.open_out') % (n + 1))
        for lb in ins:
            consumed[lb] = consumed.get(lb, 0) + 1
        for lb in outs:
            produced[lb] = produced.get(lb, 0) + 1
    for lb, k in produced.items():
        if k > 1:
            errs.append(tr('ms.struct.dup_out') % lb)
        if lb not in consumed:
            errs.append(tr('ms.struct.unconnected_out') % lb)
    for lb, k in consumed.items():
        if lb not in produced:
            errs.append(tr('ms.struct.undefined_in') % lb)
        elif k > 1:
            errs.append(tr('ms.struct.dup_in') % lb)
    if open_in > 1:
        errs.append(tr('ms.struct.many_in'))
    if open_out == 0:
        errs.append(tr('ms.struct.no_out'))
    elif open_out > 1:
        errs.append(tr('ms.struct.many_out'))
    return errs


def _nospace(s):
    return re.sub(r'\s+', '', s)


def _chain_insts(body, specs, keep_anull=False):
    """Тело сегмента -> (список Inst, предупреждения); пустое тело и anull дают пустую дорожку
    (keep_anull — в записи «по дорожкам» явно написанный anull остаётся фильтром дорожки)."""
    body = ','.join(f for f in (x.strip() for x in core.split_top(body, ',')) if f and (keep_anull or f != 'anull'))
    if not body:
        return [], []
    return core.parse_chain(body, specs)


def _pn(s):
    """Сравнение pan/фильтров без пробелов и с «.5» = «0.5»."""
    return re.sub(r'(?<![\d.])\.(\d)', r'0.\1', _nospace(s)).lower()


# параметры «расщепителей»: что стоит на входе дорожек и как собирается обратно
_SPLIT_CFG = {
    'ms': {'src': (MID_PAN, SIDE_PAN), 'decode': MS_DECODE_PAN, 'lanes': ('mid', 'side'), 'strict_decode': True},
    'lr': {'src': ('pan=mono|c0=c0', 'pan=mono|c0=c1'), 'decode': 'pan=stereo|c0=c0|c1=c1', 'lanes': ('left', 'right'),
           'strict_decode': False},
}


def _parse_split_tolerant(t, specs, key):
    """Mid/Side или Left/Right в произвольной записи (метки и порядок сегментов любые, пустая дорожка может отсутствовать;
    для L/R допустимы channelsplit на входе и amerge без pan на выходе)."""
    cfg = _SPLIT_CFG[key]
    t = re.sub(r'\s*\[[^\[\]]+\]\s*$', '', t)
    segs = [_split_seg(s) for s in core.split_top(t, ';') if s.strip()]
    used = set()
    head = next((i for i, s in enumerate(segs) if not s[0]), None)
    if head is None:
        return None
    ins, body, outs = segs[head]
    fl = [f.strip() for f in core.split_top(body, ',') if f.strip()]
    if len(outs) != 2 or not fl:
        return None
    last = _pn(fl[-1])
    via_channelsplit = key == 'lr' and last.startswith('channelsplit')
    if not via_channelsplit and last not in ('asplit=2', 'asplit'):
        return None
    pre_filters = [f for f in fl[:-1] if _nospace(f) != STEREO_IN]
    used.add(head)
    if via_channelsplit:                       # дорожки уже одноканальные: pan не нужен
        a_src, a_out0 = outs[0], outs[0]
        src_of = {cfg['lanes'][0]: outs[0], cfg['lanes'][1]: outs[1]}
        head_of = dict(src_of)
    else:
        found = {}
        for i, (sin, sbody, sout) in enumerate(segs):
            if i in used or len(sin) != 1 or sin[0] not in outs or len(sout) != 1:
                continue
            for lane, pan in zip(cfg['lanes'], cfg['src']):
                if _pn(sbody) == _pn(pan) and lane not in found:
                    found[lane] = (sin[0], sout[0])
                    used.add(i)
                    break
        if len(found) != 2 or found[cfg['lanes'][0]][0] == found[cfg['lanes'][1]][0]:
            return None
        head_of = {lane: found[lane][1] for lane in cfg['lanes']}
    lanes = {}
    for lane in cfg['lanes']:
        out = head_of[lane]
        lanes[lane] = ('', out)
        for i, (sin, sbody, sout) in enumerate(segs):
            if i not in used and len(sin) == 1 and sin[0] == out and len(sout) == 1:
                lanes[lane] = (sbody, sout[0])
                used.add(i)
                break
    ends = [lanes[l][1] for l in cfg['lanes']]
    tail = next((i for i, s in enumerate(segs) if i not in used and s[0] == ends), None)
    if tail is None:
        return None
    tbody = [f.strip() for f in core.split_top(segs[tail][1], ',') if f.strip()]
    if len(tbody) < 1 or _pn(tbody[0]) != 'amerge=inputs=2' or segs[tail][2]:
        return None
    if len(tbody) >= 2 and _pn(tbody[1]) == _pn(cfg['decode']):
        post = tbody[2:]
    elif cfg['strict_decode']:
        return None
    else:
        post = tbody[1:]
    used.add(tail)
    if len(used) != len(segs):
        return None
    model, warns = GraphModel(key), []
    parts = [('pre', ','.join(pre_filters)), (cfg['lanes'][0], lanes[cfg['lanes'][0]][0]),
             (cfg['lanes'][1], lanes[cfg['lanes'][1]][0]), ('post', ','.join(post))]
    for lk, body in parts:
        insts, w = _chain_insts(body, specs)
        model.lanes[lk] = insts
        warns += w
    return model, warns


def _parse_ms_tolerant(t, specs):
    return _parse_split_tolerant(t, specs, 'ms')


# ---------------------------------------------------------------------------------------------------------
#  Запись «по дорожкам»: [mid]…[mid_out];[side]…[side_out] — метки названы по дорожкам шаблона
# ---------------------------------------------------------------------------------------------------------
_STEM_ALIAS = {'mid': 'mid', 'm': 'mid', 'side': 'side', 's': 'side', 'left': 'left', 'l': 'left', 'right': 'right', 'r': 'right',
               'wet': 'wet', 'pre': 'pre', 'post': 'post', 'low': 'low', 'lo': 'low', 'lows': 'low', 'high': 'high', 'hi': 'high',
               'highs': 'high', 'dry': 'dry'}


def _lane_stem(label):
    """Метка -> ('mid',) | ('b', номер, None|'mid'|'side') | None. Суффиксы in/out/цифры отбрасываются (mid_out, side2)."""
    s = re.sub(r'[\s\-]+', '_', label.strip().lower())
    m = re.fullmatch(r'(?:b|band|bd)_?(\d)(?:_?(mid|side|m|s))?(?:_?(?:in|out|input|output))?', s)
    if m:
        return ('b', int(m.group(1)), {'m': 'mid', 's': 'side'}.get(m.group(2), m.group(2)))
    s2 = re.sub(r'_?(?:in|out|input|output)\d*$', '', s)
    for cand in (s2, re.sub(r'_?\d+$', '', s2)):
        if cand in _STEM_ALIAS:
            return (_STEM_ALIAS[cand],)
    return None


def _lane_template(keys):
    """Набор названных дорожек -> (ключ шаблона, число полос, {имя из строки: ключ дорожки модели}) или None."""
    names = {k[0] for k in keys if k[0] != 'b'}
    bands = sorted({k[1] for k in keys if k[0] == 'b'})
    core_names = names - {'pre', 'post'}
    mp = {('pre',): 'pre', ('post',): 'post'}
    if bands:
        if core_names or max(bands) > 4 or min(bands) < 1:
            return None
        n = max(2, max(bands))
        msb = any(k[0] == 'b' and k[2] for k in keys)
        if msb and not all(k[2] for k in keys if k[0] == 'b'):
            return None
        for k in keys:
            if k[0] == 'b':
                mp[k] = 'b%d_%s' % (k[1], k[2]) if msb else 'b%d' % k[1]
        return ('msb' if msb else 'mb'), n, mp
    if core_names & {'low', 'high'}:
        if core_names - {'low', 'mid', 'high'}:
            return None
        n = 3 if 'mid' in core_names else 2
        mp.update({('low',): 'b1', ('mid',): 'b2', ('high',): 'b3' if n == 3 else 'b2'})
        return 'mb', n, mp
    if core_names & {'left', 'right'} and not core_names - {'left', 'right'}:
        mp.update({('left',): 'left', ('right',): 'right'})
        return 'lr', 0, mp
    if core_names == {'wet'}:
        mp[('wet',)] = 'wet'
        return 'par', 0, mp
    if core_names and not core_names - {'mid', 'side'}:
        mp.update({('mid',): 'mid', ('side',): 'side'})
        return 'ms', 0, mp
    return None


def _parse_lane_form(t, specs):
    """Строка, где у каждого сегмента метки названы по дорожкам ([mid]…[mid_out];[side]…[side_out]) -> (GraphModel, предупреждения) | None.
    Шаблон определяется по названиям; цепочка дорожки может состоять из нескольких сегментов подряд."""
    segs = [_split_seg(s) for s in core.split_top(t, ';') if s.strip()]
    if not segs:
        return None
    order, bodies, used = [], {}, set()
    for i, (ins, body, outs) in enumerate(segs):
        st = next((x for x in map(_lane_stem, ins) if x), None) or next((x for x in map(_lane_stem, outs) if x), None)
        if st is None or st[0] == 'dry':
            continue
        used.add(i)
        if st not in bodies:
            order.append(st)
            bodies[st] = []
        bodies[st].append(body)
        cur = outs
        while len(cur) == 1:                     # продолжение той же дорожки через промежуточную метку
            j = next((k for k, (a, b, c) in enumerate(segs) if k not in used and a == [cur[0]]
                      and not any(map(_lane_stem, a + c))), None)
            if j is None:
                break
            used.add(j)
            bodies[st].append(segs[j][1])
            cur = segs[j][2]
    if not bodies or len(used) != len(segs):
        return None
    found = _lane_template(set(bodies))
    if found is None:
        return None
    key, n, mp = found
    model = GraphModel(key)
    if key in ('mb', 'msb'):
        model.set_bands(n)
    warns = []
    if key in ('mb', 'msb'):
        warns.append(tr('ms.parse.default_split'))
    for st, parts in bodies.items():
        lk = mp.get(st)
        if lk is None or lk not in model.lanes:
            return None
        body = ','.join(f for f in (x.strip() for p in parts for x in core.split_top(p, ',')) if f)
        insts, w = _chain_insts(body, specs, True)
        model.lanes[lk] = model.lanes[lk] + insts
        warns += w
    return model, warns


def parse_any(text, specs):
    """Что бы ни вставил пользователь -> (GraphModel | None, предупреждения, причина). Порядок: полная запись шаблонов программы
    (включая Mid/Side и L/R в вольной записи), затем запись «по дорожкам» с метками mid/side/left/right/wet/low/high/b1…
    Линейная цепочка даёт модель 'stereo'."""
    t = _norm_graph(text)
    if ';' not in t and not re.search(r'\[[^\[\]]+\]', t):
        return parse_graph(text, specs)
    m, warns, why = parse_graph(text, specs) if ';' in t else (None, [], tr('ms.parse.foreign'))
    if m is not None:
        return m, warns, ''
    r = _parse_lane_form(t, specs)
    if r is not None:
        return r[0], r[1], ''
    return None, [], tr('ms.parse.lane_hint')


def parse_graph(text, specs):
    """Строка графа (в том числе записанная вручную, с -filter_complex и меткой на выходе) -> (GraphModel | None, предупреждения, причина).
    Узнаются шаблоны программы. Иначе model = None, reason — «незнакомая топология»; строку можно проиграть в режиме эксперта
    (GraphModel.raw), но нельзя править по дорожкам."""
    t = _norm_graph(text)
    foreign = tr('ms.parse.foreign')
    if not t:
        return None, [], tr('ms.struct.empty')
    if ';' not in t:                           # линейная цепочка
        insts, warns = core.parse_chain(t, specs)
        m = GraphModel('stereo')
        m.lanes['main'] = insts
        return m, warns, ''
    for tkey in ('ms', 'lr'):
        r = _parse_split_tolerant(t, specs, tkey)
        if r is not None:
            return r[0], r[1], ''
    for key in ('lr', 'par', 'mb', 'msb'):
        tpl = TEMPLATES[key]
        for cand in tpl.candidates(t):
            m = cand
            got = match_skeleton(tpl.skeleton(m), t)
            if got is None:
                continue
            chains, params = got
            # число полос и параметры берём из самой строки: пробуем разобрать и пересобрать
            if not tpl.read(chains, params, specs, m):
                continue
            m.sync_lanes()
            if key in ('mb', 'msb') and (len(m.params['split']) + 1) != m.bands:
                continue
            warns = []
            for lk, body in chains.items():
                if lk.startswith('_'):
                    continue
                insts, w = _chain_insts(body, specs)
                m.lanes[lk] = insts
                warns += w
            if _nospace(build_graph(m)) != _nospace(re.sub(r'\s*\[[^\[\]]+\]\s*$', '', t) if t.endswith(']') else t) and \
                    skeleton_text(tpl.skeleton(m)) != skeleton_text(tpl.skeleton(m)):
                continue
            return m, warns, ''
    return None, [], foreign


# ---------------------------------------------------------------------------------------------------------
#  Правила
# ---------------------------------------------------------------------------------------------------------
class Issue:
    def __init__(self, level, code, text, lane=None, filt=None):
        self.level, self.code, self.text, self.lane, self.filt = level, code, text, lane, filt

    def __repr__(self):
        return 'Issue(%s, %s, %r)' % (self.level, self.code, self.text)


def classify(spec, lane, kind='stereo'):
    """Правила для одного фильтра в дорожке (kind — 'stereo' или 'mono') -> список Issue (пусто, если всё в порядке)."""
    out, name = [], spec.name
    lane_name = lane_label(lane)
    branch = lane not in ('pre', 'post', 'main')
    if spec.n_in != 1 or spec.n_out != 1:
        out.append(Issue('error', 'pads', tr('ms.issue.pads') % (name, lane_name), lane, name))
    if branch:
        if name in FORBIDDEN_IN_BRANCH:
            out.append(Issue('error', 'forbidden', tr('ms.issue.forbidden') % (name, lane_name), lane, name))
        if name in STEREO_ONLY and kind == 'mono':
            out.append(Issue('error', 'stereo_only', tr('ms.issue.stereo_only') % (name, lane_name), lane, name))
        if name in LATENCY:
            out.append(Issue('warn', 'latency', tr('ms.issue.latency') % name, lane, name))
        if spec.ladspa or spec.lv2:
            out.append(Issue('warn', 'plugin', tr('ms.issue.plugin') % (name, lane_name), lane, name))
    elif lane == 'pre' and name in CHANNEL_CHANGERS:
        out.append(Issue('error', 'channels', tr('ms.issue.channels') % (name, lane_name), lane, name))
    return out


def validate(model, specs=None):
    """Правила по всем включённым фильтрам всех дорожек и по параметрам шаблона (в режиме эксперта и 'stereo' правил нет)."""
    if model.raw is not None or model.template == 'stereo':
        return []
    issues = list(model.tpl.check_params(model))
    for key, kind in model.lane_specs():
        for inst in model.lanes.get(key, []):
            if inst.enabled:
                issues += classify(inst.spec, key, kind)
    return issues


# ---------------------------------------------------------------------------------------------------------
#  Прогон через ffmpeg
# ---------------------------------------------------------------------------------------------------------
def _explain(out):
    """Вывод ffmpeg -> короткое понятное сообщение: без адресов в памяти и служебных строк."""
    lines = []
    for ln in out.splitlines():
        ln = re.sub(r'\[[^\]]*@ 0x[0-9a-fA-F]+\]\s*', '', ln).strip()
        if ln:
            lines.append(ln)
    for ln in lines:
        m = re.search(r"No such filter: '?([^'\s]+)'?", ln)
        if m:
            return tr('ms.err.nofilter') % m.group(1)
    noise = ('Error initializing', 'Conversion failed', 'Error opening output', 'Error parsing a filter description', 'Error when evaluating')
    keep = [ln for ln in lines if not ln.startswith(noise)]
    return ' | '.join((keep or lines)[:3]) if lines else '?'


def dry_run(ff, graph, rate=48000, seconds=0.1, timeout=20):
    """Пробный прогон графа на тишине -> (ok, сообщение)."""
    graph = graph or 'anull'
    cmd = [ff, '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=%d:cl=stereo:d=%g' % (rate, seconds), '-af', graph, '-f', 'null', '-']
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if p.returncode == 0 and not p.stderr.strip():
        return True, ''
    if p.returncode == 0:
        return True, _explain(p.stderr)
    return False, tr('ms.err.dry') % _explain(p.stderr)


def measure_latency(ff, insts, rate=48000, stereo=False, timeout=30):
    """Задержка цепочки (в отсчётах): положение пика отклика на импульс; 0 для пустой цепочки; None при сбое ffmpeg."""
    chain = core.chain_string(insts)
    if not chain:
        return 0
    at = rate // 20
    one = 'if(eq(n,%d),0.5,0)' % at
    src = "aevalsrc='%s':s=%d:d=0.6:c=%s" % ('|'.join([one, one]) if stereo else one, rate, 'stereo' if stereo else 'mono')
    cmd = [ff, '-v', 'error', '-f', 'lavfi', '-i', src, '-af', chain, '-f', 'f32le', '-ac', '2' if stereo else '1', '-ar', str(rate), '-']
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    a = array.array('f')
    a.frombytes(p.stdout[:len(p.stdout) // 4 * 4])
    if stereo:
        a = a[::2]
    if not len(a):
        return None
    return max(range(len(a)), key=lambda i: abs(a[i])) - at


def suggest_delays(ff, model, rate=48000, min_ms=0.5):
    """Компенсация расхождения ветвей: -> ({лист: мс} добавочные задержки, {лист: мс} измеренные). Неявные ветви (сухой сигнал) считаются нулевыми."""
    lat = {}
    kinds = dict(model.lane_specs())
    for leaf in model.tpl.leaves(model):
        if leaf in model.lanes:
            n = measure_latency(ff, model.insts(leaf), rate, stereo=kinds.get(leaf) == 'stereo')
            lat[leaf] = (n or 0) * 1000.0 / rate
        else:
            lat[leaf] = 0.0
    if not lat:
        return {}, {}
    top = max(lat.values())
    return {k: round(top - v, 3) for k, v in lat.items() if top - v >= min_ms}, lat


class Report:
    def __init__(self, issues=()):
        self.issues = list(issues)

    @property
    def errors(self):
        return [i for i in self.issues if i.level == 'error']

    @property
    def warnings(self):
        return [i for i in self.issues if i.level == 'warn']

    def can_run(self, force=False):
        """Запуск разрешён, если нет ошибок; force=True — «всё равно попробовать»."""
        return force or not self.errors

    def summary(self):
        if self.errors:
            return tr('ms.report.blocked') % len(self.errors)
        if self.warnings:
            return tr('ms.report.warn') % len(self.warnings)
        return tr('ms.report.ok')

    def lines(self):
        return ['%s %s' % ('✗' if i.level == 'error' else '⚠', i.text) for i in self.issues]


def check(ff, model, specs=None, dry=True):
    """Полная проверка модели: правила, структура графа, пробный прогон ffmpeg (если ff задан и dry=True)."""
    issues = validate(model, specs)
    graph = build_graph(model)
    if model.template != 'stereo' or model.raw is not None:
        for msg in graph_check(graph):
            issues.append(Issue('error', 'structure', tr('ms.issue.structure') % msg))
    if dry and ff and not any(i.level == 'error' for i in issues):
        ok, msg = dry_run(ff, graph)
        if not ok:
            issues.append(Issue('error', 'dry', msg))
        elif msg:
            issues.append(Issue('warn', 'dry', msg))
    return Report(issues)


# ---------------------------------------------------------------------------------------------------------
#  Пресеты (JSON)
# ---------------------------------------------------------------------------------------------------------
def model_to_json(model):
    """Модель -> словарь для файла пресетов: дорожки с параметрами явно; соло и обход (временные) не сохраняются."""
    d = {'template': model.template, 'params': {k: (list(v) if isinstance(v, list) else v) for k, v in model.params.items()},
         'lanes': {k: core.chain_items(v) for k, v in model.lanes.items()}}
    if model.delay_ms:
        d['delay_ms'] = dict(model.delay_ms)
    if model.raw is not None:
        d['raw'] = model.raw
    return d


def _clean_params(tpl_key, src, m):
    """Параметры из файла -> проверенные значения (неверные заменяются значениями по умолчанию)."""
    if not isinstance(src, dict):
        return
    p = m.params
    try:
        if 'width_db' in p and 'width_db' in src:
            p['width_db'] = float(src['width_db'])
        if 'mix' in p and 'mix' in src:
            p['mix'] = min(100.0, max(0.0, float(src['mix'])))
        if 'split' in p and isinstance(src.get('split'), list):
            sp = [float(x) for x in src['split']]
            if 1 <= len(sp) <= 3:
                p['split'] = sp
                n = len(sp) + 1
                p['gains'] = ([float(x) for x in src.get('gains', [])] + [0.0] * 4)[:n]
                p['widths'] = ([float(x) for x in src.get('widths', [])] + [0.0] * 4)[:n]
        if 'order' in p and src.get('order') in ORDERS:
            p['order'] = src['order']
    except (TypeError, ValueError):
        pass


def model_from_json(d, specs):
    """Словарь из файла пресетов -> (GraphModel, предупреждения). Принимает и старую запись первой версии ('mode', 'width_db')."""
    warns = []
    if not isinstance(d, dict):
        return GraphModel('ms'), warns
    key = d.get('template') or d.get('mode')
    m = GraphModel(key if key in TEMPLATES else 'ms')
    src = dict(d.get('params') or {})
    if 'width_db' in d:
        src.setdefault('width_db', d['width_db'])
    _clean_params(m.template, src, m)
    m.sync_lanes()
    for lk, items in (d.get('lanes') or {}).items():
        if lk in m.lanes and isinstance(items, list):
            insts, w = core.items_insts([it for it in items if isinstance(it, dict) and 'f' in it], specs)
            m.lanes[lk] = insts
            warns += w
    for lk, insts in m.lanes.items():
        if any(re.search(r'[\[\];]', core.chain_string([i])) for i in insts):
            warns.append(tr('ms.parse.damaged') % lane_label(lk))
    dl = d.get('delay_ms')
    if isinstance(dl, dict):
        for k in m.tpl.leaves(m):
            try:
                if float(dl.get(k, 0) or 0) > 0:
                    m.delay_ms[k] = float(dl[k])
            except (TypeError, ValueError):
                pass
    if isinstance(d.get('raw'), str) and d['raw'].strip():
        m.raw = d['raw'].strip()
    return m, warns


# ---------------------------------------------------------------------------------------------------------
#  Самопроверка
# ---------------------------------------------------------------------------------------------------------
def _read_pcm16(path):
    import struct
    import wave
    with wave.open(path) as w:
        n = w.getnframes() * w.getnchannels()
        return w.getnchannels(), struct.unpack('<%dh' % n, w.readframes(w.getnframes()))


def _rms_db(vals, ch, chans):
    import math
    xs = vals[ch::chans]
    return 20 * math.log10(max(1e-9, math.sqrt(sum(x * x for x in xs) / max(1, len(xs))) / 32768.0))


def selftest(ff):
    import os
    import tempfile
    fails = []

    def ok(cond, what):
        print('%s  %s' % ('OK  ' if cond else 'FAIL', what))
        if not cond:
            fails.append(what)

    specs = core.load_specs(ff)
    ok(len(specs) > 50, 'список фильтров загружен (%d)' % len(specs))
    tmp = tempfile.mkdtemp(prefix='graph_selftest_')
    src = os.path.join(tmp, 'src.wav')
    # две разные частоты в каналах: правильность разделения по каналам и полосам видна по уровням
    lav = "aevalsrc='0.4*sin(2*PI*330*t)+0.2*sin(2*PI*4000*t)|0.3*sin(2*PI*700*t)+0.1*sin(2*PI*90*t)':s=48000:d=1.5"
    subprocess.run([ff, '-v', 'error', '-y', '-f', 'lavfi', '-i', lav, '-c:a', 'pcm_s16le', src], check=True)
    sa = _read_pcm16(src)

    def render(graph, name):
        out = os.path.join(tmp, name)
        r = subprocess.run([ff, '-v', 'error', '-y', '-i', src, '-af', graph or 'anull', '-c:a', 'pcm_s16le', out], capture_output=True, text=True, encoding='utf-8', errors='replace')
        return out if r.returncode == 0 else None

    def inst(text):
        return core.parse_chain(text, specs)[0][0]

    # 1. каждый шаблон с пустыми дорожками «прозрачен»
    for key in TEMPLATE_ORDER:
        m = GraphModel(key)
        g = build_graph(m)
        out = render(g, 'id_%s.wav' % key)
        ok(out is not None, '%s: пустой граф выполняется' % key)
        if out is None:
            continue
        b = _read_pcm16(out)
        if key in ('stereo', 'ms', 'lr', 'par'):
            diff = max((abs(x - y) for x, y in zip(sa[1], b[1])), default=99)
            ok(b[0] == 2 and len(sa[1]) == len(b[1]) and diff <= 3, '%s: сигнал не меняется (макс. отличие %s)' % (key, diff))
        else:       # кроссовер сдвигает фазу: сравниваем уровни обоих каналов
            d = max(abs(_rms_db(sa[1], c, 2) - _rms_db(b[1], c, 2)) for c in (0, 1))
            ok(b[0] == 2 and d < 0.2, '%s: уровни каналов сохраняются (отличие %.3f дБ)' % (key, d))
        if key != 'stereo':
            ok(not graph_check(g), '%s: структура графа в порядке' % key)
            ok(check(ff, m, specs).can_run(), '%s: проверка пропускает пустой граф' % key)

    # 2. действие дорожек
    m = GraphModel('lr')
    m.lanes['left'] = [inst('volume=0')]            # левый канал заглушён, правый остаётся
    b = _read_pcm16(render(build_graph(m), 'lr_mute.wav'))
    ok(_rms_db(b[1], 0, 2) < -80 and abs(_rms_db(b[1], 1, 2) - _rms_db(sa[1], 1, 2)) < 0.1, 'lr: дорожка left действует только на левый канал')
    m = GraphModel('par')
    m.params['mix'] = 100.0
    m.lanes['wet'] = [inst('volume=0.5')]
    b = _read_pcm16(render(build_graph(m), 'par_wet.wav'))
    ok(abs((_rms_db(b[1], 0, 2) - _rms_db(sa[1], 0, 2)) + 6.02) < 0.1, 'par: при mix 100 слышен только wet (−6 дБ)')
    m.params['mix'] = 0.0
    b = _read_pcm16(render(build_graph(m), 'par_dry.wav'))
    ok(abs(_rms_db(b[1], 0, 2) - _rms_db(sa[1], 0, 2)) < 0.05, 'par: при mix 0 слышен только сухой сигнал')
    m = GraphModel('mb')                              # полосы 200 и 2000 Гц: гасим среднюю
    m.lanes['b2'] = [inst('volume=0')]
    b = _read_pcm16(render(build_graph(m), 'mb_mid.wav'))
    ok(_rms_db(b[1], 0, 2) < _rms_db(sa[1], 0, 2) - 2.5, 'mb: выключенная средняя полоса убирает 330 Гц из левого канала')
    m = GraphModel('msb')
    m.lanes['b3_side'] = [inst('volume=0')]
    ok(check(ff, m, specs).can_run() and render(build_graph(m), 'msb.wav') is not None, 'msb: дорожка b3_side работает')
    m = GraphModel('ms')
    m.lanes['side'] = [inst('volume=0')]              # без Side остаётся моно: оба канала равны
    b = _read_pcm16(render(build_graph(m), 'ms_mono.wav'))
    ok(max((abs(b[1][i] - b[1][i + 1]) for i in range(0, 20000, 2)), default=99) <= 2, 'ms: без Side получается моно (L = R)')

    # 3. ручной граф оператора распознаётся
    user = ('asplit=2[left][right];[left]pan=mono|c0=0.5*c0+0.5*c1[mid];[right]pan=mono|c0=0.5*c0-0.5*c1[side];'
            '[side]equalizer=f=5500:t=q:w=1.3:g=4.0,equalizer=f=9500:t=q:w=1.4:g=3.2,treble=g=1.8:f=8000[side_eq];'
            '[mid][side_eq]amerge=inputs=2,pan=stereo|c0=c0+c1|c1=c0-c1[out]')
    pm, warns, why = parse_graph(user, specs)
    ok(pm is not None and pm.template == 'ms' and len(pm.lanes['side']) == 3 and not pm.lanes['mid'], 'ручной граф распознан: side = 3 фильтра')
    if pm is not None:
        o1, o2 = render(user[:-5], 'user.wav'), render(build_graph(pm), 'built.wav')
        d = max((abs(x - y) for x, y in zip(_read_pcm16(o1)[1], _read_pcm16(o2)[1])), default=99) if o1 and o2 else 99
        ok(d <= 1, 'собранный граф звучит так же, как ручной (макс. отличие %s)' % d)

    # 4. круговые тесты строки и JSON для каждого шаблона с наполненными дорожками
    fillers = {'stereo': {'main': 'volume=0.9'}, 'ms': {'pre': 'volume=0.9', 'side': 'equalizer=f=5500:t=q:w=1.3:g=4', 'post': 'alimiter=limit=0.95'},
               'lr': {'left': 'volume=0.8', 'right': 'treble=g=2:f=8000', 'post': 'volume=0.9'},
               'par': {'pre': 'highpass=f=70', 'wet': 'acompressor=threshold=0.1:ratio=6'},
               'mb': {'b1': 'volume=0.7', 'b3': 'treble=g=-3:f=8000', 'post': 'volume=0.9'},
               'msb': {'b1_side': 'volume=0.5', 'b2_mid': 'volume=0.8', 'pre': 'volume=0.95'}}
    for key in TEMPLATE_ORDER:
        m = GraphModel(key)
        if key == 'par':
            m.params['mix'] = 30.0
        if key in ('mb', 'msb'):
            m.set_bands(3 if key == 'mb' else 4)
            m.params['order'] = '6th'
        for lk, text in fillers[key].items():
            if lk in m.lanes:
                m.lanes[lk] = [inst(text)]
        g = build_graph(m)
        pm, _w, why = parse_graph(g, specs)
        ok(pm is not None and pm.template == key and build_graph(pm) == g, '%s: разбор(сборка) = то же%s' % (key, '' if pm else ' (%s)' % why))
        js, _w = model_from_json(model_to_json(m), specs)
        ok(build_graph(js) == g, '%s: JSON туда и обратно' % key)
        if key != 'stereo':
            ok(check(ff, m, specs).can_run(), '%s: наполненный граф проходит проверку' % key)

    # 5. структурные ошибки отклоняются
    bad = {'висящий выход': 'asplit=2[a][b];[a]anull[x]', 'неопределённый вход': 'anull;[zzz]anull',
           'метка выдаётся дважды': 'asplit=2[a][a];[a]amerge=inputs=2', 'два внешних входа': 'anull;anull', 'пустой граф': ''}
    for what, text in bad.items():
        ok(bool(graph_check(text)), 'структура отклонена: %s' % what)
    ok(not graph_check('anull,volume=2'), 'линейная цепочка проходит структурную проверку')
    pm, _w, why = parse_graph('asplit=2[a][b];[a]volume=2[x];[b]volume=3[y];[x][y]amerge=inputs=2', specs)
    ok(pm is None and bool(why), 'чужая топология не узнаётся (остаётся режим эксперта)')

    # 6. правила по фильтрам и параметрам
    for tpl, key, text, code in (('ms', 'mid', 'aresample=22050', 'forbidden'), ('ms', 'side', 'stereotools=mlev=1', 'stereo_only'),
                                 ('lr', 'left', 'alimiter=limit=0.9', 'latency'), ('ms', 'pre', 'pan=mono|c0=c0', 'channels'),
                                 ('par', 'wet', 'atempo=1.1', 'forbidden'), ('mb', 'b2', 'aformat=sample_rates=22050', 'forbidden')):
        mm = GraphModel(tpl)
        mm.lanes[key] = [inst(text)]
        ok(code in [i.code for i in validate(mm)], 'правило %s: «%s» в дорожке %s (%s)' % (code, text, key, tpl))
    mm = GraphModel('ms')
    mm.lanes['mid'] = [inst('aresample=22050')]
    ok(not check(ff, mm, specs).can_run() and check(ff, mm, specs).can_run(force=True), 'запуск блокируется, но force разрешает')
    for what, mod in (('границы не по возрастанию', lambda x: x.params.update(split=[2000.0, 200.0])),
                      ('граница вне диапазона', lambda x: x.params.update(split=[5.0, 200.0])),
                      ('неверный порядок', lambda x: x.params.update(order='5th'))):
        mm = GraphModel('mb')
        mod(mm)
        ok(not check(ff, mm, specs).can_run(), 'параметры mb отклонены: %s' % what)
    mm = GraphModel('par')
    mm.params['mix'] = 150
    ok(not check(ff, mm, specs).can_run(), 'параметры par отклонены: mix вне 0…100')

    # 7. пробный прогон
    ok(dry_run(ff, build_graph(GraphModel('ms')))[0], 'пробный прогон: хороший граф')
    bad_ok, msg = dry_run(ff, 'asplit=2[a][b];[a]anull[x]')
    ok(not bad_ok and bool(msg), 'пробный прогон: битый граф отклонён')
    bad_ok, msg = dry_run(ff, 'nosuchfilter')
    ok(not bad_ok and 'nosuchfilter' in msg and '0x' not in msg, 'пробный прогон: неизвестный фильтр назван по имени')
    bad_ok, msg = dry_run(ff, 'volume=notanumber')
    ok(not bad_ok and '0x' not in msg, 'пробный прогон: неверный параметр отклонён без адресов в памяти')

    # 8. задержка и компенсация
    mm = GraphModel('ms')
    mm.lanes['mid'] = [inst('adelay=5')]
    delays, lat = suggest_delays(ff, mm)
    ok(abs(lat['mid'] - 5.0) < 0.1 and abs(delays.get('side', 0) - 5.0) < 0.2, 'ms: задержка Mid %.2f мс, Side компенсируется на %s мс' % (lat['mid'], delays.get('side')))
    mm = GraphModel('par')
    mm.lanes['wet'] = [inst('adelay=delays=4:all=1')]
    delays, lat = suggest_delays(ff, mm)
    ok(abs(delays.get('dry', 0) - 4.0) < 0.2, 'par: сухой сигнал задерживается на %s мс, чтобы совпасть с wet' % delays.get('dry'))
    mm.delay_ms = delays
    ok(check(ff, mm, specs).can_run(), 'par: граф с компенсацией проходит проверку')
    pm, _w, _why = parse_graph(build_graph(mm), specs)
    ok(pm is not None and abs(pm.delay_ms.get('dry', 0) - 4.0) < 1e-6, 'par: компенсация читается из строки')
    mm = GraphModel('mb')
    mm.lanes['b2'] = [inst('adelay=delays=3:all=1')]
    delays, lat = suggest_delays(ff, mm)
    ok(abs(delays.get('b1', 0) - 3.0) < 0.2 and abs(delays.get('b3', 0) - 3.0) < 0.2, 'mb: компенсация для полос b1 и b3: %s' % delays)

    # 9. ширина, соло, обход
    mm = GraphModel('ms')
    mm.width_db, mm.solo = -6, 'mid'
    gg = build_graph(mm)
    ok('volume=-6dB' in gg and 'volume=0' in gg and dry_run(ff, gg)[0], 'ms: ширина и соло Mid собираются и проходят прогон')
    for key, part in (('lr', 'right'), ('par', 'dry'), ('mb', 'b2'), ('msb', 'b1')):
        mm = GraphModel(key)
        mm.solo = part
        ok(dry_run(ff, build_graph(mm))[0], '%s: соло «%s» проходит прогон' % (key, part))

    # 10. команда -filter_complex
    r = subprocess.run(command_line(ff, src, os.path.join(tmp, 'fc.wav'), GraphModel('mb'), 'pcm_s16le'), capture_output=True, text=True, encoding='utf-8', errors='replace')
    ok(r.returncode == 0, 'команда с -filter_complex выполняется')

    # 11. смена шаблона переносит цепочку, число полос меняется
    mm = GraphModel('stereo')
    mm.lanes['main'] = [inst('volume=2')]
    for t in ('ms', 'mb', 'lr', 'par', 'msb'):
        mm.set_template(t)
        ok(len(mm.lanes['pre']) == 1, 'stereo → %s: цепочка в pre' % t)
        mm.set_template('stereo')
        ok(len(mm.lanes['main']) == 1, '%s → stereo: цепочка вернулась' % t)
    mm = GraphModel('mb')
    mm.lanes['b3'] = [inst('volume=2')]
    mm.set_bands(2)
    ok('b3' not in mm.lanes and mm.bands == 2 and dry_run(ff, build_graph(mm))[0], 'mb: число полос 3 → 2 перестраивает дорожки')

    print('\nИТОГ: %s' % ('ВСЁ В ПОРЯДКЕ' if not fails else 'ОШИБОК: %d' % len(fails)))
    return 1 if fails else 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='Графовые шаблоны (Mid/Side, L/R, параллельная, многополосная): ядро и самопроверка')
    ap.add_argument('--selftest', action='store_true', help='проверить на реальном ffmpeg')
    ap.add_argument('--ffmpeg', default=None, help='путь к ffmpeg')
    ap.add_argument('--graph', metavar='TEXT', help='разобрать строку графа и показать дорожки')
    a = ap.parse_args(argv)
    tools = core.resolve_tools(a.ffmpeg)
    if not tools.ff:
        print('ffmpeg не найден', file=sys.stderr)
        return 2
    if a.selftest:
        return selftest(tools.ff)
    if a.graph:
        specs = core.load_specs(tools.ff)
        m, warns, why = parse_graph(a.graph, specs)
        if m is None:
            errs = graph_check(a.graph)
            for e in errs:
                print('✗', e)
            if not errs:
                print(why)
            return 1
        print('шаблон: %s' % template_label(m.template))
        for k in m.lane_keys():
            print('%-8s %s' % (k, core.chain_string(m.lanes[k]) or '—'))
        for w in warns:
            print('⚠', w)
        print(build_graph(m))
        return 0
    ap.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
