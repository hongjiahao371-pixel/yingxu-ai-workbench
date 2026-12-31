"""Regression cases drawn from a long-form hardware tutorial and caption-only edits."""
from copy import deepcopy

import pytest

from backend.cut_review import evaluate


def project(*texts):
    return {
        'fps': 30,
        'captions': [
            {'text': value, 'start': 2*i, 'end': 2*i+1.9}
            for i, value in enumerate(texts)
        ],
    }


def test_independent_of_caption_breaks_punctuation_and_storage_order():
    p = project('先给家里的', '摄像头接上网线，然后', '在 NAS 里打开', '监控中心')
    p['script'] = '标题：设备安装\n脚本\n先给家里的摄像头接上网线。\n（手部特写）\n然后在ＮＡＳ里打开监控中心。'
    p['captions'].reverse()
    snapshot = deepcopy(p)
    result = evaluate(p)
    assert result['matched_count'] == result['script_count'] == 2
    assert result['issues'] == [] and result['script_source'] == 'project'
    assert not result['audio_verified'] and not result['media_verified']
    assert p == snapshot


def test_order_without_take_ids_stable_coordinates_and_override():
    first = '先讲摄像头如何安装'
    next_line = '接着打开设备管理'
    last = '最后查看云端的报告'
    p = project(last, first, next_line)
    p['script'] = '旧版文稿应该保留'
    p['captions'].reverse()
    snapshot = deepcopy(p)
    result = evaluate(p, '\n'.join([first, next_line, last]))
    assert p == snapshot
    assert result['counts'] == {'order': 1}
    issue, = result['issues']
    assert (issue['script_start'], issue['script_end']) == (3, 3)
    assert issue['script_text'] == last == issue['text']
    assert issue['caption_indices'] == [2]
    assert (issue['start'], issue['end']) == (0, 1.9)
    assert result['script_source'] == 'provided'


def test_gap_only_between_strong_anchors_not_paraphrase():
    first, missing, last = '我家里有一只蓝猫', '它之前有过两次尿闭', '从此就开始关注它的饮水情况'
    script = '\n'.join([first, missing, last])
    r = evaluate(project(first, last), script)
    issue, = r['issues']
    assert issue['kind'] == 'missing'
    assert issue['script_text'] == missing and issue['script_start'] == 2
    assert issue['caption_indices'] == [0, 1]
    assert issue['start'] < 2 < issue['end']
    assert not evaluate(project(first, '之前生病进了两次医院', last), script)['issues']
    assert not evaluate(project(first), script)['issues']


def test_cues_in_same_line_different_breaks_and_adjacent_restart():
    script = '今天教大家搭建一套本地监控。'
    p = project('今天教大家', '今天教大家搭建一套本地监控')
    r = evaluate(p, script)
    assert r['counts'] == {'repeat': 1}
    issue, = r['issues']
    assert issue['caption_indices'] == [0, 1] and issue['script_text'] == script[:-1]
    assert '试听' in issue['note']
    p['voice_compilation'] = {'mapping': [
        {'intentional_repeat': True, 'reason': '示例对照', 'start': 2, 'end': 3.9}
    ]}
    assert not evaluate(p, script)['issues']


def test_repetition_in_one_caption_with_and_without_script():
    p = project('先接入摄像头，呃，先接入摄像头再启动程序。')
    assert evaluate(p)['counts'] == {'repeat': 1}
    assert evaluate(p)['script_source'] == 'none'
    assert not evaluate(p, '先接入摄像头。先接入摄像头再启动程序。')['issues']
    assert not evaluate(project('非常非常重要', '一行一行敲命令', '吃嘛嘛香', 'NAS NAS'))['issues']
    p = project('我真的很喜欢这里', '我真的很喜欢这里')
    p['captions'][1].update(start=14, end=15)
    assert not evaluate(p)['issues']


@pytest.mark.parametrize(('script', 'text'), [
    ('体重达到16斤的大蓝猫', '体重达到60斤的大蓝猫'),
    ('我会在这里部署Docker服务', '我会在这里部署Doker服务'),
    ('不能当成精确的饮水量', '能当成精确的饮水量'),
    ('我把系统接到摄像头上面', '我把系统接到显示器上面'),
])
def test_wording_substitutions_are_review_only(script, text):
    r = evaluate(project(text), script)
    assert r['counts'] == {'wording': 1}
    issue, = r['issues']
    assert issue['script_text'] == script and issue['text'] == text
    assert '试听' in issue['note']


def test_preserve_natural_speech_variations():
    p = project('你看它吃得很开心', '观察画面中有没有猫', '他每天都要喝水')
    assert not evaluate(p, '你看它吃的很开心。观察画面里有没有猫。它每天都要喝水。')['issues']


def test_early_label_only_at_active_interval_and_title_not_rendered():
    p = project('先说摄像头的安装', '打开手机看一下日报', '接下来聊聊NAS', '最后在Docker上部署')
    p['script'] = '。'.join(c['text'] for c in p['captions'])
    p['scenes'] = [
        {'id': 's0', 'frames': 30},
        {'id': 's1', 'frames': 210, 'asset_id': 'shot', 'title': 'Docker',
         'labels': [{'primary': 'NAS', 'start': .2, 'end': .8}],
         'hero_titles': [{'text': 'Docker', 'start': 5, 'end': 6}]},
    ]
    result = evaluate(p)
    assert result['counts'] == {'visual': 1}
    issue, = result['issues']
    assert issue['caption_indices'] == [0] and issue['expected_start'] == 4
    assert (issue['scene_id'], issue['asset_id'], issue['term']) == ('s1', 'shot', 'NAS')
    assert (issue['start'], issue['end']) == (1.2, 1.8)
    assert issue['script_text'] == p['captions'][0]['text']
    p['scenes'][1]['labels'][0].update(start=3, end=4)
    assert not evaluate(p)['issues']


