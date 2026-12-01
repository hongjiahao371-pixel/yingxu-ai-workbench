import copy,hashlib,json
from pathlib import Path
from types import SimpleNamespace
import numpy as np,pytest,soundfile as sf
from backend import core,narration,media,agent_api,agent_runner,caption_rebuild as rebuild
from backend import narration_repair as repair,narration_verification as verify

class Task:
    id='same-take-evidence'
    def update(self,*a):pass
    def check(self):pass

@pytest.fixture
def project(tmp_path,monkeypatch):
    core.init();path=tmp_path/'source.wav';clock=np.arange(8*48000)/48000
    sf.write(path,.05*np.sin(2*np.pi*220*clock),48000)
    caps=[{'start':.1,'end':2.8,'text':'周围轰鸣声依然进耳朵','words':[
        {'start':.1,'end':.7,'text':'周围'},{'start':.8,'end':1.2,'text':'轰鸣声'},
        {'start':1.3,'end':1.9,'text':'依然'},{'start':2,'end':2.8,'text':'进耳朵'}]},
        {'start':3.2,'end':5.8,'text':'第二句保持不变','words':[{'start':3.2,'end':4,'text':'第二句'},{'start':4.2,'end':5.8,'text':'保持不变'}]},
        {'start':6.2,'end':7.8,'text':'最后一句保持不变','words':[{'start':6.2,'end':7.8,'text':'最后一句保持不变'}]}]
    p=core.create_project('同段核对',narration=str(path),voice_duration=8,script='周围轰鸣声依然进耳朵\n第二句保持不变\n最后一句保持不变')
    p['source_transcript']=narration.source_record(path,caps);core.save_project(p)
    narration.save_plan({'project_id':p['id'],'expected_revision':0,'takes':[
        {'take_id':f't{i}','sentence_id':f's{i}','source_start':a,'source_end':b,'gap_after':0} for i,(a,b) in enumerate([(0,3),(3,6),(6,8)])]})
    p=core.get_project(p['id']);narration.compile_voice(p['id'],Task(),p['revision']);p=core.get_project(p['id'])
    recognized=copy.deepcopy(p['captions'])
    p['captions'][0]={'start':.4,'end':.9,'text':'周围的耳机都会有音量降噪'};core.save_project(p)
    monkeypatch.setattr(media,'recognize_file',lambda *a:(copy.deepcopy(recognized),SimpleNamespace(duration=p['voice_duration'])))
    verify.verify(p['id'],Task());return p

def packet(p):return agent_api.execute('narration_read',{'project_id':p['id'],'section':'verification_takes','take_id':'t0'},None)

def args(p):
    detail=packet(p)
    return {'project_id':p['id'],'expected_revision':p['revision'],'take_id':'t0','evidence_id':detail['evidence_id'],
        'groups':[{'word_start':0,'word_end':2,'text':'周围轰鸣声'},{'word_start':2,'word_end':4,'text':'依然进耳朵'}]}

def test_same_take_queue_is_readonly_complete_and_prioritizes_short_caption(project):
    p=project;before=copy.deepcopy(p)
    out=agent_api.execute('narration_read',{'project_id':p['id'],'section':'verification_takes','limit':1},None)
    row=out['items'][0]
    assert row['take_id']=='t0' and row['priority']==3 and out['next_offset']==1
    assert row['display_text']=='周围的耳机都会有音量降噪' and row['recognized_text']=='周围轰鸣声依然进耳朵'
    assert row['timing_candidates'][0]['caption_index']==0
    detail=packet(p);assert len(detail['words'])==4 and detail['words'][1]['end']==1.2
    assert detail['source_review_windows']==[{'start':0,'seconds':3.25}]
    assert detail['script_candidate']['script_text']=='周围轰鸣声依然进耳朵'
    assert detail['evidence_id'] and core.get_project(p['id'])==before
    tail=verify.read({'project_id':p['id'],'section':'verification_takes','offset':1,'limit':20})
    assert {x['take_id'] for x in tail['items']}=={'t1','t2'} and tail['next_offset'] is None


def test_one_stale_source_review_keeps_other_takes_and_current_audio_readable(project,monkeypatch):
    original=repair.local.for_take;before=copy.deepcopy(project)
    def resolve(p,take,caps):
        if take['take_id']=='t1':raise ValueError('局部复核来源已变化')
        return original(p,take,caps)
    monkeypatch.setattr(repair.local,'for_take',resolve)
    queue=verify.read({'project_id':project['id'],'section':'verification_takes','limit':20})
    assert len(queue['items'])==3
    assert {x['take_id'] for x in queue['items'] if not x['source_evidence_available']}=={'t1'}
    broken=verify.read({'project_id':project['id'],'section':'verification_takes','take_id':'t1'})
    assert broken['words'] and broken['recognized_text']=='第二句保持不变'
    errors=[x for x in broken['source_candidates'] if x['kind']=='source_review_unavailable']
    assert len(errors)==1 and '已变化' in errors[0]['reason']
    assert packet(project)['source_evidence_available']
    assert core.get_project(project['id'])==before


