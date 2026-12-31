"""End-to-end contracts for editable cards, trims, collaborative edits, and animation."""
from copy import deepcopy
import shutil

import cv2
import numpy as np
import pytest

from backend import layer_doc, layer_effects as fx, layer_motion, layer_render


def scene(**options):
    settings=dict(kind='overlay',id='panel',start=2,end=17,x=100,y=50,w=80,h=40,
                  panel=fx.card(80,40,[fx.rect('底色',0,0,80,40,'#FF0000',5)]),
                  keyframes=[[0,0,-20,.9,0,.5,'out'],[12,0,0,1,0,1,'linear']])
    settings.update(options)
    return layer_doc.make(width=200,height=100,fps=30,frames=30,media={},items=[settings])


def operation(doc,mode='edit',**fields):
    return layer_doc.apply(doc,dict(version=doc['version'],action=mode,
                           ops=[dict(id='panel',op='set',fields=fields)]))


def test_card_presets_and_clock():
    for spec,n in [(fx.tip,4),(fx.detail,4),(fx.report,13)]:
        doc=scene(panel=spec())
        assert len(doc['items'][0]['panel']['parts'])==n
        image=fx.draw_panel(spec())
        assert image.getbbox() and image.mode=='RGBA'
    row=scene()['items'][0]
    assert layer_motion.shape(row,8)==pytest.approx([100,47.5,79,39.5,0])
    assert layer_motion._alpha(row,8)==.9375
    assert fx.sample([[2,5,0,1,0,1,'hold'],[10,10,0,1,0,1,'out']],9)[0]==5


def test_split_keeps_easing_across_boundary():
    doc=scene()
    split=layer_doc.apply(doc,dict(version=1,action='edit',
                        ops=[dict(id='panel',op='split',frame=9)]))
    left,right=split['items']
    trimmed=operation(doc,start=9)['items'][0]
    for n in range(2,17):
        r=left if n<9 else right
        assert layer_motion.shape(r,n)==layer_motion.shape(doc['items'][0],n)
        assert layer_motion._alpha(r,n)==layer_motion._alpha(doc['items'][0],n)
        if n>=9:assert layer_motion.shape(trimmed,n)==layer_motion.shape(r,n)


@pytest.mark.parametrize('params',[
    dict(panel={'parts':[]}),
    dict(panel=fx.card(50,50,[dict(kind='external',url='/photo')])),
    dict(panel=fx.card(50,50,[dict(fx.tip()['parts'][0],shadow='yes')])),
    dict(panel=fx.card(50,50,[dict(fx.detail()['parts'][0],font='/path')])),
    dict(keyframes=[[1,0,0,1,1,1,'smooth'],[1,0,0,1,0,.5,'linear']]),
    dict(keyframes=[[1,0,0,float('nan'),0,1,'linear']]),
    dict(keyframes=[[True,0,0,1,0,1,'linear']]),
    dict(keyframes=[[1,0,0,1,0,1,'ease']]),
    dict(source='missing'),
])
def test_validation(params):
    with pytest.raises(ValueError):
        operation(scene(),**params)


def test_card_edits_protected_against_rebase():
    doc=scene(panel=fx.detail())
    a,b=fx.detail(),fx.detail()
    a['parts'][0]['text']='饮水统计'
    b['parts'][0]['text']='饮水记录'
    plan=operation(doc,'propose',panel=a)
    assert not plan['proposals'][0]['conflicts']
    human=operation(plan,panel=b)
    assert human['proposals'][0]['conflicts']
    independent=operation(plan,x=106)
    assert not independent['proposals'][0]['conflicts']
    accept=layer_doc.apply(independent,dict(version=independent['version'],action='accept',
                           id=plan['proposals'][0]['id']))
    assert accept['items'][0]['panel']==a and accept['items'][0]['x']==106
    undo=layer_doc.apply(accept,dict(version=accept['version'],action='undo'))
    assert undo['items']==independent['items']


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'),reason='FFmpeg required')
def test_no_source_and_exact_render_window(tmp_path,monkeypatch):
    monkeypatch.setenv('AICUT_VIDEO_ENCODER','cpu')
    doc=scene()
    def render(d,a,b):
        path=tmp_path/'range.mp4'
        assert layer_render.render(d,{},path,a,b)['frames']==b-a
        video=cv2.VideoCapture(str(path))
        try:
            return np.asarray([video.read()[1] for _ in range(b-a)])
        finally:
            video.release()
    full=render(doc,0,20)
    assert full[:2].max()<20 and full[17:].max()<20
    assert full[14,50,100,2]>225
    assert np.abs(render(doc,6,16).astype(float)-full[6:16]).mean()<2
    changed=deepcopy(doc['items'][0]['panel'])
    changed['parts'][0]['color']='#00FF00'
    updated=operation(doc,panel=changed)
    assert render(updated,12,16)[2,50,100,1]>225
