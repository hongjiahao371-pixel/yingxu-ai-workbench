"""Offline quality reference, single-timeline repair and export review."""
import argparse
import json
from pathlib import Path
from backend import quality46 as quality


def load(p):
    return json.loads(p.read_text('utf-8-sig'))


def main():
    ap=argparse.ArgumentParser(description='映序 · 已核验成片基准与单稿修订')
    subs=ap.add_subparsers(dest='op',required=True)
    for cmd,keys in [('reference',('schema','plan','report','video')),
                     ('repair',('schema','plan')),('verify',('record','video'))]:
        sub=subs.add_parser(cmd)
        for key in (*keys,'out'):
            sub.add_argument('--'+key,type=Path,required=True)
        if cmd=='verify':
            sub.add_argument('--tracks',type=Path,help='按段提供 voice_paths、bed_paths、fx_paths 的 JSON')
            sub.add_argument('--templates',type=Path,help='与实际渲染一致的图注模板 JSON')
        if cmd=='repair':
            sub.add_argument('--reference',type=Path)
    a=ap.parse_args()
    if a.out.exists():
        ap.error('请另选新文件，不能覆盖旧稿')
    if a.op=='reference':
        result=quality.reference(load(a.schema),load(a.plan),load(a.report),a.video)
    elif a.op=='repair':
        cfg=load(a.schema)
        if cfg.get('edition')!=47:cfg=dict(cfg,edition=46)
        if a.reference:
            cfg['quality_reference']=load(a.reference)
        plan,report=quality.repair(cfg,load(a.plan))
        result=dict(schema=cfg,plan=plan,report=report)
    else:
        from yingxu_screen import inspect
        result=load(a.record)
        cfg,plan,report=(result[k] for k in ('schema','plan','report'))
        if report.get('verified'):
            ap.error('请用渲染前的单稿记录，避免读取旧片证据')
        if a.templates:
            report['label_templates']=load(a.templates)
        tracks=load(a.tracks) if a.tracks else {}
        if not isinstance(tracks,dict) or set(tracks)-{'voice_paths','bed_paths','fx_paths'}:
            ap.error('请提供有效的分轨清单')
        inspect(cfg,result,a.video,tracks)
        quality.finish_single(cfg,plan,report,a.video)
    with a.out.open('x',encoding='utf-8') as fp:
        json.dump(result,fp,ensure_ascii=False,indent=2,allow_nan=False)
    if a.op=='verify':
        print(json.dumps(report['gate46'],ensure_ascii=False))
        return 2 if report['gate46']['blocked'] else 0
    return 0


if __name__=='__main__':
    raise SystemExit(main())