@pytest.mark.parametrize('collapsed',[False,True])
def test_matching_text_cannot_hide_abnormal_compiled_word_clocks(project,monkeypatch,collapsed):
    p=copy.deepcopy(project);r=repair.report(p)
    p['captions'][0]={'start':.1,'end':2.8,'text':r['transcript'][0]['text']}
    words=r['transcript'][0]['words']
    if collapsed:
        for w in words[:3]:w.update(start=.1,end=.1)
    else:
        words[0].update(start=.1,end=1.8)
    # Isolate this clue: no source repeat, caption-speed or cut-edge warning.
    monkeypatch.setattr(repair.source_checks,'findings',lambda *a,**k:[])
    p['voice_compilation']['cut_reviews']=[]
    before=copy.deepcopy(p)
    rows,_=repair.rows_for(p,r);row=next(x for x in rows if x['take_id']=='t0')
    assert row['text_similarity']==1 and not row['timing_candidates']
    assert row['priority']==3 and len(row['compiled_timing_candidates'])==1
    clue=row['compiled_timing_candidates'][0]
    assert clue['source_segments']==[{'take_id':'t0','start':.1,'end':.1 if collapsed else 1.8}]
    assert '仅为复查线索' in clue['explanation'] and p==before


def test_compiled_timing_clues_map_to_original_recording(project,monkeypatch):
    p=copy.deepcopy(project);r=repair.report(p)
    p['voice_compilation']['mapping'][1]['source_start']=103
    r['transcript'][1]['words']=[{'start':3.2,'end':5.2,'text':'它'}]
    monkeypatch.setattr(repair.source_checks,'findings',lambda *a,**k:[])
    rows,_=repair.rows_for(p,r)
    clue=next(x for x in rows if x['take_id']=='t1')['compiled_timing_candidates'][0]
    assert clue['source_segments'][0]['start']==pytest.approx(103.2)
    assert clue['source_segments'][0]['end']==pytest.approx(105.2)


def test_single_take_script_lookup_keeps_full_script_without_realigning_all_takes(project,monkeypatch):
    from backend import content_audit
    p=project;r=repair.report(p)
    expected=content_audit.align(repair.checks.selected_rows(p['voice_compilation']['mapping'],r['transcript']),content_audit.script_lines(p['script']))[0]
    content_audit.analyze(p)  # The separate display audit has its own content cache.
    original=content_audit.align;calls=[]
    def align(rows,lines):
        calls.append((copy.deepcopy(rows),copy.deepcopy(lines)))
        return original(rows,lines)
    monkeypatch.setattr(content_audit,'align',align)
    detail=packet(p)
    assert detail['script_candidate']==expected
    assert len(calls)==1 and [x['take_id'] for x in calls[0][0]]==['t0']
    assert len(calls[0][1])==3

def test_rebuild_uses_irregular_compiled_word_clocks_and_never_changes_audio(project):
    p=project;a=args(p);before=copy.deepcopy(p)
    digest=hashlib.sha256(open(p['voice_compilation']['path'],'rb').read()).hexdigest()
    dry=rebuild.rebuild(a);assert dry['dry_run'] and core.get_project(p['id'])==before
    saved=agent_api.execute('captions_rebuild_take',dict(a,dry_run=False),None);q=core.get_project(p['id'])
    assert saved['revision']==p['revision']+1 and saved['audio_changed'] is False
    assert q['captions'][:2]==[{'start':.1,'end':1.2,'text':'周围轰鸣声'},{'start':1.3,'end':2.8,'text':'依然进耳朵'}]
    assert q['captions'][2:]==p['captions'][1:]
    for key in ('scenes','voice_compilation','narration_draft','listening','audio_ranges','voice_takes','source_transcript'):
        assert q[key]==p[key]
    assert hashlib.sha256(open(q['voice_compilation']['path'],'rb').read()).hexdigest()==digest
    assert not verify.read({'project_id':q['id']})['current']
    verify.verify(q['id'],Task());assert verify.read({'project_id':q['id']})['difference_count']==0

