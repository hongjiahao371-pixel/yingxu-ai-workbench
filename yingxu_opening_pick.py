"""Select a screened opening as a new, unverified draft. Never change the audit."""
from copy import deepcopy
import argparse
from hashlib import sha256
import json
from pathlib import Path
from backend import revision_review as rr, aesthetic_review, context_link, semantic_recheck


def select(schema,plan,report,unit,pick,folder):
    rr.need(schema.get('edition') in (41,42,43,44,45,46,47) and report.get('engine')=='0.'+str(schema.get('edition')) and report.get('verified')
            and report['schema']==rr.digest(schema) and report['result']==rr.digest(plan),'需要同一份已核验的 0.41 至 0.47 稿')
    rr.need(type(unit)==int and 1<=unit<=len(plan['segments']),'段号从 1 开始')
    u=schema['units'][unit-1];row=report['sections'][unit-1]
    base=plan['segments'][unit-1]
    test=row.get('trials41',{})
    choices=test.get('candidates',[])
    rr.need(choices and choices[test['selected']]['shots']==base['shots'],'当前开场已改变或没有试剪')
    rr.need(type(pick)==int and 1<=pick<=len(choices),'候选号从 1 开始')
    candidate=choices[pick-1]
    media=candidate['media'];root=Path(folder).resolve(strict=True)
    src=(root/media['file']).resolve(strict=True)
    rr.need(src.parent==root and src.suffix.lower()=='.mp4' and sha256(src.read_bytes()).hexdigest()==media['sha256'],'候选视频与原记录不符')
    rr.need(media['frames']==u['frames'],'试剪时长已改变')
    new=deepcopy(plan)
    trial=deepcopy(base);trial['shots']=deepcopy(candidate['shots'])
    rr.need(aesthetic_review._valid(schema,u,trial),'候选时间线超出范围')
    if trial['shots']!=base['shots']:
        rr.need(not (u.get('locked') or u.get('preserve_shots') or base.get('locked')),'开场已锁定')
        trial,_=context_link.apply(schema,u,base,trial)
        trial,_=semantic_recheck.refine(schema,u,base,trial)
    new['segments'][unit-1]=trial
    rr.need(rr.evaluate(schema,new)[1]['summary']['errors']==0,'新稿未通过硬约束')
    return new


def main():
    p=argparse.ArgumentParser(description='从已试剪的开场另存新稿，不替换已交付的片子')
    for k in ('schema','plan','audit','folder','out'):
        p.add_argument('--'+k,type=Path,required=True)
    p.add_argument('--unit',type=int,default=1)
    p.add_argument('--pick',type=int,required=True)
    a=p.parse_args()
    def read(path):return json.loads(path.read_text('utf-8-sig'))
    new=select(read(a.schema),read(a.plan),read(a.audit),a.unit,a.pick,a.folder)
    with a.out.open('x',encoding='utf-8')as f:json.dump(new,f,ensure_ascii=False,indent=2)
    print('已另存待渲染稿。请重新渲染和核验，旧分数及旧交付状态不随新稿转移。')


if __name__=='__main__':main()
