"""Re-recognize the compiled waveform; never treat planned captions as heard audio."""
from __future__ import annotations
import json,re
from difflib import SequenceMatcher
from . import core,media,narration,narration_checks as checks

VERSION='compiled-asr-v2'
ANALYSIS_VERSION='short-repeats-v3'
SCOPE='重新解码精剪口播并用本机 large-v3 模型识别；文字差异只是待查线索，不代表漏字、重录或听感已确认。不会自动改字幕、选段或原始识别。试听插入在这份纯口播音轨中为静音，不验证试听内容。'


def binding(p):
    if not p.get('voice_compilation'):raise ValueError('先生成精剪口播，再识别实际生成音轨')
    path=narration.audio_path(p);compiled=p['voice_compilation']
    return {'version':VERSION,'analysis_version':ANALYSIS_VERSION,'model':'faster-whisper/'+media.SPEECH_MODEL,'compiled_id':compiled['id'],
            'audio_fingerprint':core.fingerprint(path),'captions_signature':narration.digest(p['captions']),
            'mapping_signature':narration.digest(compiled['mapping']),'script_signature':narration.digest(p.get('script',''))}


def destination(p):return core.project_dir(p['id'])/'narration_verification.json'


def text_index(captions):
    text=[];spans=[]
    for c in captions:
        # Word timestamps retain useful cut-point localization; use cue times when absent.
        for row in c.get('words') or [c]:
            value=checks.normalize(row.get('text',''));text.append(value)
            spans.extend([{'start':row['start'],'end':row['end']}]*len(value))
    return ''.join(text),spans


def window(spans,start,end):
    if not spans:return None
    selected=spans[max(0,start):end] or spans[min(start,len(spans)-1):min(start,len(spans)-1)+1]
    return {'start':min(x['start'] for x in selected),'end':max(x['end'] for x in selected)}


def findings(p,recognized):
    expected,es=text_index(p['captions']);actual,rs=text_index(recognized);rows=[]
    for tag,a,b,c,d in SequenceMatcher(None,expected,actual,autojunk=False).get_opcodes():
        if tag=='equal':continue
        ew=window(es,a,b);rw=window(rs,c,d);bounds=[x for x in (ew,rw) if x]
        start=min(x['start'] for x in bounds) if bounds else 0
        end=max(x['end'] for x in bounds) if bounds else 0
        rows.append({'kind':'asr_text_difference','operation':tag,'expected_text':expected[a:b],
                     'recognized_text':actual[c:d],'expected_window':ew,'recognized_window':rw,
                     'start':start,'end':end,'source_segments':checks.source_segments(p['voice_compilation']['mapping'],start,end),
                     'explanation':'对照实际音轨、原始字音与文稿；可能是识别差异，不要仅改字幕来消除提示。'})
    # Immediate repeated strings also catch duplicates inside a single ASR cue.
    matches=list(re.finditer(r'(.{2,40}?)\1',actual))+list(re.finditer(r'([但而那我这它就是])\1',actual))
    for m in sorted(matches,key=lambda x:x.start()):
        phrase=m.group(1)
        if len(phrase)<4 and not re.search(r'[\u4e00-\u9fff]',phrase):continue
        first=window(rs,m.start(),m.start()+len(phrase));second=window(rs,m.start()+len(phrase),m.end())
        if len(phrase)<4 and second['start']-first['end']>.8:continue
        bounds=window(rs,m.start(),m.end())
        rows.append({'kind':'asr_repeat_candidate','text':phrase,**bounds,
                     'occurrences':[first,second],
                     'source_segments':checks.source_segments(p['voice_compilation']['mapping'],**bounds),
                     'explanation':'实际音轨识别出现连续相同文字；核对是否重录、识别错误或有意重复。'})
    return rows