@pytest.mark.parametrize('defect',['stale_revision','stale_evidence','missing_tail','skip','overlap','outside','empty','suppression','cross_caption','overflow','listen'])
def test_unsafe_rebuild_is_atomic(project,defect):
    p=copy.deepcopy(project);a=args(p)
    if defect=='stale_revision':a['expected_revision']-=1
    elif defect=='stale_evidence':a['evidence_id']='old'
    elif defect=='missing_tail':a['groups']=a['groups'][:1]
    elif defect=='skip':a['groups'][1]['word_start']=3
    elif defect=='overlap':a['groups'][1]['word_start']=1
    elif defect=='outside':a['groups'][1]['word_end']=5
    elif defect=='empty':a['groups'][0]['text']='  '
    elif defect=='suppression':p['caption_suppression']=[[.4,.9]]
    elif defect=='cross_caption':p['captions'][0]['end']=3.3
    elif defect=='overflow':a['groups'][0]['text']='非常长的字幕'*28
    else:p['listening']=[{'start':0,'end':2}]
    core.save_project(p)
    # Caption changes invalidate the saved verification before any edit.
    with pytest.raises(ValueError):rebuild.rebuild(dict(a,dry_run=False))
    assert core.get_project(p['id'])==p

def test_rebuild_requires_actual_word_evidence_and_rejects_ambiguous_clock(project):
    p=project;r=repair.report(p);t=repair.take(p,'t0')
    for defect in ('no_words','overlap','crossing','nan'):
        rows=copy.deepcopy(r['transcript'])
        if defect=='no_words':rows[0].pop('words')
        elif defect=='overlap':rows[0]['words'][1]['start']=.2
        elif defect=='crossing':rows[0]['words'][-1]['end']=3.5
        else:rows[0]['words'][0]['start']=float('nan')
        with pytest.raises(ValueError):repair.words_for(t,rows)
    r['transcript'][0].pop('words');core.write_json(verify.destination(p),r)
    detail=packet(p);assert detail['evidence_id'] is None and detail['word_timing_unavailable']

def test_rebuild_full_scope_only_and_schema_rejects_arbitrary_time(project):
    assert 'captions_rebuild_take' in {x['function']['name'] for x in agent_runner.tool_defs('full')}
    for scope in ('inspect','labels','color','audio'):
        assert 'captions_rebuild_take' not in {x['function']['name'] for x in agent_runner.tool_defs(scope)}
    a=args(project);a['groups'][0]['start']=0
    with pytest.raises(ValueError):agent_api.validate_arguments('captions_rebuild_take',a)


def test_preserved_text_fallback_handles_asr_spelling_without_rewriting(project):
    p=project;p['captions'][0]={'start':.1,'end':2.8,'text':'周围轰鸣声，依然进耳朵。'};core.save_project(p)
    verify.verify(p['id'],Task());a=args(p)|{'preserve_text':True}
    a['groups'][0]['text']='周围轰鸣声，';a['groups'][1]['text']='依然进耳朵。'
    saved=agent_api.execute('captions_rebuild_take',a|{'dry_run':False},None)
    q=core.get_project(p['id']);assert saved['text_preserved']
    assert ''.join(c['text'] for c in q['captions'][:2])==p['captions'][0]['text']
    assert [(c['start'],c['end']) for c in q['captions'][:2]]==[(.1,1.2),(1.3,2.8)]
    assert q['voice_compilation']==p['voice_compilation'] and q['scenes']==p['scenes']


@pytest.mark.parametrize('defect',['punctuation','deleted_word','short_flash','split_term'])
def test_preserved_text_fallback_rejects_unsafe_groups(project,defect):
    p=project;p['captions'][0]={'start':.1,'end':2.8,'text':'周围轰鸣声依然进耳朵'}
    if defect=='short_flash':
        r=json.loads(verify.destination(p).read_text('utf8'));r['transcript'][0]['words'][0]['end']=.2;core.write_json(verify.destination(p),r)
    if defect=='split_term':p['captions'][0]['text']='周围轰鸣声骨传导拾音'
    core.save_project(p);verify.verify(p['id'],Task());a=args(p)|{'preserve_text':True,'dry_run':False}
    if defect=='punctuation':a['groups'][0]['text']+='，'
    elif defect=='deleted_word':a['groups'][0]['text']='轰鸣声'
    elif defect=='short_flash':a['groups']=[{'word_start':0,'word_end':1,'text':'周围'},{'word_start':1,'word_end':4,'text':'轰鸣声依然进耳朵'}]
    else:a['groups']=[{'word_start':0,'word_end':3,'text':'周围轰鸣声骨传导拾'},{'word_start':3,'word_end':4,'text':'音'}]
    with pytest.raises(ValueError):agent_api.execute('captions_rebuild_take',a,None)
    assert core.get_project(p['id'])==p

