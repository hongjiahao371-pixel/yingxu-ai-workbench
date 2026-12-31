"""Offline audition for full renders produced by the compact edit pipeline."""
import argparse,json
from pathlib import Path
from backend import narrative_selection as ns, revision_media as rm, joint_review, render_probe, story_review


def read(f):
    return json.loads(Path(f).read_text('utf-8-sig'))


def inspect(cfg,record,path,tracks=None):
    plan,r=record['plan'],record['report']
    if not r.get('verified'):
        proof=rm.scan(path,cfg,plan,r,voice=(tracks or {}).get("voice_paths"))
        rm.attach(r,proof)
        cuts=[(s['offset']+v)/cfg['fps'] for s in proof['sections'] for v in s['cuts']]
        r['picture_check']=render_probe.inspect_render(path,cuts,dense=True)
        av=joint_review.inspect(path,cfg,plan,**(tracks or {}))
        av['sha256']=rm.fingerprint(path)
        story_review.attach(r,av)
    return plan,r,path


def main():
    p=argparse.ArgumentParser(description='映序 · 同一主剪两轮成片择优及回验')
    for k in ('schema','out'):p.add_argument('--'+k,type=Path,required=True)
    for k in ('draft','revision','finish'):p.add_argument('--'+k,nargs=2,type=Path,metavar=('方案及报告','视频文件'))
    for stage in ('draft','revision','finish'):
        p.add_argument('--'+stage+'-tracks',type=Path,help='本稿的本地语音、音效和配乐分轨清单')
        p.add_argument('--'+stage+'-templates',type=Path,help='与本稿一致的图注模板清单')
    p.add_argument('--panel',type=Path,help='0.42 及以后版本的完整候选片视觉复评收件目录')
    args=p.parse_args();cfg=read(args.schema)
    if args.out.exists():p.error('请另选尚不存在的输出路径')
    def candidate(stage):
        x=getattr(args,stage)
        rec=read(x[0])
        tracks=getattr(args,stage+'_tracks')
        templates=getattr(args,stage+'_templates')
        if rec['report'].get('verified') and (templates or tracks):
            p.error('重测时请提供渲染前的方案，防止复用已签发的旧记录')
        if templates:
            rec['report']['label_templates']=read(templates)
        stems=read(tracks) if tracks else {}
        if (not isinstance(stems,dict) or set(stems)-{'voice_paths','bed_paths','fx_paths'}
                or any(not isinstance(v,list) or len(v)!=len(cfg['units']) for v in stems.values())):
            p.error('分轨应为每段一个本机路径的有序数组')
        return inspect(cfg,rec,x[1],stems)
    if args.finish and not (args.draft or args.revision):
        plan,report,path=candidate('finish')
        ns.finish(cfg,plan,report,path)
    elif args.draft and args.revision and not args.finish:
        from backend.visual_panel import Panel
        if args.panel and cfg['edition'] not in (42,43,44,45,46,47):p.error('视觉复评只适用于 0.42 及以后')
        plan,report=ns.choose(cfg,candidate('draft'),candidate('revision'),panel=Panel(args.panel) if args.panel else None)
    else:p.error('同时提供 --draft 与 --revision，或单独指定 --finish')
    with args.out.open('x',encoding='utf8') as f:
        json.dump(dict(plan=plan,report=report),f,ensure_ascii=False,indent=2)
    return 2 if report.get('gate46',{}).get('blocked') else 0


if __name__=='__main__':raise SystemExit(main())
