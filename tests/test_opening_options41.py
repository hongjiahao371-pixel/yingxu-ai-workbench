from copy import deepcopy
import unittest

from backend import opening_options, opening_review
from backend.auto_director import spans


def example():
    assets = {k: dict(start=0, end=0, still=True, roles=[k])
              for k in ('runner', 'award', 'practice', 'record')}
    for k in ('start', 'jump', 'wave', 'private'):
        role = 'practice' if k == 'wave' else 'runner'
        assets[k] = dict(start=0, end=9, roles=[role], subject_range=[1,8],
                         role_bounds={role:[2,7]}, moments=[[2,6,'选手']],
                         visual=dict(activity=[[2.1,5]], soft=[[0,1]], edge=[[6,7]]))
    roles = ['runner', 'award', 'practice', 'record']
    u = dict(id=7, frames=240, recall=True, alternates=['start','wave'],
             opening=dict(turn=180, life_roles=['practice'], turn_roles=['record'], pool=['jump']),
             cues=[[60*i,60*i+60,t] for i,t in enumerate(['选手','获奖','训练','档案'])],
             beats=[dict(text='获奖',range=[60,120],assets=['award'],min=30)],
             needs=[dict(text='档案',range=[180,240],assets=['record'],min=45)],
             story=[dict(cue=i,roles=[k]) for i,k in enumerate(roles)],
             intent=[dict(cue=i,direct=[k]) for i,k in enumerate(roles)],
             emotion=[dict(type='quiet',range=[180,240])])
    s = dict(id=7, shots=[[k,0,60,1,'in','cut'] for k in roles], music=[1,0,-16],
             labels=[[66,112,'TL','tag','冠军']], focus=['选手'], fx=[[70,'tap']], dips=[[180,240,-8]])
    return dict(edition=41,fps=30,min_frames=15,max_shots=4,assets=assets,units=[u]),u,s


class OpeningOptions(unittest.TestCase):
    def test_independent_trials_and_evidence(self):
        cfg,u,s = example()
        before = deepcopy((cfg,u,s))
        result = opening_options.options(cfg,u,s)
        self.assertEqual(len(result),3)
        self.assertEqual(result[0]['segment'],s)
        self.assertEqual(result,opening_options.options(cfg,u,s))
        self.assertEqual({z['segment']['shots'][0][0] for z in result[1:]}, {'jump','start'})
        for z in result[1:]:
            trial = z['segment']
            self.assertEqual(dict(trial,shots=s['shots']),s)
            self.assertEqual(trial['shots'][1::2],s['shots'][1::2])
            self.assertEqual(trial['shots'][2][0],'wave')
            self.assertTrue(opening_review.inspect(cfg,u,trial)['first']['ok'])
            for _,_,x in list(spans(trial['shots']))[::2]:
                self.assertGreaterEqual(x[1],2)
                self.assertLessEqual(x[1]+x[2]*x[3]/30,6)
        for z in result:
            z['segment']['shots'][0][0] = 'edited'
            z['segment']['labels'].clear()
        self.assertEqual(before,(cfg,u,s))

    def test_lock_and_no_fabricated_choices(self):
        for change in [dict(opening={}),dict(locked=True),dict(recall=False),
                       dict(preserve_shots=True),dict(confirmed_fx=True),
                       dict(forbid=['jump','start','wave'])]:
            cfg,u,s = example()
            u.update(change)
            self.assertEqual([z['segment'] for z in opening_options.options(cfg,u,s)],[s])

    def test_safe_regions_reservations_and_sound_pins(self):
        for change in [dict(locked=True),dict(excluded=True),dict(subject_range=[2,3]),
                       dict(visual=dict(soft=[[0,9]])),dict(role_bounds={'runner':[1,2]}),
                       dict(source_id='record')]:
            cfg,u,s = example()
            cfg['assets']['jump'].update(change)
            s['fx'].append([125,'tap'])
            result = opening_options.options(cfg,u,s)
            self.assertGreater(len(result),1)
            for z in result[1:]:
                self.assertEqual(z['segment']['shots'][0][0],'start')
                self.assertEqual(z['segment']['shots'][1:],s['shots'][1:])

    def test_recovers_missing_life_scene_without_shortening_proof(self):
        cfg,u,s = example()
        s['labels'] = s['fx'] = []
        s['shots'].pop(2)
        s['shots'][1][2] = 120
        trials = opening_options.options(cfg,u,s)
        self.assertEqual(len(trials),3)
        for z in trials[1:]:
            self.assertEqual(z['segment']['shots'][1][0:3],['award',0,60])
            self.assertEqual(z['segment']['shots'][2][0],'wave')
            self.assertEqual(z['segment']['shots'][-1],s['shots'][-1])
        cfg['max_shots'] = 3
        for z in opening_options.options(cfg,u,s):
            self.assertLessEqual(len(z['segment']['shots']),3)
