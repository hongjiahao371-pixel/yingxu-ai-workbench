from copy import deepcopy

import numpy as np
import pytest

from backend import (auto_director as ad, content_watch, narrative_selection as ns,
                     render_evidence, revision_media, sequence_sight)


def fixture(edition=38, *, repeat=False, windows=1, edge=False):
    # The leading sight requirement is static. It must not become a window.
    count = 2 if repeat else 1
    goals = [dict(range=[0, 60], text='机位', roles=['machine'])]
    for i in range(windows):
        # Repeated names exercise alignment by time, not text alone.
        goals.append(dict(range=[i*30, i*30+30], text='伸手', roles=['reach'], sequence=True))
    units = [dict(id=i+1, frames=60, cues=[[0, 30, '示例'], [30, 60, '复核']], needs=[],
                  intent=[dict(cue=0, direct=['machine']), dict(cue=1, direct=['machine'])],
                  sight=goals if i == count-1 else []) for i in range(count)]
    cfg = dict(edition=edition, fps=30, min_frames=15, max_shots=6, units=units,
               assets={k: dict(start=0, end=2, roles=['machine']) for k in 'ab'})

    if edge:
        # Cost 1.504 for two uncovered frames in a weighted cue.
        cfg['assets']['b']['role_bounds'] = {'machine': [0, 58/30]}
        units[-1]['intent'][1]['weight'] = 1.16

    def plan(source):
        return dict(segments=[dict(id=i+1, shots=[[source if i == count-1 else 'b', 0, 60, 1, 'still', 'cut']],
                                   labels=[], fx=[], focus=[], music=[1, 0, -20]) for i in range(count)])

    p, first = ad.decide(cfg, plan('a'))
    q, second = ad.decide(cfg, plan('b'), p)
    assert p != q
    first['video'], second['video'] = 'a'*64, 'b'*64
    return cfg, (p, first, 'a'), (q, second, 'b')


def pixels(cfg, unit, segment, states):
    predicted, gray = {}, {}
    for i, mode in enumerate(states):
        for step in (2, 8, 14, 20):
            frame = 30*i + step
            roles = ['machine'] + ([] if mode == 'short' else ['reach'])
            predicted[frame] = dict(name=f'姿势{i}', roles=roles, confidence=.95,
                                    margin=.08, certain=True, objects=[])
            gray[frame] = np.full((12, 12), step if mode == 'ok' else 0, np.uint8)
    extra = sequence_sight.process(cfg, unit, segment, predicted, {}, gray)
    return dict(content_watch.describe(cfg, unit, segment, predicted, {}), **extra)


def media(monkeypatch, draft, revision, *, penalties=None, blocked=(), lose_cue=False):
    # Synthetic media inputs, real window classification, story guards and joint search.
    states = {'a': draft, 'b': revision, 'c': revision}
    penalties = penalties or {}

    def inspect(path, cfg, plan, audit):
        return dict(sha256=path*64, size=[640, 360],
                    sections=[dict(penalty=penalties.get(path, 0), flags=[], blocked=path in blocked)
                              for _ in cfg['units']])

    def content(path, cfg, plan, templates):
        rows = [pixels(cfg, u, s, states[path]) for u, s in zip(cfg['units'], plan['segments'], strict=True)]
        if lose_cue and path == 'b':
            rows[-1]['cue_hits'].remove(1)
        return rows

    monkeypatch.setattr(render_evidence, 'inspect', inspect)
    monkeypatch.setattr(revision_media, 'fingerprint', lambda path: path*64)
    monkeypatch.setattr(content_watch, 'inspect', content)
    return states


def chosen(report):
    return report['sections'][-1]['screening']


def finish(cfg, plan, report):
    report['video'] = 'c'*64
    return ns.finish(cfg, plan, report, 'c')


@pytest.mark.parametrize('edition,winner', [(37, '初剪'), (38, '复审')])
def test_action_vs_repeated_source(monkeypatch, edition, winner):
    cfg, a, b = fixture(edition, repeat=True)
    states = media(monkeypatch, ['review'], ['ok'])
    plan, report = ns.choose(cfg, a, b)
    sc = chosen(report)
    assert [c['score'] for c in sc['candidates']] == [100, 100]
    assert sc['winner'] == winner
    selected = 'a' if winner == '初剪' else 'b'
    assert plan['segments'][-1]['shots'][0][0] == selected
    states['c'] = states[selected]
    finish(cfg, plan, report)
    if edition == 37:
        assert 'action_review' not in sc
        return
    review = sc['action_review']
    assert review['applied'] and review['preferred'] == winner
    assert review['items'] == [dict(text='伸手', start=0, end=30, draft='待核对',
                                    revision='已确认', final='已确认')]


