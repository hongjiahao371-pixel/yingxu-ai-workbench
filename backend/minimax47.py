"""MiniMax automatic decisions and review. All inputs stay local in this module."""
import re, unicodedata
from copy import deepcopy

def norm(s):
    return re.sub(r'[\s，！。？,!?:·、/：\-]','',unicodedata.normalize('NFKC',s).casefold())

def sizes(s):
    return {v.lstrip('0') or '0' for v in re.findall(r'(?<![\d.])(\d{1,4})\s*g(?:b)?(?![a-z0-9])',unicodedata.normalize('NFKC',s).casefold())}

def overlap(a,b,x,y):
    return max(0,min(b,y)-max(a,x))

def notes(schema,plan):
    if len(schema['units'])!=len(plan['segments']):
        raise ValueError('段数不符')
    output=[]
    for i,(u,s) in enumerate(zip(schema['units'],plan['segments'],strict=True),1):
        if u['id']!=s['id'] or sum(x[2]for x in s['shots'])!=u['frames']:
            raise ValueError('段号或帧数不符')
        cues=u['cues']
        labels=s.get('labels',[])
        def add(f,kind,msg):
            output.append(dict(section=i,frame=f,kind=kind,reason=msg))
        seen={}
        for j,(a,b,where,typ,text) in enumerate(labels):
            w=norm(text)
            if not w:continue
            values=sizes(text)
            if values:
                for value in sorted(values):
                    windows=[(l,r)for l,r,phrase in cues if value in sizes(phrase)]
                    if windows and not any(overlap(a,b,l,r) for l,r in windows):
                        add(a,'参数时机',f'“{text}”未落在{value}G规格报读范围内，最早报读在第{min(x for x,y in windows)}帧。请核对当前实物，避免提前报参数。')
                if w in seen and 0<=a-seen[w]<=3:
                    add(a,'参数连闪',f'“{text}”连续重复，两次出现是否各有独立对象？已有字幕时可省略。')
            if not values and len(w)>=2:
                slots=[(l,r)for l,r,word in cues if w in norm(word)]
                if len(slots)==1 and not overlap(a,b,*slots[0]):
                    add(a,'词句时机',f'“{text}”与唯一对应口播第{slots[0][0]}帧错开，请核对是否多余或延迟。')
            concurrent=max([overlap(a,b,*old[:2]) for old in labels[:j]]or[0])
            if concurrent>=schema.get('fps',30)*.45:
                add(a,'并排阅读',f'“{text}”与另一角标重叠{concurrent}帧，请检查是否挤占实拍细节。')
            if typ=='note' and not protected(schema,u,s,labels[j],plan):
                add(a,'指向',f'“{text}”使用固定引线，没有可靠定位时宜用无指向的 tag，或不放。')
            seen[w]=b
        if len(labels)>3:
            add(0,'数量',f'共{len(labels)}个角标，超过每段3个的预算。')
        for w in u.get('response_windows',[]):
            l,r=w['range']
            face=motion=at=0
            for k,src,n,rate,*_ in s['shots']:
                asset=schema['assets'][k]
                dt=overlap(l,r,at,at+n)
                if dt and set(asset.get('roles',())) & set(w.get('subject_roles',())):
                    face+=dt
                    if not asset.get('still') and any(e.get('confidence',1)>=.65 and overlap(
                      src+(max(at,l)-at)*rate/schema['fps'],src+(min(at+n,r)-at)*rate/schema['fps'],e['start'],e['end'])>0
                      for e in asset.get('expressions',[]) if isinstance(e,dict)):
                        motion+=dt
                at+=n
            if not motion:
                add(l,'情绪回应',f'“{w["text"]}”共有{r-l}帧，主体可见约{face}帧，未检出已标注的动态回应。请结合口播判断静帧是否足够。')
    return output

def prompt(data):
    if not data:return ''
    rows=[]
    order=['参数时机','词句时机','情绪回应','并排阅读','参数连闪','数量','指向']
    for kind in order:
        items=[x for x in data if x['kind']==kind]
        for x in items[:1]:
            rows.append(f"段{x['section']} 第{x['frame']}帧，{x['reason']}")
    return '\n本轮本机复审提示（仅供检查，不强制换镜）\n'+'\n'.join(rows)+'\n保持原定输出预算，只交完整时间线 JSON。'


def enabled(cfg):
    model = str(cfg.get('editor_model', 'MiniMax')).strip().lower()
    return (cfg.get('edition') == 47 and cfg.get('minimax_review', True) is True
            and (model == 'minimax' or model.startswith(('minimax-', 'minimax/'))))


