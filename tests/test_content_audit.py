import copy,json
import pytest
from backend import content_audit as audit,core,agent_api,agent_runner,editorial

@pytest.fixture(autouse=True)
def database():core.init()


LINES=['首先介绍这次参与对比的产品和预算',
       '然后来看耳机的佩戴舒适度与稳固性',
       '比如 X Clip 采用的是 EAC 声学腔体',
       '最后再来看会议录音转写与附加功能',
       '这期视频就到这里我们下期再见']


def project(order=(3,0,1,2,4),overrides=None):
    p=core.create_project('文稿对照测试',script='\n'.join(LINES),fps=30)
    caps=[];mapping=[]
    for index,line in enumerate(order):
        text=(overrides or {}).get(line,LINES[line])
        caps.append({'start':index*4,'end':index*4+3.8,'text':text})
        mapping.append({'take_id':f't{line}','sentence_id':f's{line}','start':index*4,'end':index*4+3.8,
                        'source_start':100-line*7,'source_end':103.8-line*7})
    p.update(captions=caps,voice_duration=len(order)*4,voice_compilation={'mapping':mapping})
    p['narration_draft']={'mapping':copy.deepcopy(mapping),'captions':copy.deepcopy(caps)}
    core.save_project(p);return p


def issues(p,kind=None,basis='timeline'):
    return [x for x in audit.analyze(p,basis)['issues'] if kind is None or x['kind']==kind]


def test_late_paragraph_at_front_locates_stable_take_and_insertion():
    p=project();before=copy.deepcopy(p);rows=issues(p,audit.KINDS[0])
    assert len(rows)==1 and rows[0]['take_id']=='t3'
    assert rows[0]['suggested_after_take_id']=='t2' and rows[0]['following_take_id']=='t4'
    assert rows[0]['script_start']==4 and rows[0]['status']=='needs_review'
    assert p==before and core.get_project(p['id'])==before


def test_source_recording_order_is_not_script_order():
    p=project(order=(0,1,2,3,4))
    assert p['voice_compilation']['mapping'][0]['source_start']>p['voice_compilation']['mapping'][-1]['source_start']
    assert not issues(p,audit.KINDS[0])


def test_repeated_script_passage_stays_ambiguous():
    p=project();p['script']+='\n其他段落仅仅用于隔开内容\n'+LINES[3]
    result=audit.analyze(p)
    assert next(x for x in result['alignment'] if x['take_id']=='t3')['status']=='ambiguous'
    assert not issues(p,audit.KINDS[0])


def test_declared_intentional_recap_is_not_automatic_order_error():
    p=project();p['voice_compilation']['mapping'][0].update(intentional_repeat=True,reason='有意用结论开场')
    assert not issues(p,audit.KINDS[0])
    p['voice_compilation']['mapping'][0]['reason']=''
    assert issues(p,audit.KINDS[0])


def test_caption_variant_is_localized_without_editing_audio():
    p=project(overrides={2:LINES[2].replace('X Clip','X-Sleep')});before=copy.deepcopy(p)
    row=next(x for x in issues(p,audit.KINDS[1]) if x['actual_term']=='X-Sleep')
    assert row['script_term']=='X Clip' and row['take_id']=='t2'
    assert row['caption_indices']==[3] and row['start']==12 and row['end']==15.8
    assert p==before and not audit.analyze(p)['audio_verified']


