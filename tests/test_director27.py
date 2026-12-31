"""Offline director workflow, including actual submitted preview jobs on tiny synthetic clips."""
import json
from pathlib import Path
import shutil
import time

import av
import numpy as np
import pytest

from backend import core, cut_safety, director, director_evidence, render
from backend.intelligence import make_scene


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(core, 'DATA', tmp_path)
    monkeypatch.setattr(core, 'api_key', lambda: '')
    monkeypatch.setenv('AICUT_VIDEO_ENCODER', 'cpu')
    core.init()
    assets, scenes, cues = [], [], []
    for i, text in enumerate(('点击安装按钮', '查看操作界面', '查看最终状态')):
        path = tmp_path / f'clip{i}.mp4'
        with av.open(str(path), 'w') as out:
            stream = out.add_stream('mpeg4', rate=12)
            stream.width, stream.height, stream.pix_fmt = 320, 180, 'yuv420p'
            for n in range(24):
                img = np.full((180, 320, 3), 30, np.uint8)
                img[:, :, i] = 180
                img[40:80, n*8:n*8+40] = 230
                out.mux(stream.encode(av.VideoFrame.from_ndarray(img, format='rgb24')))
            out.mux(stream.encode())
        assets.append(dict(id=f'a{i}', path=str(path), name=path.name, kind='video',
                           fingerprint=core.fingerprint(path), duration=2, has_audio=False))
        scenes.append(make_scene(dict(text=text, frames=18), f'a{i}', id=f's{i}'))
        cues.append(dict(start=i*1.5, end=(i+1)*1.5, text=text))
    return core.create_project('临时审片', width=320, height=180, fps=12, auto_sfx=False,
             audio_mode='timeline', script=''.join(x['text'] for x in cues),
             scenes=scenes, captions=cues, assets=assets,
             director_briefs=[dict(first=i, last=i) for i in (1, 2, 3)],
             cut_locks={k: True for k in cut_safety.TARGETS})


@pytest.fixture
def quick(project, monkeypatch):
    monkeypatch.setattr(director_evidence, 'inspect_timeline',
                        lambda p, start, end: dict(times=[start], warnings=[], metrics={}))
    return project


def call(p, action, **kwargs):
    return director.execute(p['id'], action, {'expected_revision': p['revision'], **kwargs})


def inspect_section(p, index):
    section = call(p, 'plan')['sections'][index]
    sheet = call(p, 'inspect', section_id=section['id'])
    return dict(section_id=section['id'], packet_id=sheet['packet_id'])


def annotate(p, index):
    return call(p, 'observe', **inspect_section(p, index), scene_id=f's{index}',
                observation=f'第{index}种安装步骤，点击安装按钮', reusable=True)


def revise(p, packet):
    return call(p, 'review', **packet, verdict='revise',
                reason='需要展示完整的安装动作')['sections'][0]


def wait_for_preview(result):
    job_id, pid = result['job_id'], result['project_id']
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        # Wait for the worker's finally block too, before restoring the temporary DB.
        if job_id not in core.TASKS:
            job = next(j for j in core.job_list(pid) if j['id'] == job_id)
            assert job['status'] == 'done', job['message']
            assert job['progress'] == 100 and pid not in core.PROJECT_TASKS
            preview = json.loads(job['result'])
            proof = json.loads((core.project_dir(pid) / 'director_preview.json').read_text('utf8'))
            assert proof['export_id'] == preview['id'] and proof['needs_human_review']
            assert proof['times'] and proof['metrics']['sampled_frames'] > 0
            assert Path(preview['path']).is_file() and preview['kind'] == '片段预览'
            assert json.loads(Path(preview['quality']).read_text('utf8'))['full_decode']
            return core.get_project(pid)
        time.sleep(.025)
    core.cancel_job(job_id)
    pytest.fail('局部渲染任务未在限时内完成')


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe') and render.FONT.is_file()),
                    reason='Requires local FFmpeg, ffprobe and the renderer font')
