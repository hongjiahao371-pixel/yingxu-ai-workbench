"""0.51 direct-source and non-destructive tracking integration."""
import subprocess
from pathlib import Path
import time
import pytest
from PIL import Image
from backend import core, layer_native, layer_doc, layer_store as store, media
from backend.intelligence import make_scene


@pytest.fixture
def take(tmp_path,monkeypatch):
    monkeypatch.setattr(core,'DATA',tmp_path)
    core.init()
    file=tmp_path/'test.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=320x180:r=30:duration=1',
                    '-f','lavfi','-i','sine=frequency=390:duration=1','-c:v','libx264','-pix_fmt','yuv420p',
                    '-threads','2','-c:a','aac',file],check=True)
    return file


def dispatch(pid,cmd,version,**extra):
    out=store.change(pid,dict(action=cmd,version=version,**extra))
    for _ in range(800):
        if not out.get('task') or out['task']['state']!='running':break
        time.sleep(.05)
        out=store.state(pid)
    if out.get('task'):assert out['task']['state']=='done',out['task']
    return out


def test_start_import_and_original_reference(take):
    pid=core.create_project('直接起剪',width=320,height=180,fps=30)['id']
    out=dispatch(pid,'prepare',0,direct=True,path=str(take))
    assert out['doc']['direct'] and len(out['doc']['items'])==2
    item=out['doc']['media']['take']
    assert 'original' not in item and item['frames']==30
    folder=item['url'].split('/')[-2]
    assert store.media_file(pid,folder,'take')==take
    assert not list(core.project_dir(pid).rglob('picture.mp4'))
    with pytest.raises(ValueError):
        store.media_file(pid,folder,'../test.mp4')
    logo=take.with_suffix('.png')
    Image.new('RGBA',(40,32),(212,11,42,150)).save(logo)
    doc=dispatch(pid,'import',1,path=str(logo))['doc']
    key=next(k for k,v in doc['media'].items() if v['kind']=='image')
    ops=[dict(op='add',item=dict(id='fx1',kind='overlay',source=key,start=2,end=17,fadeIn=5)),
         dict(op='add',item=dict(kind='grade',start=0,end=27,saturation=.8))]
    dispatch(pid,'edit',2,ops=ops)
    logo.unlink()
    result=dispatch(pid,'render',3,start=19,end=28)
    assert result['renders'][-1]['frames']==9
    with pytest.raises(ValueError,match='离线'):
        store.media_file(pid,folder,key)
    assert len(dispatch(pid,'undo',3)['doc']['items'])==2


def test_original_clips_and_png(take):
    logo=take.with_suffix('.png')
    Image.new('RGBA',(50,50),(25,230,10,160)).save(logo)
    a=dict(kind='video',id='s',path=str(take),name='原始文件',grade='none',lut='',**media.probe(take))
    b=dict(kind='image',id='p',path=str(logo),name='图层')
    scenes=[make_scene(dict(frames=12,text=''),a['id'],.1,fit='cover',speed=1,audio_enabled=False,zoom=1,labels=[])]
    scenes[0].update(overlays=[dict(asset_id='p',x=.1,y=.1,w=.2,h=.2,opacity=.7)],saturation=.9)
    p=core.create_project('普通导入',width=320,height=180,fps=30,assets=[a,b],scenes=scenes,voice_duration=.4,audio_mode='timeline',auto_sfx=False)
    data=dispatch(p['id'],'prepare',0,direct=True)
    v=next(i for i in data['doc']['items'] if i['kind']=='video')
    assert v['offset']==3
    assert {i['kind'] for i in data['doc']['items']}=={'video','overlay','grade'}
    assert dispatch(p['id'],'render',1)['renders'][-1]['frames']==12


def test_track_split_move_rebase():
    ring=dict(kind='ring',id='oval',x=40,y=44,w=60,h=60,start=2,end=7,
              track=[[40+i,44,60,60,0,1] for i in range(5)],arcs=[[12,300+i] for i in range(5)])
    doc=layer_doc.make(width=160,height=90,fps=30,frames=20,media={},items=[ring],direct=True)
    def apply(cmd,**kw):
        nonlocal doc
        doc=layer_doc.apply(doc,dict(action=cmd,version=doc['version'],**kw))
    apply('edit',ops=[dict(op='split',frame=4,id='oval')])
    a,b=doc['items']
    assert a['track']+b['track']==ring['track'] and b['arcs']==ring['arcs'][2:]
    assert b['x']==42
    apply('edit',ops=[dict(op='set',id=b['id'],fields=dict(x=60))])
    assert doc['items'][1]['track'][-1][0]==62
    apply('propose',ops=[dict(op='set',id=b['id'],fields=dict(track=[]))])
    assert doc['proposals'][0]['conflicts']
    apply('undo');apply('undo')
    assert doc['items'][0]['track']==ring['track']


def test_pending_move_respects_later_tracking():
    ring=dict(kind='ring',id='oval',x=40,y=44,w=60,h=60,start=2,end=7)
    doc=layer_doc.make(width=160,height=90,fps=30,frames=20,media={},items=[ring],direct=True)
    def change(doc,action,**fields):
        op=dict(op='set',id='oval',fields=fields)
        return layer_doc.apply(doc,dict(action=action,version=doc['version'],ops=[op]))
    plan=change(doc,'propose',x=60)
    tracked=change(plan,'edit',track=[[40+i,44,60,60,0,1] for i in range(5)])
    assert tracked['proposals'][0]['conflicts']
    assert tracked['items'][0]['x']==40
    assert not change(plan,'edit',y=50)['proposals'][0]['conflicts']


def test_source_mutation_and_version(take):
    ref=layer_native.reference(take)
    assert layer_native.resolve(ref)==take
    second=take.parent/'replacement.mov'
    second.write_bytes(b'not original')
    with pytest.raises(ValueError):
        layer_native.resolve(dict(ref,original=str(second)))