def protected(cfg, unit, seg, item, plan=None):
    """Check the intervals touched by a note, including the far side of a cut."""
    sources = [cfg, plan or {}, unit, seg]
    at = 0
    for key, _, n, *_ in seg['shots']:
        if at < item[1] and at + n > item[0]:
            sources.append(cfg['assets'].get(key, {}))
        at += n
    for src in sources:
        if any(src.get(k) for k in ('locked', 'preserve_labels', 'label_anchors',
                                    'pointers', 'manual_pointers', 'locked_labels')):
            return True
        confirmed = src.get('confirmed_labels')
        if confirmed and (not isinstance(confirmed, list) or item in confirmed or item[-1] in confirmed):
            return True
    return False


def neutralize(cfg, u, seg, *parents):
    if not enabled(cfg):
        return seg, []
    out, log = deepcopy(seg), []
    for item in out.get('labels', []):
        if item[3] != 'note':
            continue
        keep = any(protected(cfg, u, out, item, p) for p in (parents or ({},)))
        if keep:
            continue
        item[3] = 'tag'
        log.append(dict(frame=item[0], action='apply', kind='引线检查', label=list(item),
                        text=f'“{item[4]}”缺少独立定位，改为无引线角标，保留文字与起止帧'))
    return out, log


def pair(cfg, u, trials, *parents):
    """Offer one additional layout before rendering, within the three-slot cap."""
    from . import opening_story as story, authored_opening as ao, quality46, binding46
    from .supply45 import blocked
    from .auto_director import spans
    if not enabled(cfg) or not trials or len(u['cues']) < 2:
        return trials
    s = trials[0]['segment']
    flags = ('locked_audio', 'sync_sound', 'confirmed_shots', 'confirmed_actions',
             'preserve_labels', 'keep_original_audio', 'preserve_audio', 'label_anchors', 'pointers')
    if (len(s['shots']) < 2 or blocked(cfg, u, s, *parents) or
            any(x.get(k) for x in (cfg, u, s, *parents) for k in flags)):
        return trials
    left, right = s['shots'][:2]
    end = left[2] + right[2]
    def spoken(text):
        caption = iter(norm(u['cues'][1][2]))
        return all(c in caption for c in norm(text))
    if (list(u['cues'][0][:2]) != [0, left[2]] or list(u['cues'][1][:2]) != [left[2], end]
            or any(f < end for f, _ in s.get('fx', []))
            or any(x[0] < end and not (x[3] in ('number','tag') and x[0] >= left[2] and x[1] <= end
                                        and (norm(x[4]) in norm(u['cues'][1][2]) or
                                             (x[3]=='number' and re.findall(r'\d+',x[4]) and
                                              re.findall(r'\d+',x[4])==re.findall(r'\d+',u['cues'][1][2]) and
                                              spoken(x[4])))
                                        and not protected(cfg,u,s,x)) for x in s.get('labels', []))
            or left[5] != 'cut' or right[5] != 'cut' or cfg['assets'][left[0]].get('still')):
        return trials
    base = story.profile(cfg, u, s)
    if not any(c['cue'] == 1 and not c['ok'] for c in base['cues']):
        return trials
    rules = [g for g in u['opening'].get('evidence', []) if g['cue'] == 0]
    if not rules:
        return trials
    def support(seg):
        return {r['label'] for r in binding46.inspect(cfg, u, seg) if r['state'] == 'supported'}
    moved = [left[0], left[1], right[2], left[3], *right[4:]]
    candidates = []
    for first in story._offers(cfg, u, s, 0, left[2], list(spans(s['shots'])), rules):
        if (first[5] != 'cut' or first[0] not in u['opening'].get('pool', ())
                or any(ao._source(cfg, first[0]) == ao._source(cfg, z[0]) for z in s['shots'])
                or any(ao._later(cfg, u, x) for x in (first, moved))):
            continue
        assets = [cfg['assets'][x[0]] for x in (first, left, right)]
        if blocked(*assets) or any(a.get(k) for a in assets for k in (*flags, 'reading', 'excluded')):
            continue
        test = deepcopy(s)
        test['shots'][:2] = [deepcopy(first), moved]
        # Caption timing is fixed. Only a directly spoken, non-spatial marker
        # can migrate with the subject. Re-evaluate actual bindings below.
        def without_spoken(seg):
            return dict(seg, labels=[z for z in seg.get('labels',[]) if z[0] >= end])
        if not ao._safe(cfg, u, without_spoken(s), without_spoken(test)):
            continue
        new = story.profile(cfg, u, test)
        if (not story.improved(base, new)
                or not {0, 1}.issubset(c['cue'] for c in new['cues'] if c['ok'])
                or quality46.plan_loss(quality46.timing(cfg, u, s), quality46.timing(cfg, u, test))
                or support(s) - support(test)):
            continue
        candidates.append(((new['matched'], sum(c['frames'] for c in new['cues'])), test))
    if not candidates:
        return trials
    rank, test = max(candidates, key=lambda x: x[0])
    if any(t['segment']['shots'] == test['shots'] for t in trials):
        return trials
    entry = dict(name='首两句联剪', authored=False, segment=test,
                 reason='试用首句有直接实拍的候选，把原首镜移到第二句，剪点不变。')
    return [trials[0], entry, *trials[1:2]]


