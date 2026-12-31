import json

import pytest

from backend import advice_brief, agent_api, agent_v2, core, cut_safety
from test_edit_advice import timeline
from test_workbench import project


def shared(p, **options):
    args = dict(project_id=p['id'], section='edit_advice', **options)
    page = agent_api.execute('project_read', args, None)
    assert agent_v2.execute('project_inspect', args, None) == page
    assert len(core.dump(page)) <= 12_000
    assert len(json.dumps(page, ensure_ascii=False, indent=2)) + 1 <= 12_000
    return page


def test_two_agents_share_product_aliases_candidates_locks_and_music(timeline):
    p = timeline
    p['scenes'][0]['labels'][0]['primary'] = '存储盒'
    core.save_project(p)
    cut_safety.configure(p['id'], {'expected_revision': p['revision'], 'locks': {'dialogue': True, 'captions': True}})
    p = core.get_project(p['id'])
    assert shared(p)['early_shots'] == 0
    page = shared(p, query='NAS，存储盒', offset=1, limit=1)
    assert page['cut_locks'] == p['cut_locks'] and page['revision'] == p['revision']
    assert page['next_offset'] == 2 and page['early_shots'] == 1
    item, = page['items']
    assert item['text'] == p['captions'][1]['text']
    assert item['expected']['term'] == 'NAS' and item['expected']['expected'] == 6
    assert item['expected']['detail'] == '存储盒'
    assert item['expected']['reference'] >= 6
    assert item['shots'][0]['scene_id'] == p['scenes'][0]['id']
    assert item['evidence'][0]['kind'] == '标注'
    clip, = item['alternatives']
    assert (clip['asset_id'], clip['source_in'], clip['source_out']) == ('message', 0, 5)
    assert [s['index'] for s in page['score']['sections']] == [item['section']]
    assert 'sections' not in page['mix']
    assert core.get_project(p['id']) == p


def test_budget_paginates_json_without_lost_or_repeated_rows(timeline):
    p = timeline
    p['captions'] = [dict(start=i/10, end=(i+1)/10, text=f'收到日报 "{i}"\n' + '中文' * 75)
                     for i in range(80)]
    core.save_project(p)
    seen, offset = [], 0
    while True:
        page = shared(p, offset=offset, limit=100)
        assert page['offset'] == offset and page['total'] == len(p['captions'])
        assert page['items'] and len(page['items']) < len(p['captions'])
        assert all(r['section'] in {s['index'] for s in page['score']['sections']}
                   for r in page['items'])
        seen.extend((r['caption_index'], r['text']) for r in page['items'])
        if page['next_offset'] is None:
            break
        assert page['next_offset'] == offset + len(page['items'])
        offset = page['next_offset']
    assert seen == [(i, c['text']) for i, c in enumerate(p['captions'])]


def test_extra_checks_do_not_disappear_after_last_cue(timeline):
    p = timeline
    p['captions'] = p['captions'][-1:]
    p['scenes'][0]['labels'] = [dict(primary='NAS', start=i, end=i+0.5) for i in range(3)]
    # One distinct name per reveal, even when all three share the same shot.
    names = ['NAS', '显卡', '摄像头']
    p['captions'][0]['text'] = '、'.join(names)
    for name, label in zip(names, p['scenes'][0]['labels']):
        label['primary'] = name
    core.save_project(p)
    seen, offset = [], 0
    while True:
        page = shared(p, offset=offset, limit=1)
        assert len(page['items']) == int(offset == 0)
        assert page['next_offset'] is None
        assert page['extra_total'] == len(names)
        seen.extend(r['expected']['term'] for r in page['extra_checks'])
        offset = page['extra_next_offset']
        if offset is None:
            break
    assert sorted(seen) == sorted(names)


def test_oversized_caption_is_marked_and_preserves_real_index(timeline):
    timeline['captions'][1]['text'] = '一句超长中文字幕' * 2_000
    core.save_project(timeline)
    page = shared(timeline, offset=1, limit=1)
    row, = page['items']
    assert row['text_truncated'] and row['caption_index'] == 1
    assert row['text_chars'] == len(timeline['captions'][1]['text'])
    assert page['next_offset'] == 2


def test_no_caption_or_beyond_last_page_has_no_spurious_cursor(timeline):
    page = shared(timeline, offset=1000)
    assert not page['items'] and page['next_offset'] is page['extra_next_offset'] is None
    timeline['timing_estimated'] = True
    core.save_project(timeline)
    page = shared(timeline)
    assert not page['available'] and page['reason']
    assert page['items'] == page['extra_checks'] == page['score']['sections'] == []


def test_refuse_mixed_snapshots_and_inapplicable_filters(timeline):
    with pytest.raises(ValueError, match='query'):
        shared(timeline, kind='video')
    with pytest.raises(ValueError, match='版本'):
        advice_brief.page({**timeline, 'revision': timeline['revision'] + 1}, {})