def test_two_rounds_with_real_render_and_inspection(project):
    # Fail promptly if a future non-reentrant lock would deadlock nested core.submit.
    with core.TASK_LOCK:
        assert core.TASK_LOCK.acquire(blocking=False)
        core.TASK_LOCK.release()
    p = project
    assert call(p, 'plan')['summary']['total'] == 3
    annotate(p, 1)
    annotate(p, 2)
    for n in (1, 2):
        packet = inspect_section(p, 0)
        section = revise(p, packet)
        assert section['status'] == 'issue' and section['round'] == n-1
        candidate = section['candidates'][0]
        assert candidate['parts'][0]['asset'] == f'a{n}'
        preview = call(p, 'preview', **packet, candidate_id=candidate['id'])
        assert preview['times'] and preview['sheet']
        assert len(core.list_projects()) == n and len(core.job_list()) == n-1
        result = call(p, 'auto', **packet)
        draft = wait_for_preview(result)
        assert result['round'] == n and draft['id'] != p['id']
        assert draft['director_parent']['project_id'] == p['id']
        assert draft['director_parent']['candidate_id'] == candidate['id']
        assert draft['scenes'][0]['asset_id'] == f'a{n}'
        assert draft['scenes'][1:] == project['scenes'][1:]
        assert sum(s['frames'] for s in draft['scenes']) == 54
        assert all(cut_safety._value(project, k) == cut_safety._value(draft, k) for k in cut_safety.TARGETS)
        assert core.get_project(p['id']) == p
        p = draft
    packet = inspect_section(p, 0)
    final = revise(p, packet)
    assert final['round'] == 2 and not final['candidates']
    assert any('两轮' in note for note in final['findings'])
    with pytest.raises(ValueError, match='候选'):
        call(p, 'auto', **packet)
    assert len(core.list_projects()) == 3 and len(core.job_list()) == 2


@pytest.mark.parametrize('flag', ['locked', 'audio_enabled'])
def test_protected_shot_cannot_be_a_target_or_a_donor(quick, flag):
    quick['scenes'][0][flag] = True
    core.save_project(quick)
    annotate(quick, 1)
    packet = inspect_section(quick, 0)
    with pytest.raises(ValueError, match='复用'):
        call(quick, 'observe', **packet, scene_id='s0', observation='点击安装按钮', reusable=True)
    assert not revise(quick, packet)['candidates']
    with pytest.raises(ValueError, match='候选'):
        call(quick, 'auto', **packet)
    assert len(core.list_projects()) == 1 and not core.job_list()


def test_reject_stale_revision_packet_and_changed_media(quick):
    with pytest.raises(ValueError, match='版本'):
        call(quick, 'plan', expected_revision=1)
    old = inspect_section(quick, 0)
    current = inspect_section(quick, 0)
    with pytest.raises(ValueError, match='证据'):
        revise(quick, old)
    annotate(quick, 1)
    with pytest.raises(ValueError, match='证据'):
        revise(quick, current)
    packet = inspect_section(quick, 0)
    assert revise(quick, packet)['candidates']
    Path(quick['assets'][1]['path']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='证据'):
        call(quick, 'auto', **packet)
    assert not call(quick, 'plan')['sections'][0]['candidates']
    assert len(core.list_projects()) == 1 and not core.job_list()


def test_no_automatic_change_without_issue_or_valid_interval(quick):
    annotate(quick, 1)
    packet = inspect_section(quick, 0)
    with pytest.raises(ValueError, match='问题段'):
        call(quick, 'auto', **packet)
    assert revise(quick, packet)['candidates']
    with pytest.raises(ValueError, match='候选'):
        call(quick, 'preview', **packet, candidate_id='not-a-candidate')
    with pytest.raises(ValueError, match='范围'):
        call(quick, 'observe', **packet, scene_id='s2', observation='可见点击安装动作', reusable=True)
    assert core.get_project(quick['id']) == quick and not core.job_list()


def test_candidate_needs_samples_inside_replacement(quick, monkeypatch):
    annotate(quick, 1)
    packet = inspect_section(quick, 0)
    assert revise(quick, packet)['candidates']
    # The first returned timestamp belongs to the next shot, exactly at the cut.
    monkeypatch.setattr(director_evidence, 'inspect_timeline',
                        lambda p, start, end: dict(times=[end], warnings=[], metrics={}))
    with pytest.raises(ValueError, match='替换区间'):
        call(quick, 'auto', **packet)
    assert len(core.list_projects()) == 1 and not core.job_list()


