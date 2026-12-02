"""Разбор строк шаблонов. Нужен ffmpeg в PATH (список фильтров берётся из него); без него тесты пропускаются."""
import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault('FFMPEG_LAB_HOME', tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
import ffmpeg_filter_lab as core  # noqa: E402
import ffmpeg_filter_lab_graph as G  # noqa: E402


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg не найден')
class Parse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.specs = core.load_specs(core.resolve_tools(None).ff)

    def parse(self, text):
        m, warns, why = G.parse_any(text, self.specs)
        return m, warns, why

    def lanes(self, m):
        return {k: core.chain_string(v) for k, v in m.lanes.items() if v}

    def test_mid_side_lane_form(self):
        m, _, _ = self.parse('[mid]highpass=f=280,lowpass=f=3400,acompressor=threshold=-12dB:ratio=6:attack=1:release=40:makeup=6,'
                             'asoftclip=type=hard[mid_out];\n[side]volume=-20dB[side_out]')
        self.assertEqual(m.template, 'ms')
        lanes = self.lanes(m)
        self.assertTrue(lanes['mid'].startswith('highpass=frequency=280,lowpass'))
        self.assertTrue(lanes['mid'].endswith('asoftclip=type=hard'))
        self.assertEqual(lanes['side'], 'volume=volume=-20dB')

    def test_anull_is_kept_in_lane_form(self):
        m, _, _ = self.parse('[mid]anull[mid_out];[side]highpass=f=120,equalizer=f=6500:t=q:w=1.8:g=-6[side_out]')
        self.assertEqual(m.template, 'ms')
        self.assertEqual(self.lanes(m)['mid'], 'anull')
        self.assertTrue(self.lanes(m)['side'].startswith('highpass='))

    def test_parameterless_filters_in_lane(self):
        for f in ('areverse', 'acompressor', 'alimiter', 'dynaudnorm', 'aphaser', 'asoftclip', 'volume', 'loudnorm'):
            m, _, why = self.parse('[mid]%s[mid_out];[side]volume=-3dB[side_out]' % f)
            self.assertIsNotNone(m, why)
            self.assertEqual(self.lanes(m)['mid'].split('=')[0], f)

    def test_template_detection(self):
        cases = {
            '[left]volume=3dB[l_out];[right]highpass=f=100[r_out]': 'lr',
            '[wet]acompressor[w2]': 'par',
            '[low]volume=3dB[a];[mid]volume=1dB[b];[high]volume=-2dB[c]': 'mb',
            '[b1]volume=3dB[o1];[b2]highpass=f=100[o2]': 'mb',
            '[b1_mid]volume=3dB[o1];[b2_side]volume=-1dB[o2]': 'msb',
        }
        for text, want in cases.items():
            m, _, why = self.parse(text)
            self.assertIsNotNone(m, why)
            self.assertEqual(m.template, want, text)

    def test_unknown_labels_give_hint(self):
        m, _, why = self.parse('[foo]volume=3dB[bar]')
        self.assertIsNone(m)
        self.assertTrue(why)

    def test_linear_chain_is_stereo(self):
        m, _, _ = self.parse('volume=3dB,highpass=f=100')
        self.assertEqual(m.template, 'stereo')

    def test_own_graphs_roundtrip(self):
        for key in (k for k in G.TEMPLATE_ORDER if k != 'stereo'):     # пустая линейная цепочка — не шаблон
            m = G.parse_any(G.build_graph(G.GraphModel(key)), self.specs)[0]
            self.assertIsNotNone(m, key)
            self.assertEqual(m.template, key)
            self.assertFalse(any(m.lanes.values()), key)       # пустой шаблон не обрастает фильтрами

    def test_free_form_split(self):
        m, _, _ = self.parse('aformat=channel_layouts=stereo,asplit=2[l][r];[l]pan=mono|c0=.5*c0+.5*c1[m];[r]pan=mono|c0=.5*c0-.5*c1[s];'
                             '[m]highpass=f=280[mo];[s]volume=-20dB[so];[mo][so]amerge=inputs=2,pan=stereo|c0=c0+c1|c1=c0-c1')
        self.assertEqual(m.template, 'ms')
        self.assertTrue(self.lanes(m)['mid'].startswith('highpass'))
        m, _, _ = self.parse('aformat=channel_layouts=stereo,channelsplit=channel_layout=stereo[L][R];[L]volume=3dB[L2];'
                             '[R]volume=-3dB[R2];[L2][R2]amerge=inputs=2')
        self.assertEqual(m.template, 'lr')


if __name__ == '__main__':
    unittest.main()
