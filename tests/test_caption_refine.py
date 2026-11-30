import copy
import numpy as np
import pytest
from backend import caption_refine as cr,caption_layout,production_graphics as gfx
from backend import core,agent_api,agent_runner,production as pr

TEXT='这是一段关于耳机音质表现的真实口播，需要依据已有字音时刻分开显示字幕，保留完整意思和自然停顿，不能根据字符数量平均分配时间。'

def cue():
    words=[];t=1.25
    for i,c in enumerate(TEXT):
        if not c.isalnum():continue
        duration=.07+(i%5)*.025
        words.append(dict(text=c,start=t,end=t+duration));t+=duration+.025
    return dict(start=1,end=t+.3,text=TEXT,words=words)

def test_reflow_uses_irregular_word_clocks_and_preserves_all_text():
    c=cue();rows,problem=cr.split_caption(c,c['words'])
    assert problem is None and len(rows)==3
    assert cr.indexed(''.join(x['text'] for x in rows))[0]==cr.indexed(TEXT)[0]
    assert rows[0]['start']==c['start'] and rows[-1]['end']==c['end']
    assert all(r['end'] in {w['end'] for w in c['words']} for r in rows[:-1])
    assert all(a['end']==b['start'] for a,b in zip(rows,rows[1:]))
    assert cr.split_caption(rows[0],[])[0]==[rows[0]]

def test_missing_and_unreliable_words_never_generate_proportional_times():
    c=cue()
    for words in ([],[dict(text='无关内容',start=1,end=2)],list(reversed(c['words'])),[dict(text='错',start=float('nan'),end=2)]):
        rows,reason=cr.split_caption(c,words)
        assert rows==[c] and reason

def test_two_line_render_fits_safe_width_and_long_paragraph_refuses_crop():
    text='这是实际显示字幕的测试内容'*4
    assert len(caption_layout.lines(text,48))==2
    image=gfx.subtitle(text,48)
    assert image.shape[1]<=caption_layout.WIDTH+40 and image.shape[0]>90
    assert np.any(image[:,:,3]>0)
    with pytest.raises(ValueError,match='两行'):gfx.subtitle(TEXT*2,48)
    assert caption_layout.issues([dict(text=TEXT*2)],48)[0]['code']=='caption_overflow'

def test_partial_caption_correction_revision_guards_and_audio_unchanged():
    p=core.create_project('字幕小修')
    p.update(captions=[cue(),dict(start=20,end=21,text='五感悬浮')],sound_design={'keep':'sound'},listening=[{'keep':'test'}],voice_takes=[{'keep':'voice'}],scenes=[])
    core.save_project(p);before=copy.deepcopy(p)
    args=dict(project_id=p['id'],expected_revision=p['revision'],replacements=[dict(index=1,expected_text='五感悬浮',text='无感悬浮')])
    dry=cr.refine(args)
    assert dry['dry_run'] and dry['split_count']==1 and core.get_project(p['id'])==before
    saved=cr.refine(dict(args,dry_run=False));q=core.get_project(p['id'])
    assert saved['revision']==1 and q['captions'][-1]['text']=='无感悬浮'
    for key in ('scenes','voice_takes','sound_design','listening','narration','mix_path'):assert q.get(key)==before.get(key)
    with pytest.raises(ValueError,match='版本'):cr.refine(dict(args,dry_run=False))
    with pytest.raises(ValueError,match='内容已变化'):cr.refine(dict(args,expected_revision=1,dry_run=False))
    assert core.get_project(p['id'])==q

def test_word_clocks_from_compiled_mapping_and_source_review(monkeypatch):
    c=cue();shift=37.5
    raw=[dict(start=c['start']+shift,end=c['end']+shift,text=TEXT,words=[dict(w,start=w['start']+shift,end=w['end']+shift) for w in c['words']])]
    take=dict(start=c['start'],end=c['end'],source_start=c['start']+shift,source_end=c['end']+shift,source_review_id='review')
    p={'voice_compilation':{'mapping':[take]}}
    calls=[]
    monkeypatch.setattr(cr.narration_local_review,'for_take',lambda p,t,d:(calls.append(t) or raw,None))
    display={k:v for k,v in c.items() if k!='words'};cache={}
    words=cr.word_clock(p,display,[],cache)
    assert len(words)==len(c['words']) and words[0]['end']==pytest.approx(c['words'][0]['end'])
    cr.word_clock(p,display,[],cache);assert len(calls)==1
    rows,problem=cr.split_caption(display,words);assert problem is None and len(rows)>1

def test_tool_exposed_only_full_scope_and_replacements_bounded():
    assert 'captions_refine' in {x['function']['name'] for x in agent_runner.tool_defs('full')}
    for scope in ('inspect','color','labels','audio'):
        assert 'captions_refine' not in {x['function']['name'] for x in agent_runner.tool_defs(scope)}
    agent_api.validate_arguments('captions_refine',dict(project_id='p',expected_revision=1))
    with pytest.raises(ValueError):agent_api.validate_arguments('captions_refine',dict(project_id='p',expected_revision=1,replacements=[{'index':0,'text':'错'}]))

def test_native_production_caption_only_update_keeps_locked_audio_and_plan(monkeypatch):
    c=cue();p={'id':'p','revision':2,'captions':[c],'production':{'origin':'workbench','plan':{'audio':'locked.m4a','scenes':[{'keep':'source'}],'caption_size':48,'captions':[c]},'mix_basis':'unchanged'},'scenes':[{'keep':'scene'}],'voice_compilation':None}
    original=copy.deepcopy(p);monkeypatch.setattr(pr,'validate',lambda *a:None)
    q,report=cr.build(p,{'reflow':True})
    assert report['split_count']==1 and p==original
    from backend.production_build import mix_basis
    assert q['production']['plan']['audio']=='locked.m4a' and q['production']['mix_basis']==mix_basis(q)
    assert q['scenes']==p['scenes'] and q['production']['plan']['scenes']==p['production']['plan']['scenes']
    assert q['production']['project_basis']==pr.basis(q)

def test_source_plan_unresolved_keeps_text_and_reports_overflow():
    c=dict(start=0,end=30,text=TEXT*2)
    p=dict(revision=0,captions=[c])
    q,report=cr.build(p,{})
    assert q==p and report['can_apply'] and not report['renderable']
    assert report['unresolved'][0]['index']==0


def test_readable_width_can_still_stack_sentences_with_reflow_disabled():
    c={'start':671.84,'end':676.4,'text':'它的轻量化佩戴在静态办公时完全够用32小时的综合续航完全'}
    assert not caption_layout.issues([c])
    p={'revision':0,'captions':[c]}
    q,report=cr.build(p,{'reflow':False})
    assert q==p and report['can_apply'] and report['renderable']
    assert report['readability_candidates'][0]['caption_index']==0
    assert not caption_layout.readability([dict(c,text='32小时的综合续航完全能胜任日常需求')])