def test_local_evidence_cannot_grant_delivery_approval(quick):
    args = inspect_section(quick, 0)
    with pytest.raises(ValueError, match='原片参考'):
        call(quick, 'review', **args, verdict='pass', reason='仅看到了时间线素材')
    revise(quick, args)
    result = annotate(quick, 2)
    assert result['sections'][0]['review']['verdict'] == 'revise'
    manual = result['sections'][0]['review']
    data = dict(expected_revision=quick['revision'], verdict='pass', reason='模型认为动作可见', **inspect_section(quick, 0))
    result = director.execute(quick['id'], 'review', data, 'agent')
    assert result['sections'][0]['review'] == manual
    data.update(**inspect_section(quick, 1))
    result = director.execute(quick['id'], 'review', data, 'vision')
    assert result['sections'][1]['review']['verdict'] == 'uncertain'


def test_new_export_required_and_review_survives_unrelated_changes(quick, monkeypatch):
    def mock_export(*a, **kw):
        return dict(times=[0.5], warnings=[], metrics={})
    monkeypatch.setattr(director_evidence, 'inspect', mock_export)
    def add(i):
        quick['exports'].append(dict(id=f'e{i}', kind='片段预览', path=quick['assets'][i]['path'],
                                     start=1.5*i,duration=1.5,revision=quick['revision']))
        core.save_project(quick)
    add(0)
    call(quick,'review', **inspect_section(quick,0), verdict='pass',reason='已确认当前预览清晰')
    add(1)
    assert call(quick,'plan')['sections'][0]['status']=='ok'
    Path(quick['assets'][0]['path']).write_bytes(b'changed')
    assert call(quick,'plan')['sections'][0]['review'] is None


def test_director_agent_scope_and_opt_in(project, monkeypatch):
    from backend import agent_api, agent_runner
    import threading
    args=dict(project_id=project['id'],expected_revision=project['revision'])
    res=agent_api.execute('director_plan',{**args,'limit':1},None)
    assert len(res['sections'])==1 and res['summary']['total']==3
    args['section_id']=res['sections'][0]['id']
    read=agent_api.execute("director_inspect",args,None)
    assert read['sheet'] and read['times']
    run=dict(project_id=project['id'],allow_vision=False,request_limit=1,requests=0)
    def review():
        return director.agent_result('director_inspect',args,read,run,threading.Event())
    def forbidden(*a,**kw):pytest.fail('Unexpected vision request')
    monkeypatch.setattr(agent_runner,'model_step',forbidden)
    no=review()
    assert no['review_status']=='extracted_only' and 'sheet' not in no and 'shots' not in no
    run.update(allow_vision=True,requests=1)
    assert review()['review_status']=='extracted_only'
    run['requests']=0
    monkeypatch.setattr(agent_runner,'model_step',lambda *a,**k:dict(content='{"frame":0,"verdict":"pass","reason":"模拟查看开场镜头"}'))
    assert review()['status']!='ok'
    monkeypatch.setattr(agent_runner,'model_step',lambda *a,**k:dict(content='{"frame":200,"verdict":"revise","reason":"看不到对应的操作"}'))
    assert review()['review_status']=='invalid'
    def names(scope):return [t['function']['name'] for t in agent_runner.tool_defs(scope)]
    assert 'director_repair' in names('full') and 'director_repair' not in names('inspect')


def test_lead_in_is_contiguous_and_excludes_protected_or_occupied_intervals(project):
    from backend import director_plan as dp
    p=project
    p['captions'][0]['text']='再看靠近水面的状态'
    p['captions'][1]['text']='结合连续画面'
    p['scenes'][1]['source_in']=2
    p['assets'][1]['duration']=4
    section=dict(start=0,end=3,first=1,last=2,kind='连续判断',round=1)
    rows=list(dp.clock(p))[:2]
    records=[dict(asset='a0',start=0,end=1.5,observation='喂食器前方',reusable=False),
             dict(asset='a1',start=0,end=2,observation='探头接近水面',reusable=True),
             dict(asset='a1',start=2,end=4,observation='低头连续喝水',reusable=True)]
    notes,missing=dp.changes(p,section,rows,records)
    assert missing==rows[:1]
    def opts():return dp.options(p,section,rows,records,missing)
    part=opts()[0]['parts'][0]
    assert part['source_in']==.5 and part['source_in']+part['frames']/p['fps']==2
    p['scenes'][1]['locked']=True
    assert not opts()
    p['scenes'][1]['locked']=False
    p['scenes'][2]['asset_id']='a1'
    assert not opts()
    p['scenes'][2]['asset_id']='a2'
    records[1]['end']=1.99
    assert not opts()