def test_split_caption_candidates_supply_exact_editable_rows():
    p=project(overrides={2:LINES[2].replace('X Clip','X Cllp')})
    p['captions'][3:4]=[{'start':12,'end':13.5,'text':'比如 X Cllp 采用的是'},
                         {'start':13.5,'end':15.8,'text':'EAC 声学腔体'}]
    p['captions'][3]['words']=[{'text':'不应发送整个逐字数组'}]*200
    core.save_project(p)
    row=next(x for x in issues(p,audit.KINDS[1]) if x['actual_term']=='X Cllp')
    exact=row['caption_rows'][0]
    assert exact=={'index':3,'start':12,'end':13.5,'text':'比如 X Cllp 采用的是'}
    assert row['text']!=exact['text'] and '声学腔体' in row['text']
    before=copy.deepcopy(p)
    agent_api.execute('captions_refine',dict(project_id=p['id'],expected_revision=p['revision'],dry_run=False,reflow=False,
        replacements=[dict(index=exact['index'],expected_text=exact['text'],text=exact['text'].replace(row['actual_term'],row['script_term']))]),None)
    after=core.get_project(p['id'])
    assert after['captions'][3]['text']=='比如 X Clip 采用的是'
    assert after['captions'][4]==before['captions'][4]
    assert after['voice_compilation']==before['voice_compilation']


def test_distinct_model_numbers_and_real_script_vocabulary_not_typos():
    p=project(overrides={2:'比如 MR4BT 采用的是 EAC 声学腔体'})
    p['script']=p['script'].replace('X Clip','MR4')+'\n随后介绍 MR4BT 的接口'
    assert not issues(p,audit.KINDS[1])


def test_short_or_unmatched_take_does_not_receive_order_suggestion():
    p=project(overrides={3:'好的'})
    assert not issues(p,audit.KINDS[0])
    assert audit.analyze(p)['unmatched_takes']>=1


def test_caption_edit_invalidates_cached_result_even_without_revision_change():
    p=project(overrides={2:LINES[2].replace('X Clip','X-Sleep')})
    a=audit.analyze(p);p['captions'][3]['text']=LINES[2];b=audit.analyze(p)
    assert a['signature']!=b['signature'] and not issues(p,audit.KINDS[1])
    a['issues'].clear();assert audit.analyze(p)['issues']


def shot_project():
    p=project(order=(0,1,2,3,4))
    p['script']='介绍 Comfo Clip Q2\n介绍 LolliClip SE\nComfo Clip Q2 适合办公\nLolliClip SE 适合听歌\n支持 LHDC5.0\nLHDC5.0 高清解码'
    p['captions']=[{'start':0,'end':2,'text':'先看看 Comfo Clip Q2'}, {'start':2,'end':4,'text':'然后是 LolliClip SE'}]
    p['assets']=[{'id':'blue','name':'blue.mp4','description':'蓝色 Comfo Clip Q2，不是 SE。','tags':[]}]
    p['scenes']=[{'id':'scene','asset_id':'blue','source_in':10,'frames':120}]
    return p


def test_shot_conflict_uses_caption_subspan_and_actual_source_time():
    p=shot_project();rows=issues(p,audit.KINDS[2])
    assert len(rows)==1 and rows[0]['start']==2 and rows[0]['end']==4
    assert rows[0]['scene_id']=='scene' and rows[0]['asset_id']=='blue' and rows[0]['source_seconds']==13
    assert rows[0]['caption_products']==['LolliClip SE'] and rows[0]['description_products']==['Comfo Clip Q2']
    assert rows[0]['media_verified'] is False
    assert 'LHDC5.0' not in audit.analyze(p)['inferred_product_names']


def test_missing_description_is_unknown_not_proven_mismatch():
    p=shot_project();p['assets'][0]['description']='室内桌面的一只耳机'
    assert not issues(p,audit.KINDS[2])


def test_comparison_mention_does_not_force_exact_single_product():
    p=shot_project();p['captions'][1]['text']='Comfo Clip Q2 和 LolliClip SE 对比'
    assert not issues(p,audit.KINDS[2])


def test_draft_clock_never_applies_to_old_timeline_shots():
    p=shot_project();p['narration_draft']['captions']=p['captions']
    assert issues(p,audit.KINDS[2]) and not issues(p,audit.KINDS[2],basis='draft')


