from copy import deepcopy
import unittest

from backend.opening_review import inspect, refine


def fixture():
    u = dict(id=9, frames=180, recall=True, alternates=['moving'],
             cues=[[0, 60, '介绍'], [60, 120, '日常'], [120, 180, '转折']],
             story=[dict(cue=1, roles=['scene'])],
             intent=[dict(cue=1, direct=['scene'], support=['person'])],
             opening=dict(turn=120, life_roles=['scene'], turn_roles=['record']))
    assets = {key: dict(start=0, end=0, still=True, roles=[role])
              for key, role in [('intro', 'person'), ('day', 'scene'), ('archive', 'record')]}
    assets['moving'] = dict(start=0, end=9, subject_range=[1, 8], roles=['scene'],
                            moments=[[2, 6, '日常']], visual=dict(activity=[[2.1, 3.5]]))
    cfg = dict(edition=40, fps=30, assets=assets, units=[u])
    s = dict(id=9, shots=[[key, 0, 60, 1, 'tight', 'cut'] for key in ('intro', 'day', 'archive')],
             labels=[], fx=[], focus=[], music=[1, 0, -20])
    return cfg, u, s


class OpeningChecks(unittest.TestCase):
    def test_protect_timing_and_evidence(self):
        cfg, u, s = fixture()
        before = deepcopy((cfg, u, s))
        out, logs = refine(cfg, u, s)
        self.assertEqual((cfg, u, s), before)
        expected = deepcopy(s)
        expected['shots'][1][:2] = ['moving', 2]
        self.assertEqual(out, expected)
        self.assertEqual([n['frame'] for n in logs if n['action'] == 'apply'], [60])
        self.assertLess(inspect(cfg, u, out)['penalty'], inspect(cfg, u, s)['penalty'])
        self.assertEqual(refine(cfg, u, out)[0], out)
        self.assertTrue(inspect(cfg, u, out)['turn']['turn_ok'])
        self.assertEqual(inspect(cfg, u, s)['streaks'][0]['frames'], 120)

    def test_no_replacement(self):
        for change in [dict(locked=True), dict(preserve_shots=True), dict(recall=False),
                       dict(forbid=['moving']), dict(alternates=[]), dict(montage=True),
                       dict(opening=dict(turn=120, max_still_seconds=4)),
                       dict(needs=[dict(range=[60, 120], text='实录', assets=['day'])]),
                       dict(intent=[dict(cue=1, direct=['unique'])])]:
            with self.subTest(change=change):
                cfg, u, s = fixture()
                cfg['assets']['day']['roles'].append('unique')
                u.update(change)
                self.assertEqual(refine(cfg, u, s)[0], s)
        for change in [dict(locked=True), dict(excluded=True), dict(end=2),
                       dict(visual=dict(activity=[[6, 7]])), dict(visual={}),
                       dict(role_bounds={'scene': [2, 3]}),
                       dict(visual=dict(activity=[[2, 3]], edge=[[2, 3]]))]:
            with self.subTest(change=change):
                cfg, u, s = fixture()
                cfg['assets']['moving'].update(change)
                self.assertEqual(refine(cfg, u, s)[0], s)

    def test_reserve_later_evidence_alias_and_sequence(self):
        cfg, u, s = fixture()
        cfg['assets']['other'] = dict(start=0, end=4, source_id='moving')
        cfg['units'].append(dict(id=11, beats=[dict(assets=['other'])]))
        self.assertEqual(refine(cfg, u, s)[0], s)
        cfg['units'][1] = dict(id=11, sight=[dict(sequence=True, roles=['scene'])])
        self.assertEqual(refine(cfg, u, s)[0], s)

    def test_unmeasured_motion_and_retimed_sample_union(self):
        cfg, u, s = fixture()
        s['shots'][0] = ['moving', 2, 60, 2, 'in', 'cut']
        asset = cfg['assets']['moving']
        asset['visual'] = {}
        self.assertFalse(inspect(cfg, u, s)['first']['observed'])
        asset['visual']['activity'] = [[2, 3], [2.2, 4], [5, 7]]
        self.assertEqual(inspect(cfg, u, s)['first']['intervals'], [[0, 30]])
        self.assertEqual(refine(cfg, u, s)[0], s)
        u.pop('opening')
        out, notes = refine(cfg, u, s)
        self.assertEqual((out, notes), (s, []))
        self.assertIsNot(out['shots'], s['shots'])
