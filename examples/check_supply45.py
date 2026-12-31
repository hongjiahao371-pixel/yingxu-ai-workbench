"""Read-only material budget for each continuous action in a submitted edit."""
import argparse
import json
from math import isfinite
from pathlib import Path


def subtract(openings, left, right):
    free = []
    for a, b in openings:
        if b <= left or a >= right:
            free.append((a, b))
        else:
            if a < left:
                free.append((a, left))
            if right < b:
                free.append((right, b))
    return free


def inspect(cfg, plan):
    fps = cfg['fps']
    if not isfinite(fps) or fps <= 0:
        raise ValueError('帧率须为正数')
    assets = cfg['assets']
    spans = []
    for i, (u, s) in enumerate(zip(cfg['units'], plan['segments'], strict=True)):
        if s['id'] != u['id'] or sum(x[2] for x in s['shots']) != u['frames']:
            raise ValueError('时间线与配置不符')
        pos = 0
        for j, (key, t, n, rate, *_other) in enumerate(s['shots']):
            a = assets[key]
            if not all(map(isfinite,(t, n, rate))) or rate <= 0 or n <= 0:
                raise ValueError('时长或速度无效')
            start = t + a.get('source_offset', 0)
            spans.append((i,j,key,a.get('source_id',key),start,start+n*rate/fps,pos,pos+n,rate))
            pos += n
    for i, j, key, source, start, end, left, right, rate in spans:
        u = cfg['units'][i]
        src = assets[key]
        if src.get('still') or src.get('repeatable') or key in u.get('reuse_ok', []):
            continue
        unseen = [(start,end)]
        for h,k,_,parent,x,y,*_ in spans:
            if (h,k)<(i,j) and parent == source:
                unseen = subtract(unseen,x,y)
        repeated = round((end-start-sum(b-a for a,b in unseen))*fps/rate)
        if repeated <= 0:
            continue
        wanted = set()
        for item in u.get('sight', []):
            x,y = item['range']
            if item.get('sequence') and max(x,left)<min(y,right):
                wanted.update(set(src.get('roles', ())).intersection(item['roles']))
        if not wanted:
            continue
        slots = []
        for ref in dict.fromkeys([key]+list(u.get('alternates',()))):
            a = assets[ref]
            if any(a.get(x) for x in ('still','excluded','reading')) or not a.get('preview_ok', True):
                continue
            if not wanted.issubset(a.get('roles',())) or 'end' not in a:
                continue
            lo,hi = a.get('start',0),a['end']
            if not isfinite(hi):
                continue
            bounds = a.get('role_bounds',{})
            for x,y in [a.get('safe_range',(lo,hi)),a.get('subject_range',(lo,hi)),*[bounds[r] for r in wanted if r in bounds]]:
                lo,hi = max(lo,x),min(hi,y)
            if lo>=hi:
                continue
            free = [(lo,hi)]
            for tag in ('dark','unsafe','clipped','overexposed','underexposed','soft'):
                for x,y in a.get('visual',{}).get(tag,()):
                    free = subtract(free,x,y)
            offset = a.get('source_offset',0)
            for h,k,_,parent,x,y,*_ in spans:
                if (h,k)!=(i,j) and parent==a.get('source_id',ref):
                    free = subtract(free,x-offset,y-offset)
            longest = max((y-x for x,y in free),default=0)
            slots.append(dict(asset=ref, seconds=round(longest,4), fits=longest+1e-7>=end-start,
                              free=[[round(x,4),round(y,4)] for x,y in free if y-x>1e-6],
                              bounded=all(r in bounds for r in wanted)))
        yield dict(unit=u['id'], shot=j+1, asset=key, roles=sorted(wanted), frame=left,
                   repeated_frames=repeated, requested_seconds=round(end-start,4), candidates=slots)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='只读检查动作镜头重复和剩余可用时长。')
    for key in ('schema','plan'):
        ap.add_argument('--'+key,type=Path,required=True)
    args = ap.parse_args()
    data = [json.loads(f.read_text('utf-8-sig')) for f in (args.schema,args.plan)]
    print(json.dumps(list(inspect(*data)),ensure_ascii=False,indent=2))
