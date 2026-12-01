import copy
import pytest
from backend import core,caption_segments as cs,agent_api,agent_runner,production as pr

TEXT='看中液态硅胶加高弹钛弧在出汗运动时的防滑贴合感并且它的点测加连续心率监测和12套走跑课程AI运动教练确实能让你替换掉你的运动手环'


@pytest.fixture
def project(monkeypatch):
    core.init()
    p=core.create_project('字幕语义分句')
    words=[];time=0.
    for i,char in enumerate(TEXT):
        words.append({'start':time,'end':time+.11+(i%3)*.025,'text':char});time=words[-1]['end']+.025
    cut=TEXT.index('换')
    p.update(captions=[{'start':0.,'end':words[cut-1]['end'],'text':TEXT[:cut]},
        {'start':words[cut]['start'],'end':time,'text':TEXT[cut:]}],scenes=[{'keep':'picture'}],
        voice_compilation={'id':'compiled','mapping':[{'take_id':'t','start':0,'end':time,'source_start':0,'source_end':time}]},
        listening=[],sound_design={'keep':'sound'},caption_size=48)
    core.save_project(p)
    monkeypatch.setattr(cs.regression,'words',lambda p:(copy.deepcopy(words),'当前剪后ASR，非听审'))
    monkeypatch.setattr(cs.verify,'binding',lambda p:{'version':'v1','model':'asr','compiled_id':p['voice_compilation']['id'],
        'audio_fingerprint':p.get('audio_fingerprint','unchanged'),'mapping_signature':pr.digest(p['voice_compilation']['mapping'])})
    return p,words


def packet(p):return cs.read({'project_id':p['id'],'take_ids':['t']})['items'][0]


def args(p,pac):return {'project_id':p['id'],'expected_revision':p['revision'],'takes':[{'take_id':'t',
    'evidence_id':pac['evidence_id'],'cut_ids':pac['suggested']['cut_ids'],'reason':'按课程、运动教练和手环等语义重新分句，保持原文字'}]}


def test_regroup_merges_broken_word_preserves_exact_text_and_actual_irregular_clock(project):
    p,words=project;before=copy.deepcopy(p);pac=packet(p)
    assert pac['suggested']['available'] and any(f['kind']=='split_term' for f in cs.read({'project_id':p['id']})['items'][0]['issues'])
    dry=cs.apply(args(p,pac));assert dry['dry_run'] and not dry['saved'] and '尚未保存' in dry['next'] and core.get_project(p['id'])==before
    saved=cs.apply(args(p,pac)|{'dry_run':False});q=core.get_project(p['id']);assert saved['revision']==p['revision']+1 and saved['saved']
    assert ''.join(c['text'] for c in q['captions'])==TEXT
    assert not any(f['kind']=='split_term' for f in cs.flags(q['captions']))
    assert any('替换' in c['text'] for c in q['captions'])
    assert all(c['end'] in {w['end'] for w in words} for c in q['captions'][:-1])
    assert all(c['start'] in {w['start'] for w in words} for c in q['captions'][1:])
    assert not cs.issues(q['captions'],48)
    for key in ('scenes','voice_compilation','sound_design','listening','narration','mix_path','caption_size'):assert q.get(key)==p.get(key)


@pytest.mark.parametrize('change',['text','time','audio','model'])
def test_changed_evidence_cannot_be_applied(project,monkeypatch,change):
    p,_=project;pac=packet(p);a=args(p,pac);q=copy.deepcopy(p)
    if change=='text':q['captions'][0]['text']=q['captions'][0]['text'].replace('高弹','高档')
    elif change=='time':q['captions'][0]['start']=.01
    elif change=='audio':q['audio_fingerprint']='new audio'
    else:
        old=cs.verify.binding;monkeypatch.setattr(cs.verify,'binding',lambda p:old(p)|{'model':'new model'})
    core.save_project(q)
    with pytest.raises(ValueError):cs.apply(a|{'dry_run':False})
    assert core.get_project(p['id'])==q


def test_other_take_changes_do_not_expire_packet_but_revision_still_guarded(project):
    p,_=project;pac=packet(p);q=copy.deepcopy(p);q['captions'].append({'start':30,'end':31,'text':'别的一句话'});q['revision']+=1;core.save_project(q)
    assert packet(q)['evidence_id']==pac['evidence_id']
    with pytest.raises(ValueError,match='版本'):cs.apply(args(p,pac))
    assert cs.apply(args(q,pac))['can_apply']


@pytest.mark.parametrize('kind',['invented','duplicate','reversed','empty','repeated_take'])
def test_bad_grouping_is_atomic(project,kind):
    p,_=project;pac=packet(p);a=args(p,pac);ids=a['takes'][0]['cut_ids']
    if kind=='invented':ids.append('not-a-cut')
    elif kind=='duplicate':ids.append(ids[0])
    elif kind=='reversed':ids.reverse()
    elif kind=='empty':ids.clear()
    else:a['takes'].append(copy.deepcopy(a['takes'][0]))
    with pytest.raises(ValueError):cs.apply(a|{'dry_run':False})
    assert core.get_project(p['id'])==p


@pytest.mark.parametrize('kind',['missing','overlap','cross_take','hidden','listening','mismatch'])
def test_unreliable_timing_or_protected_ranges_are_explicitly_unavailable(project,monkeypatch,kind):
    p,words=project
    if kind=='missing':monkeypatch.setattr(cs.regression,'words',lambda p:([],'未识别'))
    elif kind=='overlap':words[4]['start']=words[3]['start']
    elif kind=='cross_take':p['captions'][0]['start']=-1
    elif kind=='hidden':p['caption_suppression']=[{'start':1,'end':2}]
    elif kind=='listening':p['listening']=[{'start':1,'end':2}]
    elif kind=='mismatch':
        for w in words:w['text']='哈'
    core.save_project(p)
    if kind=='missing':
        with pytest.raises(ValueError,match='没有'):packet(p)
    else:
        result=packet(p);assert result['available'] is False and result['reason']


