"""Reproduce a reference-assisted edit on an isolated database and export the entire film.

Run from a checkout with the normal workbench dependencies. Input snapshots, the
original footage and prior full native render must still be available locally.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def load(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


class Job:
    id = 'reviewed-edit-replay'
    process = None

    def check(self):
        pass

    def update(self, progress, message):
        print(f'{progress:5.1f}% {message}',flush=True)


def transfer_evidence(candidate, donor, folder):
    from backend import core, narration, narration_evidence_transfer as transfer, production
    prepared = []
    for rid in sorted(set(transfer.references(candidate)) | set(transfer.references(donor))):
        report = load(folder / (rid+'.json'))
        audio = str((folder / (rid+'.wav')).resolve())
        package = {'project':{'id':candidate['id'],'voice_takes':[{'source_review_id':rid}]},
                   'source_reviews':[{'id':rid,'report':report,'report_digest':narration.digest(report),'audio_source':audio}],
                   'files':[{'source':audio,'fingerprint':core.fingerprint(audio),'sha256':production.sha(audio)}]}
        prepared.extend(transfer.prepare(package,candidate,{audio:audio}))
    transfer.materialize(candidate,prepared)


def attach_verified_bases(project, donor):
    from backend import core, production as pr, production_render as render
    from backend.render_engine import render_session
    source = next(e for e in reversed(donor['exports']) if e['revision']==donor['revision'] and e['kind']=='完整成片')
    receipt = Path(source['quality'])
    old = load(receipt.parent/'production.json')
    report = load(receipt)
    plan = project['production']['plan']
    if report['plan_digest']!=donor['production']['plan_digest'] or pr.digest(old)!=report['plan_digest']:
        raise ValueError('底片记录与历史完整导出不符')
    by_scene = {s['index']:s for s in old['scenes']}
    paths = {}
    for record in report['records']:
        scene = by_scene[record['scene']]
        group = scene.get('base_group',scene['index'])
        key = record['base_key']
        if key in paths:
            continue
        existing = old.get('reused_bases',{}).get(str(group))
        if existing and existing['key']==key:
            paths[key] = Path(existing['path']),existing['sha256']
        else:
            folder = receipt.parents[2]/'production_cache'/key
            if (folder/'verified.json').is_file():
                v = load(folder/'verified.json')
                if v['key']==key:
                    paths[key] = folder/'base.mp4',v['sha256']

    @render_session
    def attach():
        result = {}
        for i,s in render.sources(plan).items():
            key = render.base_key(plan,s)
            if key not in paths:
                continue
            path,sha = paths[key]
            if not path.is_file() or pr.sha(path)!=sha:
                continue
            render.verify_clip(path,s['end_frame']-s['start_frame'])
            result[str(i)] = dict(pr.stamp(path),sha256=sha,key=key)
        plan['reused_bases'] = result
        project['production']['plan_digest'] = pr.digest(plan)
        core.save_project(project)
        return len(result)
    return attach()


def run(args):
    folder = Path(tempfile.mkdtemp(prefix='reviewed-cut-',dir=args.output.resolve()))
    os.environ['AICUT_DATA_DIR'] = str(folder/'data')
    from backend import agent_api, core, narration, narration_verification, production_build, production_render
    from backend import reviewed_picture
    core.init()
    task = Job()
    p, donor = load(args.candidate),load(args.reference)
    if p['id']!=donor['id']:
        raise ValueError('两个快照必须来自同一工程')
    pid = p['id']
    reference_id = core.uid()
    core.write_json(core.project_dir(pid)/'versions'/(reference_id+'.json'),donor)
    p['versions'] = [{'revision':donor['revision'],'id':reference_id,'time':core.now(),'reason':'本次指定的完整导出参考版'}]
    p['revision'] = max(p['revision'],donor['revision'])+1
    p['exports'] = []
    transfer_evidence(p,donor,args.source_reviews.resolve())
    core.save_project(p)
    if args.asr:
        core.write_json(narration_verification.destination(p),load(args.asr))
    narration_verification.verify(pid,task)

    def call(name, **kw):
        return agent_api.execute(name,dict(project_id=pid,**kw),None)

    def revision():
        return core.get_project(pid)['revision']

    def save(name, **kw):
        kw.update(expected_revision=revision())
        call(name,dry_run=True,**kw)
        return call(name,dry_run=False,**kw)

    rows = []
    while True:
        page = call('editorial_screen',offset=len(rows),limit=30)
        rows.extend(page['items'])
        if page['next_offset'] is None:
            break
    core.write_json(folder/'screen.json',rows)
    fix = call('reviewed_repair_plan',source_revision=donor['revision'])
    core.write_json(folder/'speech-plan.json',fix)
    suspect = {f['take_id'] for f in rows if f['kind']=='possible_restart'}
    pending = list(fix['caption_take_ids'])
    independent = []
    for tid in list(pending):
        if tid in suspect:
            continue
        item = call('caption_segment_read',take_ids=[tid])['items'][0]
        prop = item.get('script_suggested',{})
        if prop.get('available'):
            save('caption_segment_apply',takes=[{'take_id':tid,'evidence_id':item['evidence_id'],
                 'cut_ids':prop['cut_ids'],'reason':'按原文分句与实际剪后字音双侧锚点重排字幕'}])
            pending.remove(tid)
            independent.append({'take_id':tid,'captions':prop['captions']})
    current = core.get_project(pid)
    if current.get('production'):
        call('production_release',expected_revision=revision())
    old_revision = revision()
    if fix['operations']:
        save('narration_patch',operations=fix['operations'],reset_timeline=True,finalize=True)
        narration.compile_voice(pid,task,revision())
        replacement_ids = [i for g in fix['groups'] for i in g['new_take_ids']]
        for start in range(0,len(replacement_ids),20):
            save('reviewed_layer_apply',source_revision=donor['revision'],caption_take_ids=replacement_ids[start:start+20])
        save('finishing_reconform',source_revision=old_revision,groups=fix['groups'])
    current = core.get_project(pid)
    # The operator explicitly opts into reference picture changes on this copy.
    matches = reviewed_picture.differences(current,donor)
    candidates = {x['scene_id'] for x in rows if x['kind'].startswith('eq_')}
    pictures = list(matches) if args.include_reference_pictures else [s for s in matches if s in candidates]
    for start in range(0,max(len(pictures),len(pending)),20):
        save('reviewed_layer_apply',source_revision=donor['revision'],caption_take_ids=pending[start:start+20],scene_ids=pictures[start:start+20])
    production_build.prepare(pid,task,revision())
    if args.reuse_bases:
        attach_verified_bases(core.get_project(pid),donor)
    export = production_render.render(pid,task)
    result = {'candidate_revision':load(args.candidate)['revision'],'reference_revision':donor['revision'],
              'independent_captions':independent,'reference_captions':pending,'speech_groups':fix['groups'],
              'eq_screened':sorted(candidates),'reference_picture_changes':pictures,'export':export}
    core.write_json(folder/'result.json',result)
    print('RESULT',folder/'result.json',flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('candidate','reference','source-reviews','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--asr',type=Path)
    parser.add_argument('--reuse-bases',action='store_true')
    parser.add_argument('--include-reference-pictures',action='store_true')
    options=parser.parse_args()
    options.output.mkdir(parents=True,exist_ok=True)
    run(options)