def test_draft_can_win_against_revision_bonus(monkeypatch):
    cfg, a, b = fixture()
    media(monkeypatch, ['ok'], ['review'])
    plan, report = ns.choose(cfg, a, b)
    sc = chosen(report)
    assert plan['segments'] == a[0]['segments']
    assert sc['winner'] == sc['action_review']['preferred'] == '初剪'
    assert sc['action_review']['applied']


@pytest.mark.parametrize('penalty,gap,winner', [(.004, 1.5, '复审'), (.003, 1.501, '初剪')])
def test_near_tie_includes_exact_boundary(monkeypatch, penalty, gap, winner):
    cfg, a, b = fixture(edge=True)
    media(monkeypatch, ['review'], ['ok'], penalties={'a': penalty})
    _, report = ns.choose(cfg, a, b)
    sc = chosen(report)
    old, new = sc['candidates']
    assert old['score'] - new['score'] == pytest.approx(gap)
    assert sc['winner'] == winner
    assert sc['action_review']['applied'] == (winner == '复审')


@pytest.mark.parametrize('reason', ['locked', 'blocked', 'lost_cue'])
def test_protected_draft_is_kept_and_flagged(monkeypatch, reason):
    # Without a lock or block the revision wins by default. Losing one cue
    # prevents forced promotion, so use repeat pressure to test that case.
    cfg, a, b = fixture(repeat=reason == 'lost_cue', windows=2)
    # A lock can be added after the two candidate renders.
    if reason == 'locked':
        cfg['units'][-1]['locked'] = True
    media(monkeypatch, ['review', 'ok'], ['ok', 'ok'],
          blocked=('b',) if reason == 'blocked' else (), lose_cue=reason == 'lost_cue')
    plan, report = ns.choose(cfg, a, b)
    sc = chosen(report)
    if reason == 'lost_cue':
        assert [c['content']['cue_hits'] for c in sc['candidates']] == [[0, 1], [0]]
    assert plan['segments'][-1] == a[0]['segments'][-1]
    review = sc['action_review']
    assert sc['winner'] == '初剪' and review['preferred'] == '复审'
    assert not review['applied'] and '核对' in review['summary']


def test_same_name_different_intervals_do_not_cancel(monkeypatch):
    cfg, a, b = fixture(windows=2)
    media(monkeypatch, ['ok', 'review'], ['review', 'ok'])
    _, report = ns.choose(cfg, a, b)
    review = chosen(report)['action_review']
    assert not review['applied'] and not review['preferred']
    assert [(i['start'], i['end'], i['draft'], i['revision']) for i in review['items']] == [
        (0, 30, '已确认', '待核对'), (30, 60, '待核对', '已确认')]


def test_inconclusive_evidence_is_not_a_miss(monkeypatch):
    cfg, a, b = fixture()
    states = media(monkeypatch, ['review'], ['short'])
    plan, report = ns.choose(cfg, a, b)
    sc = chosen(report)
    assert [c['content']['missed'] for c in sc['candidates']] == [[], ['伸手']]
    assert sc['winner'] == '初剪'
    states['c'] = ['review']
    finish(cfg, plan, report)
    item, = sc['action_review']['items']
    assert (item['draft'], item['revision'], item['final']) == ('待核对', '证据不足', '待核对')


def test_failed_final_is_atomic_and_retryable(monkeypatch):
    cfg, a, b = fixture(repeat=True, windows=2)
    states = media(monkeypatch, ['review', 'review'], ['ok', 'review'])
    plan, report = ns.choose(cfg, a, b)
    assert chosen(report)['winner'] == '复审'
    before = deepcopy(report['sections'])
    # Same number of confirmations and no new misses. The winning interval was lost.
    states['c'] = ['review', 'ok']
    with pytest.raises(ValueError, match='第 2 段.*伸手'):
        finish(cfg, plan, report)
    assert report['sections'] == before
    states['c'] = ['ok', 'review']
    finish(cfg, plan, report)
    assert all(row['screening']['stage'] == '已复核' for row in report['sections'])
    assert [i['final'] for i in chosen(report)['action_review']['items']] == ['已确认', '待核对']


def test_without_sequence_preserves_joint_choice(monkeypatch):
    cfg, a, b = fixture(repeat=True, windows=0)
    states = media(monkeypatch, ['review'], ['ok'])
    plan, report = ns.choose(cfg, a, b)
    states['c'] = states['a']
    finish(cfg, plan, report)
    sc = chosen(report)
    assert sc['winner'] == '初剪'
    assert not sc.get('action_review', {}).get('items')
