from copy import deepcopy

from backend.context_link import apply, claim


def shot(key, count=60, start=0, speed=1):
    return [key, start, count, speed, 'still', 'cut']


def label(text, a=0, b=30):
    return [a, b, 'TL', 'tag', text]


def case():
    cfg = dict(fps=30, assets=dict(
        sip=dict(roles=['drinking'], role_bounds={'drinking': [2, 5]}),
        rest=dict(roles=['idle', 'contrast'], role_bounds={'idle': [0, 1.5]},
                  moments=[[0, 1.5, '起身走开，无持续饮水']]),
        head=dict(roles=['portrait'], moments=[[1, 2, '猫回头']]),
        msg=dict(roles=['message'], reading=True),
        card=dict(roles=['contact'])))
    seg = dict(shots=[shot('sip', 60, 1, 2), shot('rest')], labels=[], fx=[])
    return cfg, dict(frames=120, cues=[]), seg


def test_negation_and_roles():
    for word in ['没有喝水', '未持续饮水', '未喝水', '并非在喝水', '不算喝水', '无连续饮水', '反例', '路过']:
        assert 'idle' in claim(word) and 'drinking' not in claim(word)
    assert not claim('饮水机') and not claim('饮水信息报告')
    assert claim('正在饮水') == {'drinking'}
    assert claim('进食') == {'feeding'}
    assert claim('RTX 5080 16G') == {'contact'}


def test_bounds_rate_independent_and_locked():
    cfg, u, s = case()
    s.update(labels=[label('喝水'), label('未饮水', 55, 115)], fx=[[0, 'water']])
    orig = deepcopy((cfg, u, s))
    result, notes = apply(cfg, u, s, s)
    assert (cfg, u, s) == orig
    assert result['labels'] == [label('喝水', 15, 45), label('未饮水', 60, 105)]
    assert result['fx'] == [[15, 'water']]
    assert {e['action'] for e in notes} == {'move'}
    assert apply(cfg, u, s, result) == (result, [])
    assert apply(cfg, dict(u, locked=True), s, result) == (s, [])


def test_specific_moment_and_reading():
    cfg, u, s = case()
    s.update(shots=[shot('head'), shot('msg')], labels=[label('回头'), label('路过', 60, 100)],
             fx=[[50, 'chime'], [98, 'water']])
    result, _ = apply(cfg, u, s, s)
    assert result['labels'] == [label('回头', 30, 60)]
    assert result['fx'] == [[60, 'chime']]


def test_cut_pause_and_wish():
    cfg, u, s = case()
    u['cues'] = [[0, 50, '希望能推送消息'], [50, 120, '再来个月报']]
    s['fx'] = [[9, 'chime'], [60, 'swish'], [102, 'tap']]
    new = dict(s, shots=[shot('sip', 80), shot('rest', 40)])
    result, notes = apply(cfg, u, s, new)
    assert result['fx'] == [[9, 'chime'], [80, 'swish'], [102, 'tap']]
    assert any(n['action'] == 'review' for n in notes)


def test_collision_read_time_and_budget():
    cfg, u, s = case()
    s.update(labels=[label('喝水', 10, 12), label('说明', 15, 55)], fx=[[0,'tap'],[2,'tap'],[35,'tap'],[65,'tap'],[100,'tap']])
    result, _ = apply(cfg, u, s, s)
    assert result['labels'] == [label('说明', 15, 55)]
    assert len(result['fx']) == 3


def test_recorded_contact_and_number():
    cfg, u, s = case()
    u.update(events=[['card', 1, 30, '5080'], ['card', 2, 60, '5090']], recorded_events=True)
    s.update(shots=[shot('card', 120)], labels=[label('5080 16G', 0, 75)], fx=[[30,'tap']])
    out, _ = apply(cfg, u, s, s)
    assert out['shots'] == s['shots']
    assert out['labels'] == [label('5080 16G', 30, 60)]
    assert out['fx'] == []


def test_explicit_sound_confirmation_wins_over_recut():
    cfg, u, s = case()
    s.update(fx=[[9, 'water']], confirmed_fx=[[9, 'water']])
    new = dict(s, fx=[[10, 'tap']])
    result, _ = apply(cfg, u, s, new)
    assert result['fx'] == [[9, 'water']]
    assert result['fx'] is not s['fx']
