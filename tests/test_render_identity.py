import copy
import pytest
from backend import render_identity as identity, render_resume, runtime


def test_visual_fingerprint_ignores_agent_code_and_line_endings_but_not_render_code(tmp_path):
    for name in identity.MODULES:(tmp_path/name).write_bytes(b'example\n')
    versions={'pillow':'12','opencv':'5'}
    first=identity.fingerprint(tmp_path,versions)
    (tmp_path/'agent_runner.py').write_text('a new prompt')
    assert identity.fingerprint(tmp_path,versions)==first
    (tmp_path/identity.MODULES[0]).write_bytes(b'example\r\n')
    assert identity.fingerprint(tmp_path,versions)==first
    assert identity.fingerprint(tmp_path,{**versions,'pillow':'13'})!=first
    (tmp_path/'production_graphics.py').write_text('changed compositor')
    assert identity.fingerprint(tmp_path,versions)!=first
    (tmp_path/'label_renderer.py').unlink()
    with pytest.raises(FileNotFoundError):identity.fingerprint(tmp_path,versions)


@pytest.fixture
def plan(monkeypatch):
    from backend import render_engine
    monkeypatch.setattr(render_engine,'profile',lambda:{'codec':'test'})
    return {'scenes':[{}], 'captions':[
        {'start':0,'end':1,'text':'before'},
        {'start':1,'end':2,'text':'current'},
        {'start':2,'end':3,'text':'after'}],
        'audio':'mix-a.m4a','dependencies':[{'path':'font.ttf','mtime_ns':1},{'path':'mix-a.m4a','mtime_ns':2}]}


def key(plan):
    return render_resume.key(plan,{'start_frame':30,'end_frame':60},0,30,'base-sha')


def test_only_local_captions_invalidate_a_scene(plan):
    before=key(plan)
    q=copy.deepcopy(plan);q['captions'][0]['text']='changed before';q['captions'][2]['text']='changed after'
    assert key(q)==before
    q['captions'][1]['text']='changed in scene'
    assert key(q)!=before
    q=copy.deepcopy(plan);q['captions'][0]['end']=1.01
    assert key(q)!=before  # ceil -> a real visible frame overlaps this scene


def test_audio_remix_and_nonvisual_service_build_do_not_invalidate_pixels(plan,monkeypatch):
    before=key(plan)
    q=copy.deepcopy(plan);q['audio']='mix-b.m4a';q['dependencies'][-1]={'path':'mix-b.m4a','mtime_ns':999}
    monkeypatch.setattr(runtime,'BUILD_ID','agent-only-release')
    assert key(q)==before
    q['dependencies'][0]['mtime_ns']=2
    assert key(q)!=before
    q=copy.deepcopy(plan);q['caption_size']=55
    assert key(q)!=before


def test_local_suppression_and_privacy_still_invalidate(plan):
    before=key(plan)
    q=copy.deepcopy(plan);q['caption_suppression']=[[3,4]]
    assert key(q)==before
    q['caption_suppression']=[[1.25,1.5]]
    assert key(q)!=before
    assert render_resume.key(plan,{'start_frame':30,'end_frame':60,'redactions':{'regions':[{'x':.1}]}},0,30,'base-sha')!=before


def test_changed_visual_engine_and_base_always_invalidate(plan,monkeypatch):
    before=key(plan)
    assert render_resume.key(plan,{'start_frame':30,'end_frame':60},0,30,'changed-base')!=before
    monkeypatch.setattr(identity,'signature',lambda:'changed-engine')
    assert key(plan)!=before
