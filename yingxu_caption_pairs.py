"""Read-only QA of paired ordinal labels in a verified assembly."""
import argparse
import json
import re
from pathlib import Path
from backend import revision_review as rr

PAIR = re.compile(r'^(样本|案例|方案|例子|步骤|情况|第)\s*([一二三四五六七八九1-9ABC])(?:个|种|步|张|组|条)?(?=$|[｜|·、.，：:\s—-])',re.I)

def index(text):
    match=PAIR.match(text.strip())
    if not match:return
    prefix,char=match.groups()
    for series in ('一二三四五六七八九','123456789','ABC'):
        if char.upper() in series:return prefix,series,series.index(char.upper())

def pairs(before,after):
    """Warn only about a missing earlier label actually present in this submission."""
    result=[]
    old={v[-1]:index(v[-1]) for v in before}
    for start,_,_,_,label in after:
        current=index(label)
        if not current:continue
        p,series,n=current
        if not n:continue
        prior=p,series,n-1
        if any(index(v[-1])==prior and v[0]<start for v in after):continue
        if prior in old.values():
            result.append(dict(frame=start,kind='图注成组检查',action='review',text=f'「{label}」前的「{p}{series[n-1]}」已撤下或移后。核对编号，保留独立成立的动作描述。'))
    return result

def inspect(cfg,source,corrected,proof):
    rr.need(proof.get('engine')=='0.'+str(cfg.get('edition')) and cfg.get('edition') in (41,42,43,44,45,46,47) and proof.get('verified')
            and proof.get('schema')==rr.digest(cfg) and proof.get('source')==rr.digest(source)
            and proof.get('result')==rr.digest(corrected),'需提供同一次已渲染的单稿与复核记录')
    rows=[]
    for u,orig,s,r in zip(cfg['units'],source['segments'],corrected['segments'],proof['sections'],strict=True):
        c=r['screening']['candidates']
        rr.need(len(c)==1 and c[0]['plan']==rr.digest(s) and c[0]['hash']==proof['video'],'仅支持与实片绑定的单候选')
        events=[z for z in r.get('linkage',()) if z['kind']=='图注语义复核']
        rows.append(dict(section=u['id'],before=orig['labels'],after=s['labels'],semantic=events,pairs=pairs(orig['labels'],s['labels'])))
    return dict(video=proof['video'],sections=rows)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='单稿成对图注只读复核')
    for arg in ('schema','source','corrected','proof','out'):
        parser.add_argument('--'+arg,required=True,type=Path)
    args=parser.parse_args()
    def read(p):return json.loads(p.read_text('utf-8-sig'))
    result=inspect(read(args.schema),rr.parse_response(args.source.read_text('utf-8-sig'))[0],read(args.corrected),read(args.proof))
    with args.out.open('x',encoding='utf-8') as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
