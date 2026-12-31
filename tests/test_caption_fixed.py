"""Regression coverage for fixed on-screen captions on both render paths."""
import copy

import numpy as np
import pytest
from PIL import Image

from backend import caption_fixed as fixed, caption_layout as layout, media, render
from backend import production, production_build as build, production_graphics as gfx, render_resume


def project(**style):
    return dict(width=1920, height=1080, fps=30, caption_size=48, audio_mode='timeline', voice_duration=0,
                captions=[dict(start=0, end=2, text='白天\nNAS 识别饮水机')],
                scenes=[dict(id='a', asset_id='v', source_in=0, frames=60)],
                assets=[dict(id='v', kind='video', path=__file__, width=1920, height=1080, duration=3)],
                caption_style=dict(fixed_baseline=True, **style))


@pytest.mark.parametrize('w,h', [(1920,1080), (3840,2160), (1080,1920), (720,406)])
def test_identical_baselines_even_across_wrapping_and_descenders(w,h):
    p=project(font_size=66, highlight_words=['饮水','AI'])
    p.update(width=w,height=h)
    cfg=fixed.Settings.from_project(p)
    assert cfg.baseline == round(h * .887)
    last='猫喝水 AI'
    row, top=fixed.layer(last, cfg)
    both, top2=fixed.layer('yg 饮水机\n'+last, cfg)
    a=np.zeros((h,w),np.uint8);b=a.copy()
    for strip, y, frame in [(row,top,a),(both,top2,b)]:
        x=(w-strip.width)//2
        frame[y:y+strip.height,x:x+strip.width] = np.asarray(strip)[:,:,3]
    # The upper row's descenders can extend into the resampling halo above
    # the lower row. Compare the whole visible lower row, through its tail.
    cut=np.where((a>32).any(axis=1))[0][0]
    assert np.any(b[:cut]>128) and np.any(a[cut:]>128)
    assert np.array_equal(a[cut:],b[cut:])
    # No change to glyph geometry when enabling or disabling keyword emphasis.
    plain=fixed.Settings.from_project({**p,'caption_style':{**p['caption_style'],'highlight_words':[]}})
    no_mark, no_mark_y=fixed.layer(last,plain)
    assert no_mark_y==top and np.array_equal(np.asarray(row)[:,:,3],np.asarray(no_mark)[:,:,3])
    pixels=np.array(row).astype(int)
    assert np.any((pixels[:,:,0]-pixels[:,:,2]>100)&(pixels[:,:,3]>160))


@pytest.mark.parametrize('preset', ['classic','clean','card','highlight'])
def test_regular_and_finishing_render_identical_position(preset):
    p=project(preset=preset,y=.82,highlight_words=['NAS','饮水机'])
    old=copy.deepcopy(p)
    model=build.timeline_plan(p)
    assert model['caption_style']==p['caption_style']
    production.validate(model,p)
    scene=model['scenes'][0]
    def paint(gaps=()):
        bundle=gfx.prepare(scene,model['captions'],gaps,caption_size=model['caption_size'],
                           caption_style=model['caption_style'])
        class Capture:
            def read(self):
                return True,np.zeros((1080,1920,3),np.uint8)
        return gfx.frame(scene,bundle,Capture(),20,1)
    plain=render._draw_caption(Image.new('RGB',(1920,1080)),p['captions'][0]['text'],
                               None,1920,1080,1,p['caption_style'],48)
    assert np.abs(paint().astype(int)-np.asarray(plain)).max()<=1
    assert not np.any(paint([[0,1]]))
    assert p==old


def test_preflight_does_not_shrink_or_clip_a_single_cue():
    p=project(font_size=66)
    p['captions'][0]['text']='水'*45+'NAS'
    cfg=fixed.Settings.from_project(p)
    parts,_=fixed.measure(p['captions'][0]['text'],cfg)
    assert len(parts)==2 and parts[-1][3]==0 and cfg.face.size==132
    p['captions'][0]['text']='水'*55
    err=next(x for x in media.validate_plan(p) if x.get('code')=='caption_overflow')
    assert '两行' in err['text'] and err['index']==0
    with pytest.raises(ValueError,match='两行'):
        production.validate(build.timeline_plan(p),p)
    p['captions'][0]['text']='一行\n二行'
    p['caption_style']['y']=.05
    assert '越出画面' in fixed.check(p,p['captions'])[0]['text']


def test_short_project_and_keyword_edge_cases():
    cfg=fixed.Settings.from_project(project(preset='clean',highlight_words=['a+b','NAS']))
    assert fixed.layer('！',cfg) is None
    parts,_=fixed.measure('A+B，NAS。',cfg)
    assert parts[0][2]==[(0,3),(4,7)]
    assert fixed.measure('运行 2.5G，17:26，Docker 3.10。',cfg)[0][0][0]=='运行 2.5G 17:26 Docker 3.10'
    assert fixed.measure('1234567890'*5,cfg)[0][-1][3]==0
    assert not layout.style_issues({'fixed_baseline':False})
    for style in ({'fixed_baseline':'yes'}, {'highlight_words':'NAS'}, {'highlight_words':[' ']},
                  {'highlight_words':['A']*65},{'highlight_words':['A'*65]}, {'highlight_words':[None]}):
        assert layout.style_issues(style)


def test_highlight_continues_after_auto_wrap_and_small_previews_scale():
    p=project(font_size=66,preset='highlight',highlight_words=['饮水机'])
    cfg=fixed.Settings.from_project(p)
    text='水'*23+'饮水机'
    parts,_=fixed.measure(text,cfg)
    assert parts[0][0].endswith('饮') and parts[1][0]=='水机'
    strip, y=fixed.layer(text,cfg)
    pixels=np.array(strip).astype(int)
    amber=(pixels[:,:,0]-pixels[:,:,2]>100)&(pixels[:,:,3]>160)
    cut=cfg.baseline-y-cfg.leading//2
    assert amber[:cut].any() and amber[cut:].any()
    p.update(width=320,height=180)
    p['caption_style']['font_size']=18
    small=fixed.Settings.from_project(p)
    assert small.face.size==small.size==6


def test_old_basis_preserved_and_opt_in_cached_separately(monkeypatch):
    p=project()
    old=copy.deepcopy(p);old.pop('caption_style')
    legacy={**old,'caption_style':{'fixed_baseline':False}}
    assert production.basis(old)==production.basis(legacy)!=production.basis(p)
    assert 'caption_style' not in build.timeline_plan(legacy)
    plan=build.timeline_plan(p)
    plan['dependencies']=[]
    monkeypatch.setattr(render_resume.render_engine,'profile',lambda: {})
    def key():
        return render_resume.key(plan,plan['scenes'][0],0,60,'frame')
    old_key=key()
    plan['caption_style']['y']=.80
    assert key()!=old_key
    assert 'y' not in p['caption_style']
