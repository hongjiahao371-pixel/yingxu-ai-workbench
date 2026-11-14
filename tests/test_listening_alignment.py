import numpy as np,pytest,soundfile as sf
from scipy.signal import butter,sosfilt
from backend import core

from backend import listening_alignment as la

@pytest.fixture(scope='module',autouse=True)
def database():core.init()

def music(seconds=35,seed=9):
    rng=np.random.default_rng(seed);n=round(seconds*la.SR);t=np.arange(n)/la.SR;x=np.zeros(n)
    for f in (155,330,510,810,1190,2000,2900):
        levels=rng.uniform(.1,1,round(seconds*5)+1)
        env=np.interp(t,np.arange(len(levels))/.5/10,levels)
        x+=env*np.sin(2*np.pi*f*t+rng.uniform(0,6.28))
    return (x*.025).astype('float32')

def test_gain_eq_noise_and_offset_do_not_change_music_or_source():
    raw=music();ref=raw[7*la.SR:17*la.SR];delay=round(2.37*la.SR)
    target=np.r_[np.zeros(delay),sosfilt(butter(2,1700,fs=la.SR,output='sos'),raw)*.4].astype('float32')
    target+=np.random.default_rng(3).normal(0,.0008,len(target)).astype('float32');before=target.copy()
    r=la.analyse_samples(ref,target,10)
    assert r['status']=='candidate' and r['suggested_source_in']==pytest.approx(9.37,abs=.02)
    assert r['candidates'][0]['correlation']>.7
    np.testing.assert_array_equal(target,before)

def test_ambiguous_silence_and_low_level_are_not_claimed_aligned():
    ref=music(10);target=np.r_[ref,np.zeros(la.SR),ref]
    r=la.analyse_samples(ref,target,10);assert r['status']=='unconfirmed' and r['suggested_source_in'] is None
    for a,b in [(np.zeros(10*la.SR),np.zeros(30*la.SR)),(ref*1e-5,np.r_[np.zeros(la.SR),ref]*1e-5)]:
        r=la.analyse_samples(a,b,10);assert r['status']=='unconfirmed' and r['suggested_source_in'] is None
    noise=np.random.default_rng(9).normal(0,.1,30*la.SR)
    r=la.analyse_samples(ref,noise,10);assert r['status']=='unconfirmed'

def test_real_decode_cache_is_source_bound_and_no_project_edits(tmp_path):
    raw=music();a=tmp_path/'ref.wav';b=tmp_path/'target.wav'
    sf.write(a,raw,la.SR,subtype='FLOAT');sf.write(b,np.r_[np.zeros(3*la.SR),raw*.3],la.SR,subtype='FLOAT')
    p=core.create_project('同曲段对齐测试');p['assets']=[{'id':i,'path':str(f),'kind':'audio'} for i,f in [('a',a),('b',b)]];core.save_project(p)
    args={'project_id':p['id'],'reference_asset_id':'a','target_asset_id':'b','reference_start':8,'search_start':5,'search_end':30}
    r=la.align(args);assert r['suggested_source_in']==pytest.approx(11,abs=.02) and not r['cached']
    assert la.align(args)['cached'] and core.get_project(p['id'])==p
    sf.write(b,np.r_[np.zeros(4*la.SR),raw*.3],la.SR,subtype='FLOAT')
    newer=la.align(args);assert not newer['cached'] and newer['id']!=r['id'] and newer['suggested_source_in']==pytest.approx(12,abs=.02)
    for patch in ({'target_asset_id':'missing'},{'reference_start':-1},{'search_end':9},{'seconds':31},{'target_asset_id':'a'}):
        with pytest.raises(ValueError):la.align(args|patch)

def test_insufficient_decoded_and_short_feature_data_rejected():
    with pytest.raises(ValueError):la.features(np.array([1,2,np.nan]))
    with pytest.raises(ValueError):la.phrase_candidates(np.ones((14,500)),np.ones((14,400)),10)

def test_video_duration_may_exceed_actual_search_audio(tmp_path,monkeypatch):
    raw=music(20);a=tmp_path/'ref.wav';b=tmp_path/'target.wav'
    sf.write(a,raw,la.SR,subtype='FLOAT');sf.write(b,np.r_[np.zeros(la.SR),raw],la.SR,subtype='FLOAT')
    p=core.create_project('音画尾部时长不同');p['assets']=[{'id':i,'path':str(f),'kind':'video'} for i,f in [('a',a),('b',b)]];core.save_project(p)
    original=la.media.probe
    monkeypatch.setattr(la.media,'probe',lambda path:original(path)|{'duration':original(path)['duration']+.08})
    r=la.align({'project_id':p['id'],'reference_asset_id':'a','target_asset_id':'b','reference_start':3})
    assert r['actual_search_end']==21 and r['suggested_source_in']==pytest.approx(4,abs=.02)


def test_agent_tool_schema_scope_and_real_result(tmp_path):
    from backend import agent_api,agent_runner
    raw=music(25);a=tmp_path/'ref.wav';b=tmp_path/'target.wav'
    sf.write(a,raw,la.SR,subtype='FLOAT');sf.write(b,np.r_[np.zeros(2*la.SR),raw*.5],la.SR,subtype='FLOAT')
    p=core.create_project('Agent 只读对齐');p['assets']=[{'id':i,'path':str(f),'kind':'audio'} for i,f in [('a',a),('b',b)]];core.save_project(p)
    args={'project_id':p['id'],'reference_asset_id':'a','target_asset_id':'b','reference_start':5}
    entry=next(t for t in agent_api.TOOLS if t['name']=='listening_align')
    assert entry['annotations']['readOnlyHint']
    for scope in ('inspect','labels','color','audio','full'):
        assert 'listening_align' in {t['function']['name'] for t in agent_runner.tool_defs(scope)}
        agent_runner.policy({'id':'run','project_id':p['id'],'scope':scope},'listening_align',args)
    with pytest.raises(ValueError,match='当前项目'):
        agent_runner.policy({'id':'run','project_id':'other','scope':'full'},'listening_align',args)
    for bad in ({'seconds':4},{'seconds':True},{'search_start':-1},{'source_path':'C:/not-an-asset.wav'},{'gain_db':20}):
        with pytest.raises(ValueError):agent_api.execute('listening_align',args|bad,None)
    result=agent_api.execute('listening_align',args,None)
    assert result['suggested_source_in']==pytest.approx(7,abs=.02)
    assert core.get_project(p['id'])==p and not core.events(p['id'])
    b.unlink()
    with pytest.raises(ValueError,match='不可访问'):agent_api.execute('listening_align',args,None)