def test_ascii_names_numbers_units_and_chinese_terms_not_cut():
    text='看看 Comfo Clip Ultra 以及4.5英寸扬声器还支持SUBOUT低音炮输出口和12套走跑课程供你选择'
    words=[{'text':c,'start':i*.15,'end':i*.15+.12} for i,c in enumerate(text)]
    cuts,reason=cs.boundaries(text,words);assert not reason
    for term in ['Comfo Clip Ultra','4.5英寸','SUBOUT','低音炮','输出口','12套','走跑课程']:
        a=text.index(term);b=a+len(term);assert not any(a<c['offset']<b for c in cuts),term


@pytest.mark.parametrize('left,right,term',[
    ('声音风格最讨','喜声场也很开阔','讨喜'),
    ('双VPU骨传导拾','音明显改善通话','拾音'),
    ('从200到800耳夹','耳机多花的钱值吗','耳夹'),
    ('采用液态硅','胶表层的耳机','液态硅胶'),
    ('夹持力相对温','和更适合办公','温和'),
    ('声音低频的氛','围感明显改善','氛围感'),
])
def test_real_review_word_splits_are_detected_and_not_offered(left,right,term):
    text=left+right;words=[{'text':c,'start':i*.15,'end':i*.15+.13} for i,c in enumerate(text)]
    # Check every interior edge, not just the example's existing caption cut.
    cuts,reason=cs.boundaries(text,words);assert not reason
    start=text.index(term);end=start+len(term)
    assert not any(start<c['offset']<end for c in cuts)
    edge=start+1
    caps=[{'text':text[:edge],'start':0,'end':1},{'text':text[edge:],'start':1,'end':3}]
    assert any(term in f.get('terms',[]) for f in cs.flags(caps))


def test_existing_model_price_separator_cannot_be_merged_or_shifted():
    left='还有300多的Comfo Clip Q2';right='400出头的LolliClip SE';text=left+right
    words=[{'text':c,'start':i*.12,'end':i*.12+.10} for i,c in enumerate(text)]
    # Existing cue clock is deliberately different from the adjacent ASR edge.
    edge=len(left)*.12-.005
    caps=[{'text':left,'start':0.,'end':edge},{'text':right,'start':edge,'end':len(text)*.12}]
    fixed=cs.preserved_edges(caps);cuts,reason=cs.boundaries(text,words,fixed);assert not reason
    fixed_cuts=[c for c in cuts if c.get('fixed')];assert len(fixed_cuts)==1
    assert fixed_cuts[0]['offset']==len(left) and fixed_cuts[0]['left_end']==edge and fixed_cuts[0]['right_start']==edge
    pac={'text':text,'start':0.,'end':caps[-1]['end'],'caption_size':48,'boundaries':cuts}
    proposal=cs.suggestion(pac);assert proposal['available']
    assert fixed_cuts[0]['id'] in proposal['cut_ids']
    assert any(c['text'].endswith('Q2') for c in proposal['captions'])
    assert any(c['text'].startswith('400') for c in proposal['captions'])
    assert not any(f['kind']=='split_term' for f in cs.flags(caps))
    with pytest.raises(ValueError,match='fixed'):cs.groups(pac,[c for c in proposal['cut_ids'] if c!=fixed_cuts[0]['id']])


def test_compact_table_keeps_every_boundary_and_evidence_without_mechanical_answer(project):
    p,_=project;full=packet(p);small=cs.read({'project_id':p['id'],'take_ids':['t'],'compact':True})['items'][0]
    assert small['evidence_id']==full['evidence_id'] and small['text']==full['text']
    assert 'suggested' not in small
    for expected,row in zip(full['boundaries'],small['boundaries']):
        values=dict(zip(small['boundary_columns'],row))
        for key in ('id','offset','left_end','right_start','left_context','right_context'):assert values[key]==expected[key]


def test_native_production_plan_keeps_locked_audio_when_regrouping(project,monkeypatch):
    p,_=project;p['production']={'origin':'workbench','plan':{'audio':'locked.m4a','scenes':[{'keep':'picture'}],'captions':p['captions'],'caption_size':48}}
    core.save_project(p);monkeypatch.setattr(pr,'status',lambda *a:{'ready':True});monkeypatch.setattr(pr,'validate',lambda *a:None)
    cs.apply(args(p,packet(p))|{'dry_run':False});q=core.get_project(p['id'])
    assert q['production']['plan']['audio']=='locked.m4a' and q['production']['plan']['scenes']==p['production']['plan']['scenes']
    assert q['production']['plan']['captions']==q['captions']


def test_scopes_schemas_and_progressive_group_are_consistent():
    from backend import agent_toolbox
    assert 'caption_segment_read' in {t['function']['name'] for t in agent_runner.tool_defs('inspect')}
    assert 'caption_segment_apply' in {t['function']['name'] for t in agent_runner.tool_defs('full')}
    for scope in ('inspect','color','labels','audio'):
        assert 'caption_segment_apply' not in {t['function']['name'] for t in agent_runner.tool_defs(scope)}
    assert 'caption_segment_apply' in agent_toolbox.GROUPS['narration'][1]
    with pytest.raises(ValueError):agent_api.validate_arguments('caption_segment_apply',{'project_id':'p','expected_revision':0,'takes':[{'text':'新文案'}]})
