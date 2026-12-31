"""Read-only neighbourhood audit for a frozen edit. No rendering, learning or file discovery."""
import argparse,json
from pathlib import Path
from backend.auto_director import spans
from backend.revision_review import digest, evaluate

def audit(schema,plan):
    fps=schema['fps']
    _,review=evaluate(schema,plan)
    items=[]
    offset=0
    for u,seg in zip(schema['units'],plan['segments']):
        def flag(f,kind,desc):
            items.append(dict(section=u['id'],frame=f,master_frame=offset+f,seconds=round((offset+f)/fps,4),kind=kind,detail=desc))
        allowed={k for g in u.get('beats',[]) for k in g.get('visual_check',[])}
        for start,stop,x in spans(seg['shots']):
            k,t,n,v=x[:4]
            asset=schema['assets'][k];vis=asset.get('visual',{})
            if k not in allowed or not vis.get('supported') or not vis.get('activity'):continue
            a,b=vis['supported'];end=t+n*v/fps
            length=min(b,end)-max(t,a)
            if length<=0:
                desc=f'{k} 使用源片 {t:.2f}–{end:.2f} 秒，未覆盖「{vis["query"][1]}」候选 {a:.2f}–{b:.2f} 秒，核对是否需要铺垫。'
                flag(start,'动作候选在镜外',desc)
        points=sorted(seg.get('fx',[]))
        for i,(f,key) in enumerate(points):
            if key!='chime':continue
            others=[at for at,k in points[i+1:] if k==key and at-f<fps*2.5]
            if others:
                flag(f,'提示音重复',f'第 {f}、{others[0]} 帧都响起 chime，请核听是否暗示多次通知。')
    # A suggestion can never promote an unverified render.
        offset+=u['frames']
    return dict(plan=digest(plan),schema=digest(schema),frames=offset,
        notes='只读。变化区和视觉候选不代表真实事件，铺垫、节拍或故意重复可保留。',flags=items)

def main():
    parser=argparse.ArgumentParser(description='映序 · 只读检查关键句附近的其他镜头与提示音')
    for key in ['schema','plan','out']:parser.add_argument('--'+key,required=True,type=Path)
    args=parser.parse_args()
    def read(p):return json.loads(p.read_text('utf-8-sig'))
    result=audit(read(args.schema),read(args.plan))
    with args.out.open('x',encoding='utf8') as out:json.dump(result,out,ensure_ascii=False,indent=2)
    print(len(result['flags']),'处提示')
if __name__=='__main__':main()
