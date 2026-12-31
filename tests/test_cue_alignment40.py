"""Measured source times, anonymized cues, local frame coordinates."""
from copy import deepcopy

import pytest

from backend import cue_alignment as align


def example():
    cfg = dict(fps=30000/1001, min_frames=15, edition=40,
               assets={'video': dict(start=0, end=17), 'other': dict(start=0, end=30)})
    events = [['video', 3.54, 55, '甲'], ['video', 8.56, 92, '乙'], ['video', 12.62, 137, '丙']]
    windows = [dict(asset=key, at=t, enter=a, clear=b) for (key, t, _, _), (a, b) in zip(
        events, [(3.036367, 4.521183), (7.574233, 9.009), (11.728383, 13.129783)])]
    u = dict(id=7, frames=192, motion_slack=2, events=events, action_windows=windows,
             cues=[[0, 55, '开场'], [55, 92, '样品甲'], [92, 137, '样品乙'], [137, 192, '样品丙']],
             recorded_events=True)
    s = dict(id=7, shots=[['video', .922719, 74, 1.48, 'still', 'cut'],
                          ['video', 7.572347, 36, 1.48, 'still', 'cut'],
                          ['video', 11.692073, 51, 1.03, 'still', 'cut'],
                          ['other', 0, 31, 1, 'in', 'cut']],
             music=[3, 0, -17], dips=[[55, 148, -4]], focus=['甲', '乙', '丙'], fx=[], labels=[])
    return cfg, u, s


@pytest.mark.parametrize('wide', [False, True])
def test_full_action_and_frozen_tracks(wide):
    cfg, u, s = example()
    if wide:
        s['shots'] = [['other', 19.94, 44, 1, 'tight', 'cut'],
                      ['video', 2.98945, 30, 1.65, 'still', 'cut'],
                      ['video', 7.571012, 36, 1.56, 'still', 'cut'],
                      ['video', 11.692073, 82, 1.03, 'still', 'cut']]
    frozen = deepcopy((cfg, u, s))
    before = align.inspect(cfg, u, s)
    out, notes = align.refine(cfg, u, s)
    after = align.inspect(cfg, u, out)
    assert (cfg, u, s) == frozen
    assert dict(out, shots=[]) == dict(s, shots=[])
    assert [x[::2] for x in out['shots']] == [x[::2] for x in s['shots']]
    assert all(x[5] == 'cut' and .6 <= x[3] <= 1.65 for x in out['shots'])
    assert before['overlap_frames'] == 42 and after['overlap_frames'] == 33
    assert [e['overlap_frames'] for e in after['events']] == [0, 17, 16]
    assert [e['enter_frame'] for e in after['events']] == [46, 75, 121]
    assert not after['flags']
    for e in after['events']:
        assert e['complete'] and e['delta'] == 0
        assert e['start_frame'] <= e['enter_frame'] < e['actual'] < e['clear_frame'] < e['end_frame']
        assert e['source_in'] <= e['enter'] < e['at'] < e['clear'] <= e['last_source']
    assert len(notes) == 3 and all(x['action'] == 'apply' for x in notes)
    assert align.refine(cfg, u, out) == (out, [])


@pytest.mark.parametrize('reason', ['unit', 'segment', 'asset', 'preserve', 'disabled',
                                    'missing', 'short', 'ambiguous', 'forbidden', 'evidence'])
def test_respect_existing_decisions_and_missing_evidence(reason):
    cfg, u, s = example()
    if reason == 'unit':
        u['locked'] = True
    elif reason == 'segment':
        s['locked'] = True
    elif reason == 'asset':
        cfg['assets']['video']['locked'] = True
    elif reason == 'preserve':
        u['preserve_shots'] = True
    elif reason == 'disabled':
        cfg['assets']['video']['retime_ok'] = False
    elif reason == 'missing':
        u['action_windows'].pop()
    elif reason == 'short':
        u['action_windows'][-1]['clear'] = 14
    elif reason == 'ambiguous':
        u['cues'][2][2] = '样品乙和丙'
    elif reason == 'forbidden':
        u['forbid'] = ['video']
    elif reason == 'evidence':
        u['needs'] = [dict(text='首帧', range=[a, a+1], source=[t, t+.055],
                           assets=['video'], min=1) for a, t in [(0, .922719), (74, 7.572347), (110, 11.692073)]]
    out, notes = align.refine(cfg, u, s)
    assert not notes and out == s and out['shots'] is not s['shots']


def test_frozen_contact_and_gaps():
    cfg, u, s = example()
    u['motion_slack'] = 0
    u['cues'][2][1] = 119
    assert align.inspect(cfg, u, s)['events'][-1]['overlap_frames'] == 7
    out, notes = align.refine(cfg, u, s)
    assert notes
    last = align.inspect(cfg, u, out)['events'][-1]
    assert last['delta'] == 0 and last['overlap_frames'] == 0
