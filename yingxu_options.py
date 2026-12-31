"""Local review suggestions only. Never changes the initial cut or any saved project."""
import argparse
from copy import deepcopy
from pathlib import Path
import json
from backend import edit_craft as craft, revision_review as review

def quality(row):
    # Only comparable facts from the same set of explicit markers.
    matches=row['craft']['timing']['matches']
    return (tuple(row['after']),-sum(z['ok'] for z in matches),-sum(z['longest'] for z in matches))

def proposals(schema,plan):
    fps=schema['fps']
    if not 0<fps<=240:raise ValueError('不支持此帧率')
    minimum=schema.get('min_frames',1)
    if type(minimum)!=int or minimum<1:raise ValueError('最短镜头长度非法')
    plan=deepcopy(plan)
    base=review.evaluate(schema,plan)[1]
    messages=[]
    for section,unit,seg in zip(base['sections'],schema['units'],plan['segments']):
        if len(seg['shots'])>6:raise ValueError('候选比较仅支持每段最多六镜的紧凑方案')
        summary=[]
        assets=schema['assets']
        sub=dict(fps=fps,units=[unit],assets=assets,min_frames=minimum)
        def evaluate(proposal):
            # Never apply unrelated label or timing changes on another section.
            candidate=deepcopy(proposal)
            if unit.get('events'):
                trial,diag=review.evaluate(sub,dict(segments=[candidate]),correct=True)
                candidate['shots']=trial['segments'][0]['shots']
            return candidate,review.evaluate(sub,dict(segments=[candidate]))[1]['sections'][0]
        def consider(label,item):
            nonlocal best
            c,row=evaluate(item)
            if any(x['ok'] and not y['ok'] for x,y in zip(section['craft']['timing']['matches'],row['craft']['timing']['matches'])):
                return
            if any(x['actual'] is not None and abs(x['delta'])<=unit.get('tolerance',3) and
                   (y['actual'] is None or abs(y['delta'])>unit.get('tolerance',3)) for x,y in zip(section['events'],row['events'])):
                return
            if quality(row)<quality(best[1]):best=(c,row,label)
        best=(seg,section,'')
        # A contact just beyond the cut can be included by borrowing a short tail.
        for i in range(len(seg['shots'])-1):
            h=seg['shots'][i]
            if not any(mark[0]==h[0] for mark in unit.get('events',[])):continue
            for offset in (round(.22*fps),round(.38*fps),round(.55*fps)):
                if seg['shots'][i+1][2]-offset<minimum:continue
                new=deepcopy(seg)
                new['shots'][i][2]+=offset
                new['shots'][i+1][2]-=offset
                consider(f'将镜头 {i+1} 的出点后移 {offset} 帧，核听接触声',new)
        if not unit.get('events') and unit.get('beats'):
            # Only reposition a clip already selected by the editor, never insert a source.
            linked=set(v for b in unit['beats'] for v in b['assets'])
            for i,item in enumerate(seg['shots']):
                if item[0] not in linked:continue
                for j in range(len(seg['shots'])):
                    if i==j:continue
                    new=deepcopy(seg)
                    new['shots'].insert(j,new['shots'].pop(i))
                    consider(f'将原镜头 {i+1} 调到段内第 {j+1} 位，回看接点与原图注',new)
        if not unit.get('events') and unit.get('beats'):
            # A still can borrow frames from its neighbours without exhausting its source.
            current,_,desc=best
            for goal in unit['beats']:
                a,b=goal['range']
                if b-a<minimum:continue
                left=0
                for j,item in enumerate(current['shots']):
                    right=left+item[2]
                    if item[0] in goal['assets'] and assets[item[0]].get('still') and j>0 and j+1<len(current['shots']) and a<=left and b>=right:
                        new=deepcopy(current)
                        shots=new['shots']
                        shots[j-1][2]-=left-a
                        shots[j+1][2]-=b-right
                        shots[j][2]=b-a
                        if min(x[2]for x in shots)>=minimum:
                            consider((desc+'。' if desc else '')+f'静态读数与关键句对齐到 {a}–{b} 帧',new)
                    left=right
        suggested,row,reason=best
        if reason:
            summary.append(reason)
            seg['shots']=suggested['shots']
        # Cues in this format are anchored in sequence frames. Only suggest removing
        # redundant accents by a verified contact, or adding a dip at explicit quiet.
        hits=[e['actual'] for e in row['events'] if e['actual'] is not None and abs(e['delta'])<=unit.get('tolerance',3)]
        if hits and seg.get('fx'):
            ok=[x for x in seg['fx'] if not any(abs(f-x[0])<fps*.20 for f in hits)]
            if len(ok)<len(seg['fx']):
                summary.append('实拍动作附近有额外音效，建议先独听动作声')
                seg['fx']=ok
        for h in unit.get('sound_intent',[]):
            if h['type']!='quiet' or seg.get('dips') or not seg.get('music',[0])[0]:continue
            a,b=h['range']
            seg['dips']=[[a,b,-6]]
            summary.append(f'第 {a}–{b} 帧建议压低配乐 6 dB 后复听')
        if summary:messages.append(dict(id=unit['id'],suggestions=summary))
    _,after=review.evaluate(schema,plan)
    return dict(mode='suggestion_only',changes=messages,plan=plan,before=base,after=after)

if __name__=='__main__':
    p=argparse.ArgumentParser(description='只读比较已有镜头的可选放置方式，需另行回看')
    for key in ['schema','plan','out']:p.add_argument('--'+key,type=Path,required=True)
    args=p.parse_args()
    def load(f):return json.loads(f.read_text('utf-8-sig'))
    data=proposals(load(args.schema),load(args.plan))
    with args.out.open('x',encoding='utf8') as dst:json.dump(data,dst,ensure_ascii=False,indent=2)
    print(data['changes'])
