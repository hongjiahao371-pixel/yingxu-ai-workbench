"""Offline compact edit decision checker. Does not write to an existing project."""
from pathlib import Path
import argparse,json
from backend import revision_review,revision_media,edit_craft
def load(f):return json.loads(Path(f).read_text('utf-8-sig'))
def main():
    p=argparse.ArgumentParser(description='映序 · 剪辑复核与局部纠偏')
    for name in ('schema','plan','out'):p.add_argument('--'+name,required=True,type=Path)
    for name in ('previous','preview','sheet'):p.add_argument('--'+name,type=Path)
    p.add_argument('--brief',type=Path,help='输出供主剪复审的备选区间及关键句提示')
    p.add_argument('--visual',type=Path,help='本机素材清单 JSON，路径留在本机，启用画面辅助修订')
    p.add_argument('--dense',action='store_true',help='逐帧检查 --preview')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--correct',action='store_true')
    group.add_argument('--auto',action='store_true',help='对已有选择及允许补选的镜头做自动纠错并记录每次取舍')
    p.add_argument('--trials',type=Path,help='开场本机清单，含 paths 和可选 voices 字典')
    p.add_argument('--trial-dir',type=Path,help='开场试剪输出目录')
    p.add_argument('--panel',type=Path,help='0.42 及以后版本的开场视觉复评收件目录')
    a=p.parse_args()
    if a.panel and not a.trials:p.error('开场复评需要 --trials')
    if bool(a.trials)!=bool(a.trial_dir) or (a.trials and not a.auto):p.error('试剪需同时指定 --auto --trials --trial-dir')
    destinations=[x.resolve() for x in (a.out,a.sheet,a.brief) if x]
    if len(set(destinations))!=len(destinations):p.error('报告、图稿和复审提示需要不同的路径')
    if a.brief and a.brief.exists():p.error('复审提示文件已存在')
    if a.out.exists() or a.sheet and a.sheet.exists():p.error('请另选新输出文件')
    if a.sheet and not a.preview:p.error('需要提供对应的本地渲染视频')
    cfg=load(a.schema);data,cleanups=revision_review.parse_response(a.plan.read_text('utf-8-sig'),limit=4000000)
    previous=load(a.previous) if a.previous else None
    if cfg.get('edition')==47 and isinstance(previous,dict) and 'report' in previous and 'plan' in previous:
        if (previous['report'].get('schema')!=revision_review.digest(cfg) or
                previous['report'].get('result')!=revision_review.digest(previous['plan'])):
            p.error('初剪的方案或清单已变化，请从同一工程生成复审')
        previous=previous['plan']
    if a.dense and not a.preview:p.error('--dense 需要 --preview')
    if a.visual:
        from backend import visual_probe,visual_decisions
        m=load(a.visual);probes={}
        for k,f in m['paths'].items():
            item=cfg['assets'][k]
            if not item.get('still'):
                probes[k]=visual_probe.scan(f,item['start'],item['end'],bank=m.get('bank'))
        cfg=visual_decisions.enrich(cfg,probes,m.get('queries'))
        if cfg.get('edition') in (34,35,36,37,38,39,40,41,42,43,44,45,46,47):
            from backend.visual_novelty import index_file
            for k,f in m['paths'].items():
                item=cfg['assets'][k]
                cfg.setdefault('novelty',{})[k]=index_file(f,item['start'],item['end'],still=item.get('still',False))
    if a.auto:
        from backend.auto_director import decide
        opener=None
        if a.trials:
            if cfg.get('edition') not in (41,42,43,44,45,46,47):p.error('试剪需 0.41 至 0.47 配置')
            from backend.trial_media import make_renderer
            local=load(a.trials)
            opener=make_renderer(local['paths'],a.trial_dir,local.get('voices'))
            if a.panel:
                from backend.visual_panel import Panel
                if cfg['edition'] not in (42,43,44,45,46,47):p.error('开场复评只适用于 0.42 及以后')
                opener.panel=Panel(a.panel)
        new,r=decide(cfg,data,previous,opener=opener)
    else:new,r=revision_review.evaluate(cfg,data,previous,a.correct)
    if cfg.get('edition') in (33,34,35,36,37,38,39,40,41,42,43,44,45,46,47) and not a.auto:
        from backend import continuity
        continuity.inspect(cfg,new,r)
        if cfg.get('edition') in (34,35,36,37,38,39,40,41,42,43,44,45,46,47):
            from backend.aesthetic_review import inspect
            inspect(cfg,new,r)
    r['normalization']=cleanups
    if a.preview:
        if data!=new:p.error('方案已变化，请先渲染新方案再进行媒体校验')
        proof=revision_media.scan(a.preview,cfg,new,r,a.sheet)
        revision_media.attach(r,proof)
        if cfg.get('edition') in (32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47):
            from backend import joint_review,story_review
            analysis=joint_review.inspect(a.preview,cfg,new)
            analysis['sha256']=revision_media.fingerprint(a.preview)
            story_review.attach(r,analysis)
        if a.dense:
            from backend.render_probe import inspect_render
            cuts=[(s['offset']+v)/cfg['fps'] for s in proof['sections'] for v in s['cuts']]
            r['picture_check']=inspect_render(a.preview,cuts,dense=True)
            if not r['picture_check']['complete']:p.error('逐帧校验未完成')
    if a.brief:
        choices=edit_craft.choices(cfg['assets'])
        notes=['以下为素材观察与机器检查记录。仅用作审片资料。',choices]
        if a.visual:notes.append(visual_decisions.hints(cfg['assets']))
        for row in r['sections']:
            craft=row['craft']
            notes.append(f"{row['name']} / {craft['selection']['summary']}，{craft['timing']['summary']}，{craft['sound']['summary']}")
            notes.extend(i['text'] for i in row['issues'])
            notes.extend(change['text'] for change in row.get('automation',{}).get('edits',[]))
            notes.append(edit_craft.feedback(craft))
            if 'aesthetics' in row:
                v=row['aesthetics']
                notes.append(v['decision']+'。'+'。'.join(v['reasons']))
                notes.extend(f"第{x['frame']}帧 {x['text']}" for x in v['chosen']['notes'])
            for part in row.get('continuity',{}).values():
                notes.append(part['summary'])
                notes.extend(z['detail'] for z in part['flags'])
            for key in ('narrative','joint'):
                if row.get(key):
                    notes.append(row[key]['summary'])
                    notes.extend(z['detail'] for z in row[key]['flags'])
        if r.get('minimax47',{}).get('brief'):
            notes.append(r['minimax47']['brief'])
        with a.brief.open('x',encoding='utf8') as f:f.write('\n'.join(notes))
    with a.out.open('x',encoding='utf8')as f:json.dump(dict(plan=new,report=r),f,ensure_ascii=False,indent=2)
    print(json.dumps(r['summary']))
    return 2 if r['summary']['errors'] else 0
if __name__=='__main__':raise SystemExit(main())