def test_never_guess_unseen_term_or_report_normal_carryover():
    p = project('看看 NAS 有哪些特点', '它的性能不错', '还能带动本地检测', '我们继续看看 NAS')
    p['scenes'] = [
        {'id': 's0', 'frames': 60},
        {'id': 's1', 'frames': 120,
         'hero_titles': [{'text': 'NAS'}, {'text': '不曾提及的术语'}],
         'note': 'NAS'}
    ]
    assert not evaluate(p)['issues']


def test_production_overrides_asset_and_overlay_with_same_interval():
    p = project('今天来讲自动记录', '这是今天的日报', '讲讲摄像头', '最后连接 NAS')
    p['assets'] = [{'id': 'a', 'tags': ['NAS']}, {'id': 'b', 'description': '摄像头'}]
    p['scenes'] = [{'id': 's', 'frames': 60, 'asset_id': 'a',
                    'hero_titles': [{'text': 'NAS', 'opacity': 0}],
                    'overlays': [{'asset_id': 'b', 'start': .1, 'end': 1.7}]}]
    r = evaluate(p)
    assert [(i['term'], i['asset_id']) for i in r['issues']] == [('NAS', 'a'), ('摄像头', 'b')]
    p['production'] = {'plan': {'scenes': [{'scene_id': 's', 'editorial_labels': [{'primary': 'NAS'}]}]}}
    issue, = evaluate(p)['issues']
    assert issue['evidence'] == '标注'


def test_stale_overlay_and_deliberate_silences():
    p = project('Token费用太高了', '试着用本地识别', '钱包顶不住了')
    p['scenes'] = [{'id': 'a', 'frames': 120}, {'id': 'b', 'frames': 60, 'title': 'Token'}]
    issue, = evaluate(p)['issues']
    assert issue['expected_start'] == 0 and issue['term'] == 'Token'
    assert issue['start'] == 4 and '前面' in issue['note']
    p['scenes'][1]['title'] = ''
    p['scenes'][1]['note'] = 'Token'
    assert not evaluate(p)['issues']


def test_no_captions_no_claims():
    for p in ({}, {'captions': [{'start': 0, 'end': 1, 'text': '…'}]}, {'captions': [
            {'start': 1, 'end': 1, 'text': 'wrong'}, {'start': None, 'end': 5, 'text': 'invalid'}]}):
        r = evaluate(p, '有原稿，但还没有有效时间轴。')
        assert not r['available'] and not r['issues'] and r['reason']


def test_long_repetitive_template_with_unique_ids():
    lines = [f'演示第{i:05d}组设备的操作方法' for i in range(1200)]
    r = evaluate(project(*lines), '\n'.join(lines))
    assert r['matched_count'] == len(lines)
    assert not r['issues']


def test_swap_inside_a_single_script_paragraph_is_not_omission():
    p = project('先给摄像头接上电源', '每天将饮水报告发给我', '最好还能接入飞书', '周末再给我发送周报')
    r = evaluate(p, '先给摄像头接上电源。\n最好还能接入飞书，每天将饮水报告发给我。\n周末再给我发送周报。')
    assert r['counts'] == {'order': 1}
    issue, = r['issues']
    assert issue['script_start'] == 2
    assert {issue['start'], issue['expected_start']} == {2., 4.}


def test_repeated_script_joke_is_ambiguous_not_a_restart():
    punch = '我的钱包实在是有点顶不住啊'
    p = project('这种做法花费太高了', punch, '电费账单越来越高', punch, '我们再想一个低功耗的办法')
    script = '\n'.join(c['text'] for c in p['captions'])
    r = evaluate(p, script)
    assert r['matched_count'] == 3
    assert r['issues'] == []


def test_actual_clock_conflicts_and_deduplication():
    p = {'fps': 30000/1001, 'captions': [
            {'start': 47.281, 'end': 50.15, 'text': '每天将饮水信息报告发送给我'},
            {'start': 60.594, 'end': 62.1, 'text': '将其接入家里的绿联 NAS'},
            {'start': 74.241, 'end': 77.210, 'text': '这种方法消耗的 Token 实在是太多'},
            {'start': 77.377, 'end': 80.314, 'text': '我的钱包有点顶不住啊'}],
         'assets': [{'id': 'a', 'description': 'NAS'}],
         'scenes': [{'id': 'a', 'frames': 1444},
                    {'id': 'b', 'asset_id': 'a', 'frames': 84, 'labels': [{'primary': 'NAS'}]},
                    {'id': 'c', 'frames': 809},
                    {'id': 'd', 'frames': 73, 'labels': [{'primary': 'Token'}]}]}
    r = evaluate(p)
    assert r['counts'] == {'visual': 2}
    assert [x['expected_start'] for x in r['issues']] == [60.594, 74.241]
    assert [x['term'] for x in r['issues']] == ['NAS', 'Token']
    assert [x['start'] for x in r['issues']] == pytest.approx([48.181467, 77.9779])
