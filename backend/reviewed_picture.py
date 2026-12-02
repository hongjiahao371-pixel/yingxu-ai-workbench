"""Restore a reviewed picture interval with a matching speech clock and shot identity."""
import copy
from . import core, generated_graphics, sound_design as sound


def ranges(p):
    cursor = 0
    for scene in p['scenes']:
        yield cursor, cursor + scene['frames'], scene
        cursor += scene['frames']


def clock(p):
    comp = p['voice_compilation']
    fields = ('take_id','source_start','source_end','start','end','speed','gap_after')
    return (p['fps'], comp['source_fingerprint'], comp['total_frames'],
            [[t.get(k) for k in fields] for t in comp['mapping']], p.get('listening', []))


def differences(p, reference):
    if clock(p) != clock(reference):
        raise ValueError('需先对齐真实口播、试听和帧时钟')
    target = list(ranges(reference))
    matches = {}
    for lo, hi, old in ranges(p):
        pieces = [(a,b,s) for a,b,s in target if lo < b and a < hi]
        if not pieces or pieces[0][0] != lo or pieces[-1][1] != hi:
            continue
        if any(s['id'] != old['id'] and not s['id'].startswith(old['id']+'_') for _,_,s in pieces):
            continue
        first = pieces[0][2]
        if len(pieces)>1 or first['asset_id'] != old['asset_id'] or abs(first['source_in']-old['source_in']) > .00001:
            matches[old['id']] = [s for _,_,s in pieces]
    return matches


def restore(p, reference, ids):
    matches = differences(p, reference)
    if set(ids) - matches.keys():
        raise ValueError('目标画面没有覆盖同一原镜头的帧区间')
    q = copy.deepcopy(p)
    assets = {a['id']:a for a in q['assets']}
    donor_assets = {a['id']:a for a in reference['assets']}
    keep = []
    fps = p['fps']
    if p.get('production'):
        raise ValueError('请先返回可编辑时间线')
    if p.get('sound_design') and not sound.current_design(p):
        raise ValueError('现有配乐或音效已过期')
    if not p.get('sound_design') and p.get('auto_sfx'):
        raise ValueError('需要先固定音效时间')
    for lo, hi, original in ranges(q):
        sid = original['id']
        if sid not in ids:
            keep.append(original)
            continue
        donors = matches[sid]
        if any(s.get('locked') or s.get('mosaic') or s.get('redactions') for s in [original,*donors]) or sid in p.get('visual_protection',{}):
            raise ValueError('镜头已锁定或带有隐私遮挡')
        donor_ids = {s['id'] for s in donors}
        plan = (reference.get('production') or {}).get('plan',{})
        if any(s.get('redactions') for s in plan.get('scenes',[]) if s.get('scene_id') in donor_ids):
            raise ValueError('历史成片此处带有隐私遮挡')
        if any(lo/fps < t['end'] and hi/fps > t['start'] for t in p.get('listening',[])):
            raise ValueError('试听实录受保护')
        if len(donors)>1 and (original.get('labels') or original.get('title')):
            raise ValueError('带标识镜头拆分需单独核对')
        offset = 0
        for donor in donors:
            asset = donor_assets[donor['asset_id']]
            existing = assets.get(asset['id'])
            if existing and any(existing.get(k)!=asset.get(k) for k in ('path','kind','fingerprint','lut','graphic_spec')):
                raise ValueError('同一编号的素材来源有变化')
            if asset.get('excluded') or (existing and existing.get('excluded')) or core.fingerprint(asset['path']) != asset.get('fingerprint'):
                raise ValueError('素材被排除或已变更')
            if not existing:
                if asset['kind'] != 'graphic' or asset.get('generated_by')!='workbench' or generated_graphics.load(asset['path']) != asset['graphic_spec']:
                    raise ValueError('新增来源必须是工作台已保存的示意组件')
                assets[asset['id']] = copy.deepcopy(asset)
                q['assets'].append(assets[asset['id']])
            new = copy.deepcopy(original)
            for k in ('id','frames','asset_id','source_in','note','finishing_grade','exposure','saturation','denoise','stabilize'):
                if k in donor:
                    new[k] = copy.deepcopy(donor[k])
                else:
                    new.pop(k,None)
            if not original.get('labels') and donor.get('labels'):
                new['labels'] = copy.deepcopy(donor['labels'])
            new.pop('storyboard_unit',None)
            keep.append(new)
            for cue, before in zip((q.get('sound_design') or {}).get('cues',[]),(p.get('sound_design') or {}).get('cues',[])):
                if before['scene_id']==sid and offset/fps <= before['offset'] < (offset+new['frames'])/fps:
                    cue.update(scene_id=new['id'],offset=before['offset']-offset/fps)
            offset += new['frames']
    q['scenes'] = keep
    q.pop('audio_scene_basis',None)
    q.pop('storyboard',None)
    if q.get('sound_design'):
        q['sound_design']['timeline_signature'] = sound.timeline_signature(q)
        sound.validate_cues(q['sound_design']['cues'],q)
        if not sound.current_design(q):
            raise ValueError('配乐与音效未能重新绑定')
    return q