def test_model_boundaries_and_explicit_negation():
    names=['MR4','MR4BT','Comfo Clip Q2','LolliClip SE']
    assert audit.mentions('MR4BT，非 MR4。不是 SE；Q2 的对比。',names)=={'MR4BT','Comfo Clip Q2'}
    assert audit.mentions('MR4BTX',names)==set()


def test_api_pagination_filters_and_read_only_scope():
    p=project(overrides={2:LINES[2].replace('X Clip','X-Sleep')})
    args={'project_id':p['id'],'section':'issues','limit':1}
    a=agent_api.execute('content_audit',args,None)
    b=agent_api.execute('content_audit',dict(args,offset=a['next_offset']),None)
    assert a['total']==2 and b['next_offset'] is None
    assert a['items'][0]['candidate_id']!=b['items'][0]['candidate_id']
    one=agent_api.execute('content_audit',dict(args,kind='caption_term_candidate',take_id='t2'),None)
    assert one['total']==1 and one['items'][0]['take_id']=='t2'
    assert core.get_project(p['id'])==p
    assert 'content_audit' in {t['function']['name'] for t in agent_runner.tool_defs('inspect')}
    with pytest.raises(ValueError):agent_api.validate_arguments('content_audit',dict(args,apply=True))


def test_long_results_are_bounded_and_continuable():
    p=project();p.pop('voice_compilation');p['captions']=[{'start':i*4,'end':i*4+3,'text':LINES[2].replace('X Clip','X-Sleep')} for i in range(200)]
    core.save_project(p)
    out=audit.read({'project_id':p['id'],'limit':100})
    assert out['next_offset'] is not None and len(core.dump(out))<16000
    assert not issues(p,audit.KINDS[0])


def test_candidates_are_review_warnings_not_unconditional_render_errors(monkeypatch):
    p=project();p.pop('voice_compilation')
    # Isolate structural errors: this test concerns the review/error distinction.
    monkeypatch.setattr('backend.media.validate_plan',lambda p:[])
    p['voice_compilation']={'mapping':p['narration_draft']['mapping']}
    report=editorial.quality_report(p)
    item=next(x for x in report['issues'] if x['code']=='content_candidates')
    assert item['severity']=='review' and report['ready_for_render']


def test_empty_project_stays_unavailable_without_false_success():
    p=core.create_project('空项目');out=audit.analyze(p)
    assert not out['available'] and out['counts']=={} and out['alignment']==[]


def test_candidate_to_real_move_and_compile_preserves_selected_audio(tmp_path):
    import numpy as np
    import soundfile as sf
    from backend import narration
    from test_narration import Task
    source=tmp_path/'recording.wav'
    raw=np.random.default_rng(11).normal(0,.02,8*48000).astype('float32')
    sf.write(source,raw,48000,subtype='FLOAT')
    p=core.create_project('实际音轨返修',script='\n'.join(LINES[:4]),narration=str(source),voice_duration=8)
    caps=[{'start':i*2,'end':i*2+1.8,'text':LINES[i]} for i in range(4)]
    p['source_transcript']=narration.source_record(source,caps);core.save_project(p)
    takes=[{'take_id':f't{i}','sentence_id':f's{i}','source_start':i*2,'source_end':i*2+1.8,'gap_after':0} for i in (3,0,1,2)]
    narration.save_plan({'project_id':p['id'],'expected_revision':p['revision'],'takes':takes,'inserts':[]})
    p=core.get_project(p['id']);before={x['take_id']:x for x in p['narration_draft']['takes']}
    found=agent_api.execute('content_audit',{'project_id':p['id'],'basis':'draft','kind':'script_order_candidate'},None)['items']
    assert len(found)==1 and found[0]['take_id']=='t3' and found[0]['suggested_after_take_id']=='t2'
    # A caller confirms the proposed order and uses the existing explicit edit.
    out=agent_api.execute('narration_patch',{'project_id':p['id'],'expected_revision':p['revision'],'finalize':True,
        'operations':[{'op':'move_take','take_id':'t3','after_take_id':'t2'}]},None)
    q=core.get_project(p['id'])
    assert {x['take_id']:x for x in q['narration_draft']['takes']}==before
    assert not issues(q,audit.KINDS[0],basis='draft')
    narration.compile_voice(q['id'],Task(),out['revision'])
    q=core.get_project(q['id']);actual,_=sf.read(q['voice_compilation']['path'],dtype='float32',always_2d=True)
    expected=np.concatenate([raw[i*96000:i*96000+86400] for i in range(4)])
    np.testing.assert_array_equal(actual[:,0],expected)
    assert not issues(q,audit.KINDS[0])