def verify(pid,task):
    p=core.get_project(pid);before=binding(p);dest=destination(p)
    cached=None;reused=False
    if dest.is_file():
        cached=json.loads(dest.read_text('utf8'))
        if cached.get('binding')==before:return summary(p,cached)|{'cached':True}
    audio_keys=('version','model','compiled_id','audio_fingerprint')
    reused=bool(cached and all(cached.get('binding',{}).get(k)==before[k] for k in audio_keys))
    if reused:
        task.update(3,'实际音轨未变，复用真实识别重新对照当前字幕与文稿')
        captions=cached['transcript'];duration=cached['duration'];engine=cached.get('engine',{})
        recognition=cached.get('recognition',{'mode':'whole_file'})
    elif p['voice_compilation']['duration']>60 and len(p['voice_compilation']['mapping'])>1:
        from . import narration_windows
        captions,duration,engine,recognition=narration_windows.recognize(p,task)
    else:
        task.update(3,'重新识别实际精剪口播音轨')
        captions,info=media.recognize_file(narration.audio_path(p),task);duration=info.duration;engine=dict(media.WHISPER_ENGINE)
        recognition={'mode':'whole_file'}
    task.check();rows=findings(p,captions)
    if binding(core.get_project(pid))!=before:raise ValueError('复核期间音轨或文字依据改变，未保存过期结果')
    report={'binding':before,'engine':engine,'created':core.now(),'duration':duration,'transcript':captions,'issues':rows,'recognition_reused':reused,'recognition':recognition,
            'script_coverage':checks.coverage(p.get('script',''),captions),'scope':SCOPE}
    core.write_json(dest,report);task.update(99,'实际音轨识别完成；差异需逐处核对')
    return summary(p,report)|{'cached':False,'recognition_reused':reused}


def summary(p,report):
    lines=report['script_coverage'];rows=report['issues']
    repeats=[(i,x) for i,x in enumerate(rows) if x['kind']=='asr_repeat_candidate']
    # Keep likely retakes visible even when hundreds of ordinary ASR spelling
    # differences precede them. These remain candidates, never automatic cuts.
    priority=[{k:row[k] for k in ('text','start','end')}|{'issue_index':i}
              for i,row in repeats[:8]]
    return {'project_id':p['id'],'revision':p['revision'],'available':True,'current':True,'binding':report['binding'],
            'created':report['created'],'engine':report.get('engine',{}),'duration':report['duration'],'transcript_count':len(report['transcript']),
            'recognition':{k:v for k,v in report.get('recognition',{'mode':'whole_file'}).items() if k!='windows'},
            'difference_count':sum(x['kind']=='asr_text_difference' for x in rows),
            'repeat_candidate_count':len(repeats),'repeat_candidates':priority,
            'repeat_candidates_more':len(repeats)>8,
            'repeat_review_note':'优先核对这些实际编译音轨的重复识别候选，不要用原始选段audit代替。按issue_index读取verification_issues可取源片映射；候选可能是识别错误或有意重复，不自动删除。',
            'next_repeat_page':({'section':'verification_issues','offset':repeats[8][0],'limit':8} if len(repeats)>8 else None),
            'script_lines':len(lines),'script_text_to_check':sum(x['status']=='text_not_matched' for x in lines),
            'scope':SCOPE}


def read(args):
    p=core.get_project(args['project_id']);base={'project_id':p['id'],'revision':p['revision'],'available':False,'current':False,'scope':SCOPE}
    try:current=binding(p)
    except (ValueError,OSError) as e:return base|{'reason':str(e),'total':0,'items':[],'next_offset':None}
    dest=destination(p)
    if not dest.is_file():return base|{'reason':'尚未运行 narration_verify 识别实际精剪音轨','total':0,'items':[],'next_offset':None}
    result=json.loads(dest.read_text('utf8'))
    if result.get('binding')!=current:return base|{'reason':'精剪音轨或复核依据已改变，重新运行 narration_verify','total':0,'items':[],'next_offset':None}
    brief=summary(p,result);section=args.get('section','verification')
    if section=='verification':return brief
    if section=='verification_takes':
        from . import narration_repair
        return narration_repair.read(p,result,args)
    if section=='verification_signal':
        from . import narration_signal
        return narration_signal.read(p,result,args)
    if section=='verification_gaps':
        from . import narration_coverage
        return narration_coverage.read(p,result,args)
    key={'verification_transcript':'transcript','verification_issues':'issues','verification_script':'script_coverage'}[section]
    rows=result[key];offset=args.get('offset',0);end=offset+args.get('limit',30)
    return brief|{'total':len(rows),'items':rows[offset:end],'next_offset':end if end<len(rows) else None}
