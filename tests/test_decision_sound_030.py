from copy import deepcopy
import pytest

from backend.decision_sound import apply


def scene(*goals):
    return dict(frames=120, sound_intent=list(goals),
                cues=[[0, 50, '第一句'], [50, 80, '第二句'], [80, 120, '第三句']])


def cue(a, b, *names):
    return dict(type='cue', range=[a, b], sounds=list(names))


def quiet(a, b):
    return dict(type='quiet', range=[a, b])


def verify(unit, segment, events=(), limit=3):
    original = deepcopy((unit, segment, events))
    new, edits = apply(unit, segment, 30, events, limit)
    assert original == (unit, segment, events)
    assert new is not segment
    assert all(e['kind'] == '声音' and e['text'] and 0 <= e['frame'] < 120 for e in edits)
    assert apply(unit, new, 30, events, limit) == (new, [])
    assert all(new[k] == segment[k] for k in segment.keys() - {'dips', 'fx'})
    return new, edits


def test_nothing_inferred():
    seg = dict(shots=[['v', 0, 120, 1, 'still', 'cut']], music=[1, 2, -17])
    assert verify(scene(), seg) == (seg, [])
    assert verify(scene(cue(4, 15), cue(18, 29, 'foreign')), seg) == (seg, [])


def test_align_and_preserve_matching_choices():
    u = scene(cue(48, 69, 'tap', 'chime'), cue(80, 110, 'tap', 'water'))
    seg = dict(fx=[[44, 'chime'], [87, 'water']])
    result, edits = verify(u, seg)
    assert result['fx'] == [[50, 'chime'], [87, 'water']]
    assert [e['frame'] for e in edits] == [50]
    assert verify(scene(cue(48, 60, 'tap')), {})[0]['fx'] == [[50, 'tap']]


def test_quiet_and_music_only():
    u = scene(quiet(40, 80), quiet(75, 90), cue(44, 50, 'tap'))
    seg = dict(fx=[[51, 'chime'], [90, 'swish']], music=[3, 0, -17], voice='locked')
    new, _ = verify(u, seg)
    assert new['dips'] == [[40, 90, -6]]
    assert new['fx'] == [[90, 'swish']]
    assert 'dips' not in verify(u, {'music':[0,0,-17]})[0]
    assert verify(u, dict(seg, dips=[[38, 91, -8]]))[0]['dips'] == [[38, 91, -8]]


def test_dip_capacity():
    u = scene(quiet(1, 20), quiet(50, 82), quiet(90, 120))
    assert verify(u, {'music':[1, 1, -15]})[0]['dips'] == [[1, 20, -6], [50, 82, -6]]


@pytest.mark.parametrize(('recorded', 'actual', 'delta', 'removed'), [
    (False, 50, 0, False), (True, None, None, False),
    (True, 54, 4, False), (True, 51, 0, False), (True, 49, -1, True)])
def test_contact_requires_evidence(recorded, actual, delta, removed):
    u = dict(scene(cue(48, 60, 'tap')), recorded_events=recorded)
    result, _ = verify(u, dict(fx=[[50, 'tap']]), [dict(actual=actual, delta=delta, target=50)])
    assert result['fx'] == ([] if removed else [[50, 'tap']])


def test_priorities_and_caps():
    u = scene(cue(5, 9, 'tap'), cue(7, 15, 'tap'), cue(30, 40, 'chime'),
              cue(48, 66, 'swish'), cue(88, 117, 'water'))
    seg = dict(fx=[[50, 'swish'], [51, 'swish']])
    assert verify(u, seg, limit=8)[0]['fx'] == [[5, 'tap'], [30, 'chime'], [50, 'swish']]
    assert verify(u, seg, limit=1)[0]['fx'] == [[50, 'swish']]
    assert verify(u, seg, limit=0)[0]['fx'] == []


def test_coincident_intents_are_idempotent():
    u = scene(cue(22, 31, 'chime', 'water', 'tap'), cue(40, 45, 'water', 'tap', 'chime'),
              cue(15, 25, 'tap'), cue(7, 37, 'tap', 'chime', 'water'))
    verify(u, dict(fx=[[40, 'tap'], [35, 'tap'], [36, 'tap']]))


def test_invalid_times():
    with pytest.raises(ValueError):
        apply(scene(dict(cue(20, 30, 'tap'), frame=30)), {}, 30, [])
    with pytest.raises(ValueError):
        apply(scene(quiet(15, 130)), {}, 30, [])
    with pytest.raises(ValueError):
        apply(scene(), {}, float('nan'), [])
