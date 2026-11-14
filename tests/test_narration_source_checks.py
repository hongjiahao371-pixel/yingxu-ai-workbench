import copy
from backend import narration_source_checks as source,core,narration
from test_narration import voice,args


def cue(text,start):
    words=[{'text':c,'start':start+i*.1,'end':start+(i+1)*.1} for i,c in enumerate(text)]
    return {'text':text,'start':start,'end':words[-1]['end'],'words':words}


def take(name,cap,out=0,**extra):
    return {'take_id':name,'source_start':cap['start'],'source_end':cap['end'],
            'start':out,'end':out+cap['end']-cap['start'],**extra}


def test_raw_retake_survives_distinct_caption_overrides_and_has_source_windows():
    a=cue('结合刚才的实测录音',10);b=cue('结合结合刚才的实测录音其他几款还不错',20)
    mapping=[take('a',a,text='前一段'),take('b',b,2,text='字幕已改成干净完整的一句')]
    before=copy.deepcopy([mapping,a,b]);r=source.findings(mapping,[a,b])
    restart=next(x for x in r if x['kind']=='source_restart_candidate')
    assert restart['phrase']=='结合刚才的实测录音' and restart['first_take_id']=='a'
    assert restart['source_segments'][0]['start']==10
    assert restart['source_segments'][1]['start']==20.2
    inner=next(x for x in r if x['kind']=='source_repeat_candidate')
    assert inner['phrase']=='结合' and inner['source_segments'][1]['start']==20.2
    assert [mapping,a,b]==before


def test_excluded_false_start_is_not_a_retained_repeat():
    c=cue('结合结合刚才的实测录音',20);t=take('clean',c)
    t['source_start']=20.2
    assert not source.findings([t],[c])


def test_product_names_and_distant_recap_do_not_become_restarts():
    a=cue('还有300多的ComfortClipQ2',10);b=cue('再往上还有800价位的ComfortClipUltra',20)
    assert not source.findings([take('q',a),take('u',b,3)],[a,b])
    a=cue('结合刚才的实测录音',10);b=cue('结合刚才的实测录音进行总结',30)
    assert not source.findings([take('first',a),take('recap',b,100)],[a,b])


def test_pause_and_abnormal_word_time_are_distinct_clues_not_cuts():
    cap={'start':10,'end':18,'text':'海思谛听芯片','words':[
        {'text':'海思','start':10,'end':10.5},
        {'text':'谛','start':10.5,'end':15},
        {'text':'听','start':16.5,'end':17},
        {'text':'芯片','start':17,'end':18}]}
    r=source.findings([take('chip',cap)],[cap])
    assert {x['kind'] for x in r}=={'source_pause_candidate','source_word_timing_candidate'}
    assert next(x for x in r if x['kind']=='source_word_timing_candidate')['word']=='谛'
    assert all('不自动删改' in x['explanation'] for x in r)


def test_cue_fallback_reports_coarse_evidence_never_fabricated_word_clocks():
    a={'start':10,'end':12,'text':'结合刚才的实测录音'}
    b={'start':30,'end':34,'text':'结合刚才的实测录音其他几款还不错'}
    r=source.findings([take('a',a),take('b',b,3)],[a,b])
    assert len(r)==1 and r[0]['kind']=='source_restart_candidate'
    assert all(s['precision']=='cue' for s in r[0]['source_segments'])
    assert r[0]['source_segments'][1]['start']==30 and r[0]['source_segments'][1]['end']==34


def test_intentional_repeat_is_labeled_not_silently_cleared():
    a=cue('结合刚才的实测录音',10);b=cue('结合刚才的实测录音',20)
    r=source.findings([take('a',a),take('b',b,2,intentional_repeat=True)],[a,b])
    assert len(r)==1 and r[0]['intentional'] is True


def test_narration_audit_reads_original_timed_words_despite_caption_override(voice):
    p,_=voice;a=args(p);a['inserts']=[]
    cap1=cue('结合刚才的实测录音',1.1);cap2=cue('结合刚才的实测录音其他',3.1)
    p['source_transcript']['captions']=[cap1,cap2];core.save_project(p)
    a['takes'][0]['text']='前面的独立说明';a['takes'][1]['text']='当前的独立说明'
    narration.save_plan(a)
    before=copy.deepcopy(core.get_project(p['id']))
    r=narration.read({'project_id':p['id'],'section':'audit','basis':'draft'})
    assert r['counts']['source_candidates']==1 and r['counts']['duplicate_selections']==0
    assert r['items'][0]['kind']=='source_restart_candidate'
    assert core.get_project(p['id'])==before
