"""Trace a visible label through an automatic picture change without modifying a project."""
import json, re, argparse, math
from pathlib import Path
from backend import revision_review as rr
from backend.auto_director import spans

def trace(cfg,before,chosen,audit):
    rr.need(audit.get('engine')=='0.'+str(cfg.get('edition')) and cfg.get('edition') in (40,41,42,43,44,45,46,47) and audit.get('verified')
        and audit.get('result')==rr.digest(chosen) and audit.get('schema')==rr.digest(cfg),'仅接受绑定原清单的 0.40 至 0.47 实拍审核记录')
    rr.need(audit.get('source')==rr.digest(before),'与原始提交不符，请使用对应稿件')
    notes=[];check=0;seen=0
    fps=cfg['fps']
    rr.need(math.isfinite(fps) and 0<fps<=240,'帧率无效')
    for i,(u,x,y,row) in enumerate(zip(cfg['units'],before['segments'],chosen['segments'],audit['sections'],strict=True)):
        screen=row['screening']
        cand=screen['candidates']
        rr.need(len(cand)==1 and cand[0]['hash']==audit['video'] and cand[0]['plan']==rr.digest(y),'仅支持已绑定本稿原片的单候选')
        obs=cand[0].get('content',{}).get('observations',[])
        for a,b,pos,kind,caption in y.get('labels',[]):
            if kind not in ('tag','note'):continue
            check+=1
            matches=[z for z in x.get('labels',[]) if z[4]==caption and z[3]==kind]
            if len(matches)!=1:continue
            aa,bb=matches[0][:2]
            if aa>=bb:continue
            def evidence(k,start,stop):
                return [(max(start,l),min(stop,r),v[0])for l,r,v in spans(k['shots']) if l<stop and r>start]
            old=evidence(x,aa,bb);new=evidence(y,a,b)
            if not old or not new:continue
            obs_sorted=sorted(obs,key=lambda v:v['frame'])
            for l,r,k in new:
                if any(k==p for _,_,p in old):continue
                if r-l<max(4,round(fps*.20)):continue
                if re.search(r'[?？]|还是|对比|样本示意|示意图|是否|判断',caption):continue
                visible=[o for o in obs_sorted if l<=o['frame']<r and '已检出「'+caption+'」' in o['text']]
                confirmed=[o for o in visible if o['status']!='uncertain']
                if len(visible)>=2:seen+=1
                strong=bool(len(confirmed)>=3 and confirmed[-1]['frame']-confirmed[0]['frame']>=fps*.2)
                names=list(dict.fromkeys(o['subject']for o in confirmed))
                notes.append(dict(section=i+1,range=[l,r],title=caption,sources=list(dict.fromkeys(t for _,_,t in old)),
                     replacement=k,visible=len(visible),subjects=names,continuousEvidence=strong,
                     message='画面已换源，图注仍在，请对照实片确认动作。' if strong else '换源后沿用了原图注，可辨样本不足，请人工复核。'))
    return dict(sha256=audit['video'],checked=check,observed=seen,items=notes,
                scope='提示只反映换源及图注明确可见的证据，不能单独证明含义矛盾。未重选、未修改工程或评分。')

def main():
    p=argparse.ArgumentParser(description='查看已渲染初剪或复审中换源后沿用的动作图注')
    for k in ['schema','before','chosen','audit','out']:p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args()
    if a.out.exists():p.error('请另选输出位置')
    def load(f):return json.loads(f.read_text('utf-8-sig'))
    before,_=rr.parse_response(a.before.read_text('utf-8-sig'),limit=4000000)
    result=trace(load(a.schema),before,load(a.chosen),load(a.audit))
    with a.out.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,ensure_ascii=False)
if __name__=='__main__':main()