def text_project(script,lines):
    p=core.create_project('中文字幕对照',script=script)
    p['captions']=[{'start':i*2,'end':i*2+1.9,'text':s} for i,s in enumerate(lines)]
    p['voice_compilation']={'mapping':[{'take_id':'one','start':0,'end':len(lines)*2}]}
    return p


@pytest.mark.parametrize('expected,actual',[
    ('搜完一圈肯定会犯迷糊','送完一圈肯定会犯迷糊'),
    ('多掏的几百到底能买到什么','多操的几百到底能买到什么'),
    ('听节奏感强的歌时鼓点的弹性非常明显','听节奏感强的歌时古典的弹性非常明显'),
    ('四款耳机在腔体和传声结构上都做了设计','四款耳机在枪体和传声结构上都做了设计'),
    ('它在手机里面支持自定义参数','他在手机里面支持自定义参数')])
def test_chinese_context_candidates_are_read_only_not_audio_proof(expected,actual):
    p=text_project(expected,[actual]);before=copy.deepcopy(p)
    found=issues(p,'caption_text_candidate')
    assert len(found)==1 and found[0]['caption_indices']==[0]
    assert found[0]['differences'][0]['script_fragment'] in expected
    assert found[0]['differences'][0]['actual_fragment'] in actual
    assert found[0]['status']=='needs_review' and p==before
    assert not audit.analyze(p)['audio_verified']


def test_chinese_difference_localizes_split_captions_and_recomputes_after_repair():
    p=text_project('听节奏感强的歌时鼓点的弹性非常明显',['听节奏感强的歌时','古典的弹性非常明显'])
    found=issues(p,'caption_text_candidate')[0]
    assert found['caption_indices']==[1] and found['start']==2 and found['end']==3.9
    p['captions'][1]['text']='鼓点的弹性非常明显'
    assert not issues(p,'caption_text_candidate')


@pytest.mark.parametrize('expected,actual',[
    ('声音非常柔和又十分细腻','声音非常柔和又细腻'),
    ('单元尺寸是12毫米长冲程动圈','单元尺寸是13毫米长冲程动圈'),
    ('我们今天讨论音箱的架构变化','阳光下的旅行沿途看到风景'),
    ('先看MR4BT的单元结构如何设计','先看MR4的单元结构如何设计')])
def test_chinese_spelling_candidates_do_not_guess_omissions_numbers_or_unmatched(expected,actual):
    assert not issues(text_project(expected,[actual]),'caption_text_candidate')


def test_chinese_candidates_can_be_filtered_through_real_api():
    p=text_project('鼓点的弹性非常明显',['古典的弹性非常明显']);core.save_project(p)
    out=agent_api.execute('content_audit',{'project_id':p['id'],'kind':'caption_text_candidate'},None)
    assert out['total']==1 and out['items'][0]['caption_indices']==[0]
    assert core.get_project(p['id'])==p


def test_chinese_ambiguous_passage_is_not_assigned_a_spelling_correction():
    p=text_project('听节奏感强的歌时鼓点的弹性非常明显\n另外一个章节专门用来隔开\n听节奏感强的歌时鼓点的弹性非常明显',['听节奏感强的歌时古典的弹性非常明显'])
    assert audit.analyze(p)['alignment'][0]['status']=='ambiguous'
    assert not issues(p,'caption_text_candidate')
