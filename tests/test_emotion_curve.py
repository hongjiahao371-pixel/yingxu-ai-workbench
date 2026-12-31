from copy import deepcopy
import json

import numpy as np
import pytest
import soundfile as sf

from backend import emotion_curve as ec


FPS = 30000 / 1001
SR = 48000
CFG = dict(fps=FPS, assets={'screen': {'reading': True}})


def sample(frame):
    return round(frame * SR / FPS)


def unit(*marks):
    return dict(frames=120, emotion=[dict(type=kind, range=[a, b]) for kind, a, b in marks])


def segment(**extra):
    return dict(dict(music=[3, 1, -17], shots=[['body', 0, 120, 1, 'still', 'cut']],
                     fx=[], voice='locked'), **extra)


def check(u, s):
    original = deepcopy((CFG, u, s))
    fixed, report = ec.refine(CFG, u, s)
    assert original == (CFG, u, s)
    assert fixed is not s and len(fixed.get('dips', [])) <= 2
    assert all(fixed[k] == s[k] for k in s.keys() - {'dips', 'fx'})
    assert ec.refine(CFG, u, fixed) == (fixed, dict(report, edits=[]))
    assert ec.inspect(CFG, u, fixed) == dict(report, edits=[])
    json.dumps(report, allow_nan=False)
    return fixed, report


def test_partial_hold_becomes_full_phrase_and_no_release_before_last_sample():
    u = unit(('quiet', 78, 120))
    s = segment(dips=[[82, 89, -6]], fx=[[25, 'tap'], [73, 'chime'], [90, 'tap']])
    assert ec.inspect(CFG, u, s)['flags']
    fixed, r = check(u, s)
    assert fixed['fx'] == [[25, 'tap']]
    assert fixed['dips'] == [[78, 120, -10]]
    assert r['marks'][0]['covered'] == 42 and not r['flags']
    gain = ec.bed_envelope(sample(120), SR, FPS, fixed)
    assert np.allclose(gain[sample(78):], 10 ** (-10/20))
    assert np.all(np.diff(gain) <= 1e-12)
    assert gain[sample(60)] == 1 and gain[sample(75)] < 1
    assert r['points'][0] == [0, 0] and r['points'][-1] == [119, -10]
    for frame, db in r['points']:
        assert 20 * np.log10(gain[sample(frame)]) == pytest.approx(db, abs=.01)


def test_protect_authored_holds_and_smooth_adjacent_levels():
    u = unit(('cue', 40, 55), ('quiet', 55, 91))
    s = segment(dips=[[8, 22, -3], [60, 74, -13]])
    fixed, _ = check(u, s)
    assert fixed['dips'] == [[40, 55, -3], [55, 91, -13]]
    gain = ec.bed_envelope(sample(120), SR, FPS, fixed)
    assert np.max(np.abs(np.diff(gain))) < .001
    assert np.max(gain[sample(40):sample(91)]) <= 10 ** (-3/20) + 1e-12
    assert gain[sample(94)] < 1 and gain[-1] == 1


def test_budget_priority_and_flag_uncovered_mark():
    u = unit(('cue', 1, 12), ('space', 28, 53), ('quiet', 90, 120))
    fixed, r = check(u, segment())
    assert fixed['dips'] == [[28, 53, -4], [90, 120, -10]]
    assert [f['frame'] for f in r['flags']] == [1]


def test_one_reading_signal_and_real_contact():
    u = unit(('cue', 27, 44), ('space', 60, 88))
    u.update(recorded_events=True, events=[['body', 3.5, 75, '动作']])
    s = segment(shots=[['screen', 0, 60, 1], ['body', 3, 60, 1]],
                fx=[[15, 'chime'], [31, 'tap'], [75, 'swish']])
    fixed, _ = check(u, s)
    assert fixed['fx'] == [[31, 'tap']]
    assert fixed['dips'] == [[27, 44, -3], [60, 88, -4]]
    u['recorded_events'] = False
    assert check(u, s)[0]['fx'] == [[31, 'tap'], [75, 'swish']]


def test_no_music_no_selection_locked_and_steady():
    u = unit(('quiet', 10, 90))
    s = segment(fx=[[37, 'tap']])
    assert check(dict(u, locked=True), s)[0] == s
    assert check(unit(), s)[0] == s
    assert check(unit(('steady', 0, 120)), s)[0] == s
    silent, report = check(u, segment(music=[0, 0, 0]))
    assert 'dips' not in silent and report['points'] == []
    assert ec.measure(CFG, u, silent, np.zeros(50))['points'] == []
    full = segment(dips=[[0, 120, -8]])
    assert ec.measure(CFG, u, full, np.ones(50))['points'] == []


def test_quiet_only_containment_and_measured_tail():
    u = unit(('quiet', 60, 120))
    s, _ = check(u, segment())
    n = sample(120)
    source = np.full((n, 2), .03)
    source[sample(93):] *= 5
    before = source.copy()
    plain = ec.bed_envelope(n, SR, FPS, s)
    controlled = ec.bed_envelope(n, SR, FPS, s, bed=source, unit=u)
    steady = ec.bed_envelope(n, SR, FPS, s, bed=source, unit=unit(('steady', 0, 120)))
    assert np.array_equal(source, before)
    assert np.array_equal(steady, plain)
    assert np.array_equal(controlled[:sample(60)], plain[:sample(60)])
    assert np.max(np.abs(np.diff(controlled))) < .001
    assert ec.measure(CFG, u, s, source * plain[:, None])['flags']
    real = ec.measure(CFG, u, s, source * controlled[:, None])
    assert real['windows'][0]['tail_db'] < -5 and not real['flags']


def test_audio_readback_uses_dry_rms_not_plan(tmp_path):
    u = unit(('quiet', 60, 120))
    s, _ = check(u, segment())
    x = np.full(sample(120), .04)
    x[sample(60):] *= .5
    p = tmp_path / 'level.wav'
    sf.write(p, np.column_stack([x, -x]), SR, subtype='PCM_24')
    measured = ec.measure(CFG, u, s, p, x*3, x*4)
    assert measured['windows'][0]['change_db'] == pytest.approx(-6.02, abs=.02)
    assert measured['points'][-1] == [119, -6.02]
    assert measured['voice_margin_db'] == pytest.approx(9.54, abs=.02)
    assert measured['mix_dbfs'] > measured['voice_dbfs']
    assert measured['reference_range'][1] < 60
    json.dumps(measured, allow_nan=False)
    with pytest.raises(ValueError):
        ec.measure(CFG, dict(u, frames=121), s, p)


def test_validation():
    with pytest.raises(ValueError):
        ec.refine(CFG, unit(('quiet', 99, 123)), segment())
    with pytest.raises(ValueError):
        ec.inspect(CFG, unit(('unknown', 20, 40)), segment())
    with pytest.raises(ValueError):
        ec.refine(CFG, unit(('quiet', 20, 40)), segment(dips=[[12, 26, -30]]))
    with pytest.raises(ValueError):
        ec.measure(CFG, unit(), segment(), np.array([np.nan]))
    with pytest.raises(ValueError):
        ec.bed_envelope(30, SR, FPS, segment())