def choose_lead(cfg, rows, win, decision):
    """Allow a better local evidence match without inventing a human panel score."""
    from . import opening_story
    if not enabled(cfg) or rows[0].get('panel'):
        return win, decision
    best = rows[win]
    base = rows[0]
    for j, item in enumerate(rows):
        if (item['readability_drop'] or item['penalty'] > min(base['penalty'], best['penalty'])
                or not opening_story.improved(best['story'], item['story'])
                or not opening_story.preserves(base['story'], item['story'])):
            continue
        if (base['protected'] and item['score'] < base['score']
                or item['score'] < best['score'] - 1.5
                or (base['relevance'] is not None and (item['relevance'] or 0) < base['relevance'])):
            continue
        best, win = item, j
        decision = '本机试剪保留原有证据并补足口播对应的画面，未使用外部评分'
    return win, decision

def annotate(cfg, plan, report, sources=None):
    if not enabled(cfg):
        return
    findings = notes(cfg, plan)
    for i, (unit, seg, row) in enumerate(zip(cfg['units'], plan['segments'], report['sections'], strict=True)):
        items = []
        trace = row.get('trials41', {})
        if unit.get('opening'):
            from . import opening_story
            current = opening_story.profile(cfg, unit, seg)
            options = trace.get('candidates', [])
            different = bool(options and options[0]['shots'] != seg['shots'])
            changed = []
            if different:
                old = opening_story.profile(cfg, unit, dict(seg, shots=options[0]['shots']))
                seen = {r['cue'] for r in old['cues'] if r['ok']}
                changed = [f"第{r['cue']+1}句「{r['target']}」" for r in current['cues'] if r['ok'] and r['cue'] not in seen]
            msg = ('采用' + options[trace['selected']]['name'] if options else '没有试剪媒体，保留当前开场')
            if changed:
                msg += '，补足' + '、'.join(changed)
            items.append(dict(frame=0, kind='opening', action='apply' if different else 'keep',
                              text=msg + '。' + current['summary']))
            for miss in current['cues']:
                if not miss['ok']:
                    items.append(dict(kind='opening', action='review', frame=unit['cues'][miss['cue']][0],
                                      text=f"第{miss['cue']+1}句「{miss['target']}」缺少足够的连续画面，请核对"))
        for item in seg.get('labels', []):
            if item[3] == 'note':
                items.append(dict(kind='leader', frame=item[0], action='keep',
                                  text=f'“{item[4]}”保留原引线，请回看实际落点'))
        origin = [row] if sources is None else sources[i]
        seen = []
        for candidate in origin:
            for entry in candidate.get('linkage', []):
                if (entry.get('kind') == '引线检查' and entry.get('label') in seg.get('labels', [])
                        and entry['label'] not in seen):
                    items.append(dict(kind='leader', action='apply', frame=entry['frame'], text=entry['text']))
                    seen.append(entry['label'])
        for flag in findings:
            if flag['section'] == i + 1 and flag['kind'] != '指向':
                items.append(dict(kind='prompt', action='review', frame=flag['frame'], text=flag['reason']))
        row['minimax47'] = dict(items=items, summary='需回看' if any(z['action']=='review' for z in items)
                               else '本机复核完成')
    report['minimax47'] = dict(notes=findings, brief=prompt(findings))

def recover_clock(cfg, u, seg):
    """Recover a mistotalled group only if every shot has a unique event in order."""
    from . import auto_director as ad
    if not enabled(cfg):
        return None
    shots = seg['shots']
    marks = sorted(u.get('events', []), key=lambda x:x[2])
    n = u['frames']
    if (not 2 <= len(marks) == len(shots)
            or [z[0] for z in marks] != [x[0] for x in shots]
            or len({(z[0],z[1]) for z in marks}) != len(shots)
            or len({z[2] for z in marks}) != len(shots)
            or any(not 0 <= z[2] < n for z in marks)
            or abs(n-sum(x[2] for x in shots)) > n/4):
        return None
    protected_keys = ('locked','preserve_shots','confirmed_shots','confirmed_actions','locked_audio',
                      'keep_original_audio','source_audio','sync_sound','excluded','reading','still')
    if any(src.get(k) for src in [cfg,u,seg]+[cfg['assets'][x[0]] for x in shots] for k in protected_keys):
        return None
    valid=[]
    for sequence,_,_ in ad._action_variants(cfg,u,seg):
        if (sum(x[2] for x in sequence)!=n or [x[0] for x in sequence]!=[x[0] for x in shots]
                or any(x[2]<cfg.get('min_frames',1) for x in sequence)):
            continue
        test=dict(seg,shots=sequence)
        row=ad._row(cfg,u,test)
        if len(row['events'])!=len(marks) or any(e['actual']!=e['target'] for e in row['events']):
            continue
        valid.append((ad._rank(test,row,u,cfg),sequence))
    return min(valid,key=lambda pair:pair[0])[1] if valid else None