def test_source_excerpts_exclude_padding_and_separate_boundary_words(monkeypatch):
    r={'id':'review','start':0,'end':4,'captions':[{'words':[
        {'start':0,'end':.8,'text':'未选重录'}, {'start':.9,'end':1.1,'text':'跨首'},
        {'start':1.2,'end':2.8,'text':'完整正确句'}, {'start':2.9,'end':3.1,'text':'跨尾'},
        {'start':3.2,'end':4,'text':'未选尾音'}]}]}
    monkeypatch.setattr(repair.local,'load',lambda *a:r)
    result=repair.source_excerpts({}, {'source_start':1,'source_end':3},[{'review_id':'review'}])
    assert result[0]['complete_words_text']=='完整正确句' and result[0]['covers_selection']
    assert [w['text'] for w in result[0]['boundary_words']]==['跨首','跨尾']
    assert all(w['crosses_selection_boundary'] for w in result[0]['boundary_words'])

def test_source_excerpts_prefer_complete_current_reviews_and_bound_output(monkeypatch):
    def load(p,rid):
        if rid=='stale':raise ValueError('stale')
        n=int(rid)
        return {'id':rid,'start':0 if n<4 else 2,'end':4,'created':str(n),'captions':[{'words':[{'start':2,'end':2.5,'text':rid}]}]}
    monkeypatch.setattr(repair.local,'load',load)
    result=repair.source_excerpts({}, {'source_start':1,'source_end':3},[{'review_id':str(i)} for i in range(6)]+[{'review_id':'stale'}])
    assert [r['review_id'] for r in result]==['3','2','1']

def test_pending_review_source_is_not_silently_treated_as_spoken_truth(project):
    p=project;r=repair.report(p);rows,clues=repair.rows_for(p,r)
    assert any(x['priority']>0 for x in rows)
    assert '非听审' in repair.SCOPE and not any('approved' in row for row in rows)
    q=copy.deepcopy(p);q['script']='文稿改动';core.save_project(q)
    assert not verify.read({'project_id':p['id'],'section':'verification_takes'})['current']


def test_real_voiced_cut_is_visible_even_when_asr_text_matches(project):
    p=project;r=repair.report(p);before=copy.deepcopy(p)
    rows,_=repair.rows_for(p,r);second=next(x for x in rows if x['take_id']=='t1')
    assert second['text_similarity']==1 and second['priority']==3
    assert {x['edge'] for x in second['cut_edge_candidates']}=={'head','tail'}
    assert all(x['rms_dbfs']>-40 for x in second['cut_edge_candidates'])
    assert p==before  # A detector cannot silently move a deliberate cut.
    q=copy.deepcopy(p)
    for cut in q['voice_compilation']['cut_reviews']:
        for edge in cut['edge_metrics'].values():edge.update(quiet=True,rms_dbfs=-70)
    rows,_=repair.rows_for(q,r)
    assert not any(x['cut_edge_candidates'] for x in rows)

def test_real_prepared_export_changes_subtitles_keeps_locked_mix(project,tmp_path):
    from PIL import Image
    import cv2
    from backend import production_build,production,render
    p=copy.deepcopy(project);image=tmp_path/'background.png';Image.new('RGB',(1920,1080),(40,40,40)).save(image)
    p['auto_sfx']=False
    p['assets']=[{'id':'a','kind':'image','path':str(image),'name':'静态背景','duration':0,'width':1920,'height':1080,'fingerprint':core.fingerprint(image)}]
    p['scenes']=[{'id':'s','asset_id':'a','source_in':0,'frames':p['voice_compilation']['total_frames']}];core.save_project(p)
    production_build.prepare(p['id'],Task(),p['revision']);p=core.get_project(p['id'])
    audio=Path(p['production']['plan']['audio']);before=hashlib.sha256(audio.read_bytes()).hexdigest()
    rebuild.rebuild(dict(args(p),dry_run=False));q=core.get_project(p['id'])
    assert production.status(q,True)['ready']
    assert q['production']['plan']['audio']==str(audio) and hashlib.sha256(audio.read_bytes()).hexdigest()==before
    assert q['production']['plan']['scenes']==p['production']['plan']['scenes']
    out=render.render_project(q['id'],Task(),start=0,seconds=3)
    assert out['checks']['full_decode'] and out['checks']['frames']==90
    v=cv2.VideoCapture(out['path']);frames=[]
    try:
        for t in (.3,1.6):
            v.set(cv2.CAP_PROP_POS_MSEC,t*1000);ok,f=v.read();assert ok
            strip=f[900:1050];assert (strip>180).any();frames.append(strip)
    finally:v.release()
    assert not np.array_equal(frames[0],frames[1])
