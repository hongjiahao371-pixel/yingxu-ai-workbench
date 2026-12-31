"""Synthetic per-window reports, with no shared media or saved project data."""
from copy import deepcopy
import json
import runpy
import sys

import pytest

from backend.revision_review import digest
import yingxu_action_review as cli


def pair():
    goals = [dict(range=[0, 60], text='环境', roles=['room'])]
    goals.extend(dict(range=[i, i+30], sequence=True, text='饮水', roles=['drink']) for i in (0, 30))
    schema = dict(edition=38, fps=30, units=[dict(frames=60, sight=goals)],
                  content_bank=dict(rows=[dict(name='低头喝水', roles=['drink'])]))

    def content(last):
        windows = [dict(start=0, end=30, text='饮水', state='ok'),
                   dict(start=30, end=60, text='饮水', state=last)]
        runs = [dict(start=i+2, end=i+25, subject='低头喝水', clear=3,
                     confirmed=True, active=True, count=4) for i in (0, 30) if i == 0 or last == 'ok']
        return dict(action_windows=windows, missed=['饮水'] if last == 'short' else [],
                    samples=8, cue_hits=[0], flags=[], conflicts=0, temporal=dict(runs=runs))

    final = dict(hash='final', penalty=4, blocked=False, content=content('short'))
    candidates = [dict(final, name='初剪', hash='draft', content=content('short')),
                  dict(name='复审', hash='alternative', penalty=0, blocked=False, content=content('ok'))]
    sc = dict(winner='初剪', candidates=candidates, guard=[], final=final)
    report = dict(verified=True, engine='0.38', schema=digest(schema), video='final',
                  sections=[dict(screening=sc)])
    return schema, report, sc


def test_only_the_missing_interval_is_reported():
    schema, report, _ = pair()
    before = deepcopy(report)
    result = cli.inspect(schema, report)
    assert report == before and not result['modified']
    item, = result['pending']
    assert (item['frame'], item['end'], item['reason']) == (30, 60, '证据不足')
    assert item['compare'] == dict(name='复审', sha256='alternative', start=32, end=55, subject='低头喝水')


def test_review_does_not_require_a_specific_flag_message():
    schema, report, sc = pair()
    final = sc['final']['content']
    final['missed'] = []
    final['action_windows'][1]['state'] = 'review'
    item, = cli.inspect(schema, report)['pending']
    assert item['frame'] == 30 and item['reason'] == '待核对'


def test_unconfigured_bank_lists_all_intervals_for_manual_review():
    schema, report, sc = pair()
    del schema['content_bank']
    report['schema'] = digest(schema)
    for entry in [sc['final'], *sc['candidates']]:
        entry['content'] = dict(samples=0, flags=[], missed=[], cue_hits=[], conflicts=0)
    items = cli.inspect(schema, report)['pending']
    assert [(i['frame'], i['end']) for i in items] == [(0, 30), (30, 60)]
    assert all(i['compare'] is None and '人工核对' in i['reason'] for i in items)


@pytest.mark.parametrize('reason', [
    'review', 'lost_action', 'outside', 'static', 'brief', 'unclear', 'wrong_role',
    'guard', 'blocked', 'conflicts', 'lost_cue', 'penalty', 'no_samples',
])
def test_no_suggestion_without_independent_safe_evidence(reason):
    schema, report, sc = pair()
    other = sc['candidates'][1]
    alt = other['content']
    run = alt['temporal']['runs'][1]
    if reason == 'review':
        alt['action_windows'][1]['state'] = 'review'
    elif reason == 'lost_action':
        alt['action_windows'][0]['state'] = 'review'
    elif reason == 'outside':
        alt['temporal']['runs'].pop()
    elif reason == 'static':
        run['active'] = False
    elif reason == 'brief':
        run['end'] = 38
    elif reason == 'unclear':
        run['clear'] = 0
    elif reason == 'wrong_role':
        run['subject'] = '离开'
    elif reason == 'guard':
        sc['guard'] = ['保护']
    elif reason == 'blocked':
        other['blocked'] = True
    elif reason == 'conflicts':
        alt['conflicts'] = 1
    elif reason == 'lost_cue':
        alt['cue_hits'] = []
    elif reason == 'penalty':
        other['penalty'] = 5
    elif reason == 'no_samples':
        alt['samples'] = 0
    item, = cli.inspect(schema, report)['pending']
    assert item['compare'] is None


@pytest.mark.parametrize('damage', ['missing', 'shifted', 'reordered', 'bad_state', 'bad_type'])
def test_malformed_windows_do_not_fall_back_to_text(damage):
    schema, report, sc = pair()
    alt = sc['candidates'][1]['content']
    if damage == 'missing':
        del alt['action_windows']
    elif damage == 'shifted':
        sc['final']['content']['action_windows'][0]['end'] -= 1
    elif damage == 'reordered':
        alt['action_windows'].reverse()
    elif damage == 'bad_state':
        alt['action_windows'][0]['state'] = 'unsure'
    elif damage == 'bad_type':
        alt['samples'] = '0'
    with pytest.raises(ValueError, match='动作'):
        cli.inspect(schema, report)


def test_cli_wrapped_report_and_invalid_input(tmp_path, monkeypatch):
    schema, report, sc = pair()
    config, record, output = (tmp_path / name for name in ('schema.json', 'checked.json', 'actions.json'))
    config.write_text(json.dumps(schema), encoding='utf-8-sig')
    record.write_text(json.dumps(dict(report=report)), encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', [cli.__file__, '--schema', str(config), '--record', str(record),
                                      '--out', str(output)])
    runpy.run_path(cli.__file__, run_name='__main__')
    assert json.loads(output.read_text(encoding='utf-8')) == cli.inspect(schema, report)
    sc['final']['content']['action_windows'].clear()
    record.write_text(json.dumps(report), encoding='utf-8')
    invalid = tmp_path / 'invalid.json'
    monkeypatch.setattr(sys, 'argv', [*sys.argv[:-1], str(invalid)])
    with pytest.raises(SystemExit) as err:
        runpy.run_path(cli.__file__, run_name='__main__')
    assert err.value.code == 2 and not invalid.exists()
