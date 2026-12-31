"""复核 0.43 至 0.47 已验收方案。逐段比较已渲染的教程备选，仅输出人工复看报告。"""
import argparse
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import (action_comparison, cut_guard, narrative_selection as selection,
                     revision_review as rr, source_reuse, story_arc, story_safety)

NAMES = ('初剪', '复审')


def verify(cfg, draft, revision, plan, report):
    units = cfg['units']
    rr.need(cfg['edition'] in (43,44,45,46,47) and report['engine'] == '0.'+str(cfg['edition']) and units, '需要同一版 0.43 至 0.47 配置与报告')
    rr.need(report.get('verified') is True, '需要最终已复核的 audit.json，不能使用预审报告')
    rr.need(report['schema'] == rr.digest(cfg) and report['result'] == rr.digest(plan)
            and report['previous'] == rr.digest(draft), '配置、初剪或最终计划摘要与报告不符')
    frames = sum(u['frames'] for u in units)
    rr.need(re.fullmatch('[a-f0-9]{64}', report['video']) and report['joint']['sha256'] == report['video']
            and report['picture_check']['ok'] is True and report['picture_check']['decoded_frames'] == frames,
            '成片声画验收凭据不完整')
    hashes = {}
    for u, a, b, s, row in zip(units, draft['segments'], revision['segments'], plan['segments'],
                                report['sections'], strict=True):
        sc = row['screening']
        error = f"第 {u['id']} 段的成片或候选凭据不符"
        rr.need(sc['stage'] == '已复核' and sc['final']['hash'] == report['video']
                and sc['final']['blocked'] is False and sc['winner'] in NAMES, error)
        for name, seg, c in zip(NAMES, (a, b), sc['candidates'], strict=True):
            rr.need(c['name'] == name and c['plan'] == rr.digest(seg) and seg['id'] == u['id']
                    and sum(x[2] for x in seg['shots']) == u['frames']
                    and re.fullmatch('[a-f0-9]{64}', c['hash']) and hashes.setdefault(name, c['hash']) == c['hash']
                    and type(c['blocked']) is bool and rr.finite(c['score']), error)
        picked = (a, b)[NAMES.index(sc['winner'])]
        rec = sc['local43']
        rr.need(rec['picture'] == sc['winner'] and rec['before'] == rr.digest(picked)
                and rec['after'] == rr.digest(s) and rec['changed'] is (s != picked)
                and picked['shots'] == s['shots'] and s['id'] == u['id'], error)
    return hashes


def measure(cfg, segments):
    rows = source_reuse.measure(cfg, segments)
    # Remove any overlap that would exist even if a section played by itself.
    within = [source_reuse.measure(dict(cfg, units=[u]), [s])[0]['overlap_frames']
              for u, s in zip(cfg['units'], segments, strict=True)]
    cross = [r['overlap_frames'] - n for r, n in zip(rows, within, strict=True)]
    return dict(overlap_frames=sum(r['overlap_frames'] for r in rows),
                cross_frames=sum(cross), cross_by_section=cross,
                allowed_frames=sum(r['allowed_frames'] for r in rows))


def exclusions(cfg, u, pair, sc, q):
    a, b = pair
    old, new = sc['candidates']
    winner, alt = (old, new)[q], (old, new)[1-q]
    if a['shots'] == b['shots']:
        return ['两稿镜头相同']
    locks = ('locked', 'preserve_shots', 'preserve_labels', 'preserve_audio', 'confirmed_labels', 'confirmed_fx')
    if (u.get('events') or any(x.get(k) for x in (u, a, b) for k in locks)
            or any(cfg['assets'][x[0]].get(k) for x in a['shots'] + b['shots']
                   for k in ('locked', 'screen', 'reading'))):
        return ['存在锁定、已确认内容、动作或阅读保护']
    if any(c['blocked'] or c['content']['blocked'] for c in (old, new, sc['final'])):
        return ['成片检查有阻断项']
    facts = alt['content']
    if facts['conflicts'] or facts['missed'] or facts['label_hits'] != facts['label_tests']:
        return ['备选存在内容冲突、证据缺失或图注未通过']
    # Replay the original draft -> revision gates, preserving their direction.
    guards = (sc['guard'] + story_safety.guards(cfg, u, a, b, old, new)
              + cut_guard.guard(old, new) + story_arc.protect(old, new))
    if guards:
        return list(dict.fromkeys(guards))
    if not all(selection.acceptable(cfg, u, x, y) for x, y in ((a, b), (b, a))):
        return ['关键证据、锁定、动作或阅读保护未通过']
    allowed, _ = action_comparison.compare(u, [old, new], [0, 1])
    if sc['action_review']['applied'] or 1-q not in allowed:
        return ['动作择优保护']
    for c in (old, new):
        vote = c.get('panel42', {})
        if not (len(vote.get('grades', [])) == 3 and vote.get('total') == sum(vote['grades'])):
            return ['缺少有效的视觉复评']
    if alt['panel42']['total'] < winner['panel42']['total']:
        return ['备选视觉总分较低']
    if alt['score'] >= winner['score'] - (1.5 if q else .2):
        return ['备选未被单段技术分差排除']
    return []


