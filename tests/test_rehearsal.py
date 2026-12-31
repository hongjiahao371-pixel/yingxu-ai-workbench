import pytest,json,cv2,numpy as np
from backend import rehearsal as r

def sample(p):
    for k,val in zip('ab',[(120,140,152),(180,181,180)]):
        (p/f'{k}.jpg').write_bytes(cv2.imencode('.jpg',np.full((16,20,3),val,np.uint8))[1].tobytes())
    f=p/'questions.json'
    f.write_text(json.dumps([dict(id='localID',category='color',gold='B',prompt='选更中性的画面',reason='internalReason',roi=[0,0,12,12],options=dict(A='a.jpg',B='b.jpg'))]),'utf8')
    return f
cfg=dict(base_url='https://example.invalid/v1',vision=True,vision_model='QA')
def test_two_orders_no_leaks(tmp_path):
    f=sample(tmp_path);pack=r.prepare(f,True)
    raw=r.prepare(f);info=r.preview(pack,cfg)
    assert info['suite']==raw['suite'] and info['confirm']!=r.preview(raw,cfg)['confirm']
    seen=[]
    def send(conf,messages,vision):
        data=json.dumps(messages)
        assert all(k not in data for k in ['localID','internalReason','a.jpg','b.jpg','gold',str(tmp_path)])
        assert 'RGB' in data and vision
        seen.append(data)
        return {'content':json.dumps({'1':'BA'[len(seen)-1]})},{'total_tokens':3,'unsafe':'bad'}
    dest=tmp_path/'test.json'
    with pytest.raises(ValueError):r.trial(pack,dict(cfg,vision_model='ZZ'),info['confirm'],dest,send)
    assert not dest.exists() and not seen
    report=r.trial(pack,cfg,info['confirm'],dest,send)
    assert report['cases'][0]['picks']==['B','B'] and seen[0]!=seen[1] and 'bad' not in dest.read_text('utf8')
    with pytest.raises(ValueError):r.trial(pack,cfg,info['confirm'],dest,send)
def test_halt_once(tmp_path):
    p=r.prepare(sample(tmp_path));dest=tmp_path/'out.json';seen=[]
    def fail(*a,**kw):
        seen.append(1)
        raise ValueError('private')
    with pytest.raises(ValueError):r.trial(p,cfg,r.preview(p,cfg)['confirm'],dest,fail)
    assert seen==[1] and 'private' not in dest.read_text('utf8') and not json.loads(dest.read_text('utf8'))['complete']
@pytest.mark.parametrize('text',['{"1":"C"}','{"1":"B","1":"A"}','{"1":"A","2":"A"}','{}'])
def test_invalid(text):
    with pytest.raises(ValueError):r.decode(text,[['A','B']])
def test_abstain():
    assert r.decode('{"1":"?"}',[['A','B']])==[None]
@pytest.mark.parametrize('name',['../data.jpg','http://example.com/b.jpg','D:b.jpg','a.wav'])
def test_paths(tmp_path,name):
    f=sample(tmp_path)
    f.write_text(f.read_text('utf8').replace('a.jpg',name),'utf8')
    with pytest.raises(ValueError):r.prepare(f)
def test_with_audio(tmp_path,monkeypatch):
    monkeypatch.setattr(r,'_probe',lambda _:dict(streams=[{'codec_type':'video'},{'codec_type':'audio'}]))
    with pytest.raises(ValueError):r.read_media(tmp_path/'f.mp4',b'1234ftyp')
def test_roi(tmp_path):
    f=sample(tmp_path); f.write_text(f.read_text('utf8').replace('12, 12','120, 120'),'utf8')
    with pytest.raises(ValueError):r.prepare(f,True)
