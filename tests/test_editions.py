"""Редакции и набор готовых пресетов (без ffmpeg и без Qt)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
import ffmpeg_filter_lab_edition as ed  # noqa: E402


class EditionTable(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.pop('FFMPEG_LAB_EDITION', None)

    def tearDown(self):
        os.environ.pop('FFMPEG_LAB_EDITION', None)
        if self.old is not None:
            os.environ['FFMPEG_LAB_EDITION'] = self.old

    def test_features_per_edition(self):
        want = {
            'basic': set(),
            'extended': {'bank', 'graphs'},
            'expert': {'bank', 'graphs', 'templates'},
            'expert_plus': {'bank', 'graphs', 'templates', 'preset_pack'},
        }
        for name, feats in want.items():
            os.environ['FFMPEG_LAB_EDITION'] = name
            e = ed.Edition()
            self.assertEqual({f for f in ed.FEATURE_MIN if e.has(f)}, feats, name)

    def test_default_is_full_in_sources(self):
        self.assertEqual(ed.BUILD_EDITION, 'expert_plus')
        self.assertTrue(ed.Edition().has('preset_pack'))

    def test_unknown_edition_falls_back_to_basic(self):
        old = ed.BUILD_EDITION
        try:
            ed.BUILD_EDITION = 'nonsense'
            self.assertEqual(ed.Edition().name, 'basic')
        finally:
            ed.BUILD_EDITION = old


class PackReader(unittest.TestCase):
    def test_pack(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, ed.PACK_FILE), 'w', encoding='utf-8') as f:
            json.dump({'format': 1, 'name': 'n', 'owner': 'o',
                       'chains': [{'alias': 'a', 'desc': 'd', 'group': 'g', 'items': [{'f': 'volume=3dB'}]},
                                  {'alias': '', 'items': [{'f': 'x'}]}, {'alias': 'empty', 'items': []}],
                       'templates': [{'alias': 't', 'graph': {'template': 'ms'}}, {'alias': 'no-graph'}]}, f)
        p = ed.PresetPack(d)
        self.assertEqual(p.owner, 'o')
        self.assertEqual([x['alias'] for x in p.entries(False)], ['a'])
        self.assertEqual([x['alias'] for x in p.entries(True)], ['t'])
        self.assertEqual(p.entries(False)[0]['kind'], 'pack')

    def test_missing_and_broken(self):
        self.assertEqual(ed.PresetPack(tempfile.mkdtemp()).chains, [])
        d = tempfile.mkdtemp()
        with open(os.path.join(d, ed.PACK_FILE), 'w') as f:
            f.write('not json')
        p = ed.PresetPack(d)
        self.assertTrue(p.error)
        self.assertEqual(p.chains, [])


if __name__ == '__main__':
    unittest.main()
