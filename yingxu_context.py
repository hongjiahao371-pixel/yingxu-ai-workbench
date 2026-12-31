"""Optional post-cut check, kept separate from the measured A/B engine."""
import argparse
from copy import deepcopy
from pathlib import Path
import json
from backend import auto_director as ad, revision_review as rr, story_review as story, edit_craft


def context(cfg,plan,policy):
    result=deepcopy(plan);log=[]
    for u,s in zip(cfg['units'],result['segments'],strict=True):
        rr.need(u['id']==s['id'] and sum(x[2] for x in s['shots'])==u['frames'],'段落或时长不符')
        fps=cfg['fps'];spans=list(ad.spans(s['shots']))
        locked=u.get('locked') or s.get('locked') or u['id'] in policy.get('protected',[])
        def intervals(wanted):
            ranges=[]
            for l,r,x in spans:
                key,t,n,v,*_=x;src=cfg['assets'][key]
                a,b=story._inside(src,(l,r,x),fps)
                for role in set(src.get('roles',[])) & set(wanted):
                    p,q=src.get('role_bounds',{}).get(role,(None,None))
                    if p is None:lo,hi=a,b
                    else:
                        rr.need(src['start']<=p<q<=src['end'] and v>0,'原片时间标注无效')
                        lo,hi=max(a,l+round((p-t)*fps/v)),min(b,l+round((q-t)*fps/v))
                    if lo<hi:ranges.append((lo,hi))
            return edit_craft.merge(ranges)
        def note(kind,old,new,why,advisory=False):
            log.append(dict(id=u['id'],kind=kind,original=old,proposal=new,applied=not locked and not advisory,reason=why))
        labels=[];all_labels=s.get('labels',[])
        for i,item in enumerate(all_labels):
            a,b,loc,style,text=item
            rule=next((d for d in policy.get('labels',[]) if any(w and w in text for w in d['contains'])),None)
            if not rule:
                labels.append(item);continue
            windows=intervals(rule['roles'])
            if any(l<=a and b<=r for l,r in windows):
                labels.append(item);continue
            moved=None;possible=[]
            if rule.get('movable'):
                prev=labels[-1][1] if labels else 0
                nxt=all_labels[i+1][0] if i+1<len(all_labels) else u['frames']
                for l,r in windows:
                    l=max(l,prev);r=min(r,nxt)
                    if r-l<round(fps*max(.9,len(rr.clean(text))*.14+.2)):continue
                    start=max(l,min(a,r-min(b-a,r-l)));end=min(r,start+b-a)
                    if abs(start-a)>fps*policy.get('search_seconds',2):continue
                    if any(story._hits(start,end,x,y) and cfg['assets'][q[0]].get('reading') for x,y,q in spans):continue
                    possible.append((abs(start-a),start,end))
            if possible:
                _,start,end=min(possible);moved=[start,end,loc,style,text]
            note('图注',item,moved,'示例移到可见动作' if moved else '未找到足够长的对应画面，建议撤下图注')
            if locked or moved:labels.append(item if locked else moved)
        if 'labels' in s:s['labels']=labels
        cues=[]
        for f,sound in s.get('fx',[]):
            rule=policy.get('sounds',{}).get(sound)
            why=None
            if rule:
                if u['id'] in rule.get('exclude_units',[]):why='此段没有发生这一事件'
                elif 'roles' in rule and not any(l<=f<r for l,r in intervals(rule['roles'])):why='音效起点未见关联主体'
                elif 'cut_tolerance' in rule and not any(abs(l-f)<=rule['cut_tolerance'] for l,r,x in spans[1:]):why='附近没有对应剪点'
            # A sound may anticipate an offscreen event or fill a natural
            # speech pause. Require explicit opt-in to remove it.
            advisory=not (rule or {}).get('apply',False)
            if why:note('音效',[f,sound],None,why,advisory)
            if locked or advisory or not why:cues.append([f,sound])
        if 'fx' in s:s['fx']=cues
    rr.need(all(x['shots']==y['shots']for x,y in zip(plan['segments'],result['segments'])),'画面发生变化')
    return dict(source=rr.digest(plan),schema=rr.digest(cfg),policy=rr.digest(policy),
                result=rr.digest(result),plan=result,changes=log,verified=False)


def main():
    p=argparse.ArgumentParser(description='映序 · 在换镜后核对图注与提示音。输出独立建议，重新渲染前未核验。')
    for k in ('schema','plan','policy','out'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args()
    record=context(*(json.loads(path.read_text('utf-8-sig')) for path in (a.schema,a.plan,a.policy)))
    with a.out.open('x',encoding='utf8')as f:json.dump(record,f,ensure_ascii=False,indent=2)
    print(len(record['changes']),'处建议')


if __name__=='__main__':main()