def inspect(cfg, draft, revision, plan, report):
    hashes = verify(cfg, draft, revision, plan, report)
    baseline = measure(cfg, plan['segments'])
    minimum = math.ceil(cfg['fps'])
    rows = []
    for i, u in enumerate(cfg['units']):
        if not u.get('tutorial_hints'):
            continue
        sc = report['sections'][i]['screening']
        pair = (draft['segments'][i], revision['segments'][i])
        q = NAMES.index(sc['winner'])
        winner, alt = sc['candidates'][q], sc['candidates'][1-q]
        trial = plan['segments'].copy()
        trial[i] = pair[1-q]
        after = measure(cfg, trial)
        saved = baseline['cross_frames'] - after['cross_frames']
        net = baseline['overlap_frames'] - after['overlap_frames']
        reasons = exclusions(cfg, u, pair, sc, q)
        if min(saved, net) < minimum:
            reasons.append('跨段或全片净节省不足一秒')
        warnings = []
        if q:
            warnings.extend(story_safety.guards(cfg, u, pair[q], pair[1-q], winner, alt))
            warnings.extend(cut_guard.guard(winner, alt) + story_arc.protect(winner, alt))
        if sc['local43']['changed']:
            warnings.append('整段替换会撤销局部组合，请复核图注与声轨')
        if alt['flags']:
            warnings.append('备选存在成片检查提示，请查看 candidate_flags')
        changed = [dict(id=unit['id'], before=x, after=y) for unit, x, y in
                   zip(cfg['units'], baseline['cross_by_section'], after['cross_by_section'], strict=True) if x != y]
        delta = round(alt['score'] - winner['score'], 3)
        threshold = 1.5 if q else .2
        note = (f"备选技术分低 {abs(delta):g} 分，超过该方向的 {threshold:g} 分差限制。"
                f"单独替换后，跨段少重复 {saved} 帧。请复看语句对应和相邻段衔接。") if not reasons else ''
        rows.append(dict(id=u['id'], name=u.get('name'), current=winner['name'], alternative=alt['name'],
                         manual_review=not reasons, exclusions=reasons, warnings=warnings,
                         candidate_flags=alt['flags'], technical_delta=delta, note=note,
                         current_assets=[x[0] for x in pair[q]['shots']],
                         alternative_assets=[x[0] for x in pair[1-q]['shots']],
                         scores=[dict(name=c['name'], technical=c['score'], relevance=c['relevance'],
                                      visual=c.get('panel42', {}).get('total')) for c in (winner, alt)],
                         original_reasons=sc['reasons'], changed_sections=changed, after=after,
                         saved_frames=net, saved_cross_frames=saved, saved_seconds=round(net/cfg['fps'], 3)))
    return dict(scope='只供人工复看。每次仅替换一段，其余段固定。未重渲染，不能累加各方案的节省量。',
                method='按原选稿方向复查保护。反向换稿的风险列入 warnings。排除指定回看，跨段重复扣除段内重复。',
                video=report['video'], candidate_videos=hashes, plan=report['result'], fps=cfg['fps'],
                minimum_saved_frames=minimum, baseline=baseline, sections=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    names = ('schema', 'draft', 'revision', 'plan', 'report')
    for key in (*names, 'out'):
        parser.add_argument('--' + key, required=True, type=Path)
    args = parser.parse_args()
    try:
        paths = [getattr(args, k) for k in names]
        rr.need(args.out.suffix.lower() == '.json', '输出须为 JSON 文件')
        rr.need(not args.out.exists() or not any(args.out.samefile(p) for p in paths), '输出不能覆盖输入文件')
        result = inspect(*(json.loads(p.read_text('utf-8-sig')) for p in paths))
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        print(f"共检查 {len(result['sections'])} 段教程，建议人工复看 {sum(s['manual_review'] for s in result['sections'])} 段")
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as error:
        parser.error(f'无法完成检查，请核对输入文件、报告字段及输出路径。{error}')


if __name__ == '__main__':
    main()
