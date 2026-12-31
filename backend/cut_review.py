"""Offline, non-mutating timeline review. Textual evidence is never a cut decision.

A subtitle need not correspond to a take or a whole script line. Locate each
script passage on a punctuation-free character tape, then report the actual
overlapping cue times rather than inferring new timings from string lengths.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import math
import re

from .content_audit import script_lines
from .narration_checks import normalize


SCOPE = ('只对照文稿、字幕、可见标注和已保存的素材描述。时间指向复核范围，不能作为逐字剪点。'
         '请回听口播、查看画面后判断。未发现候选也不代表原音、画面已通过检查。')
# Ignore non-spoken material, keeping the same original segment numbers as content_audit.
_META = re.compile(r'^(?:标题|副标题|镜头|画面|备注|转场|字幕|音效|配乐|机位|分镜|时长|BGM|B-roll)\s*[:：]'
                   r'|^[【（\[<].*[】）\]>]$|^<PARSED TEXT|^\d+$|-->', re.I)
_HEADING = {'脚本', '口播', '口播稿', '正文', '文案', '旁白'}
_REPEAT = re.compile(r'(.{5,40}?)(?:呃|嗯|啊|那个)?\1')
_LATIN = re.compile(r'(?<![a-zA-Z0-9])[a-zA-Z][a-zA-Z0-9]{2,}(?:[.-][a-zA-Z0-9]+)*')
_HAN = re.compile(r'[\u3400-\u9fff]+')
_NEGATION = frozenset(('不', '没', '没有', '无', '未', '非', '别', '并不'))
_TERM = re.compile(r'[a-z0-9]+')


def _number(v, default=0.):
    return float(v) if type(v) in (int, float) and math.isfinite(v) else default


def _passages(script):
    lines = script_lines(script)
    body = next((n for n, row in enumerate(lines[:5])
                 if row['text'].rstrip('：:') in _HEADING), -1)
    for i, row in enumerate(lines):
        text = row['text'].strip()
        if i <= body or text.rstrip('：:') in _HEADING or _META.search(text):
            continue
        # Bound fuzzy search costs in punctuation-free automated transcripts.
        parts = re.split(r'[，,]+', text) if len(text) > 90 else [text]
        for piece in parts:
            for j in range(0, len(piece), 120):
                part = piece[j:j + 120].strip()
                if normalize(part):
                    yield {'line_number': row['line_number'], 'text': part, 'normalized': normalize(part)}


def _cues(project):
    rows = []
    for i, cap in enumerate(project.get('captions') or []):
        text = cap.get('text')
        a, b = _number(cap.get('start'), -1), _number(cap.get('end'), -1)
        if a >= 0 and b > a and isinstance(text, str) and normalize(text):
            rows.append(dict(index=i, start=a, end=b, text=text, normalized=normalize(text),
                             intentional=bool(cap.get('intentional_repeat'))))
    rows.sort(key=lambda r: (r['start'], r['index']))
    mapping = (project.get('voice_compilation') or {}).get('mapping') or []
    intentional = sorted((t['start'], t['end']) for t in mapping if t.get('intentional_repeat')
                         and t.get('reason') and 'start' in t and 'end' in t)
    k = 0
    for row in rows:
        while k < len(intentional) and intentional[k][1] <= row['start']:
            k += 1
        if k < len(intentional) and intentional[k][0] < row['end']:
            row['intentional'] = True
    return rows


def _grams(text):
    # Bound postings even if the script or the transcript repeats a slogan thousands of times.
    index = defaultdict(list)
    for i in range(len(text) - 3):
        hits = index[text[i:i+4]]
        if len(hits) <= 32:
            hits.append(i)
    return index


def _match(needle, tape, index):
    """Return a unique range, or decline to guess when two passages compete."""
    size = len(needle)
    if size < 4:
        return
    votes = Counter()
    for i in range(size - 3):
        positions = index.get(needle[i:i+4], ())
        if len(positions) <= 32:
            votes.update(pos - i for pos in positions)
    if not votes:
        return
    offsets = votes.most_common(6)
    exact = [a for a, _ in offsets if a >= 0 and tape.startswith(needle, a)]
    if exact:
        return (exact[0], exact[0] + size, 1.) if len(exact) == 1 else None
    if size < 8:
        return
    candidates = {}
    for pos, n in offsets:
        if n < max(1, (size - 3) // 6):
            continue
        # Extend only to matching text, never consume the adjacent subtitle.
        margin = min(12, max(3, size // 5))
        a = max(0, pos - margin)
        block = tape[a:pos + size + margin]
        matches = SequenceMatcher(None, needle, block, autojunk=False).get_matching_blocks()[:-1]
        if not matches:
            continue
        lo, hi = a + matches[0].b, a + matches[-1].b + matches[-1].size
        ratio = 2 * sum(m.size for m in matches) / (size + hi - lo)
        if ratio >= .70:
            candidates[lo, hi] = ratio
    if candidates:
        (a, b), score = max(candidates.items(), key=lambda pair: pair[1])
        rival = max((s for (x, y), s in candidates.items() if y <= a or x >= b), default=0)
        # One three-character device name can account for a quarter of a
        # short cue. Accept that case only with independently matching ends.
        bracketed = (score >= .72 and tape[a:a+2] == needle[:2]
                     and tape[b-2:b] == needle[-2:] and abs(b-a-size) <= 1)
        if (score >= .80 or bracketed) and score - rival >= .08:
            return a, b, score


def _ordered(matches):
    """Longest increasing set of unambiguous anchors, in O(n log n)."""
    tails, positions, previous = [], [], {}
    for i, hit in enumerate(matches):
        if hit is None:
            continue
        j = bisect_left(tails, hit[0])
        previous[i] = positions[j-1] if j else None
        if j == len(tails):
            tails.append(hit[0])
            positions.append(i)
        else:
            tails[j], positions[j] = hit[0], i
    kept = set()
    i = positions[-1] if positions else None
    while i is not None:
        kept.add(i)
        i = previous[i]
    return kept


def _issue(kind, cues, note, lines=(), **extra):
    return dict(kind=kind, start=cues[0]['start'], end=cues[-1]['end'],
                text=''.join(c['text'] for c in cues)[:360], note=note,
                caption_indices=[c['index'] for c in cues],
                script_text='。'.join(line['text'] for line in lines)[:360],
                script_start=lines[0]['line_number'] if lines else None,
                script_end=lines[-1]['line_number'] if lines else None, **extra)


def _wording(original, actual):
    # A changed model number (e.g. 16 -> 60) can be a deletion plus an
    # insertion in a character diff. Compare whole tokens before substitutions.
    expected, shown = _TERM.findall(original), _TERM.findall(actual)
    if len(expected) == len(shown):
        for old, new in zip(expected, shown):
            if old != new and (old.isdigit() or min(len(old), len(new)) >= 3):
                if old.rstrip('s') != new.rstrip('s'):
                    return f'稿中「{old}」与字幕「{new}」不同。请试听核对数字或术语。'
    ops = SequenceMatcher(None, original, actual, autojunk=False).get_opcodes()
    for i, (kind, a, b, x, y) in enumerate(ops):
        src, now = original[a:b], actual[x:y]
        if kind != 'equal' and (src in _NEGATION or now in _NEGATION):
            return '否定词可能不同，请试听原声并确认句意。'
        # Leave ordinary particles, pronouns, omitted fillers and paraphrases
        # to content_audit. Surface only well-anchored multi-character changes.
        if kind != 'replace' or min(b-a, y-x) < 2 or max(b-a, y-x) > 6:
            continue
        if not i or i == len(ops) - 1 or min(a, len(original)-b) < 2:
            continue
        if any(tag != 'equal' or hi-lo < 2 for tag, lo, hi, _, _ in (ops[i-1], ops[i+1])):
            continue
        if not _HAN.fullmatch(src + now):
            continue
        return f'稿中「{src}」与字幕「{now}」不同。请试听原声，区分口误、转写差异和口语改写。'


def _cue_order(rows, lines):
    """A single script paragraph can have two or more swapped subtitle cues.

    Locate cues in the opposite direction too so a split/reordered line does
    not become a false omission on the script-to-subtitles pass.
    """
    starts, pos = [], 0
    for line in lines:
        starts.append(pos)
        pos += len(line['normalized'])
    script = ''.join(line['normalized'] for line in lines)
    index = _grams(script)
    hits = []
    for row in rows:
        hit = _match(row['normalized'], script, index)
        hits.append(hit if hit and hit[2] >= .87 and not row['intentional'] else None)
    anchors = sorted(_ordered(hits))
    issues, located = [], set()
    for i, hit in enumerate(hits):
        if not hit:
            continue
        first = bisect_right(starts, hit[0])-1
        stop = bisect_left(starts, hit[1])
        located.update(range(first, stop))
        j = bisect_left(anchors, i)
        if j < len(anchors) and i == anchors[j]:
            continue
        # Require a genuine inversion, not two cues mapping to the same words.
        conflict = None
        if j and hits[anchors[j-1]][0] >= hit[1]:
            conflict = anchors[j-1]
        elif j < len(anchors) and hits[anchors[j]][1] <= hit[0]:
            conflict = anchors[j]
        if conflict is None:
            continue
        neighbor = rows[conflict]
        relation = '早于' if i > conflict else '晚于'
        note = f'原稿中本句{relation}「{neighbor["text"][:35]}」，字幕次序相反。请核对是否有意前置或回顾。'
        issues.append(_issue('order', [rows[i]], note, lines[first:stop], expected_start=neighbor['start']))
    return issues, located


def _text_review(rows, lines):
    starts, chunks, pos = [], [], 0
    for cue in rows:
        starts.append(pos)
        chunks.append(cue['normalized'])
        pos += len(chunks[-1])
    tape = ''.join(chunks)
    index = _grams(tape)
    counts = Counter(line['normalized'] for line in lines)
    hits = [_match(line['normalized'], tape, index) if counts[line['normalized']] == 1 else None
            for line in lines]
    kept = _ordered(hits)
    issues, located = _cue_order(rows, lines)
    cue_inversions = bool(issues)

    def cues(a, b):
        return rows[bisect_right(starts, a)-1:bisect_left(starts, b)]

    for i, hit in enumerate(hits):
        if not hit:
            continue
        a, b, score = hit
        line = lines[i]
        span = cues(a, b)
        if any(c['intentional'] for c in span):
            continue
        if not cue_inversions and i not in kept and score >= .88 and len(line['normalized']) >= 4:
            issues.append(_issue('order', span, '这句的字幕位置偏离原稿顺序，请核对是否有意前置或回顾。', [line]))
        elif score < 1:
            actual = tape[a:b]
            whole = ''.join(c['normalized'] for c in span)
            # An omitted word at a cue boundary is otherwise outside the
            # first/last exact fragment. Only expand within the same cues.
            if len(whole) == len(line['normalized']) and len(whole)-len(actual) <= 3:
                actual = whole
            note = _wording(line['normalized'], actual)
            if note:
                issues.append(_issue('wording', span, note, [line]))

    # A low similarity by itself does not mean a sentence is missing. Require
    # tight, ordered flanking anchors and no room for a spoken paraphrase.
    anchors = sorted(kept)
    for left, right in zip(anchors, anchors[1:]):
        if right - left < 2:
            continue
        a, b = hits[left][1], hits[right][0]
        if not 0 <= b-a <= 3 or min(hits[left][2], hits[right][2]) < .88:
            continue
        if any(hits[left+1:right]) or any(j in located for j in range(left+1, right)):
            continue
        gap = lines[left+1:right]
        if any(counts[item['normalized']] > 1 for item in gap):
            continue
        size = sum(len(item['normalized']) for item in gap)
        if size < 6 or size <= 3*(b-a):
            continue
        span = cues(a-1, b+1)
        issues.append(_issue('missing', span, '两侧原文在字幕中相邻，中间稿句未找到。请在衔接处试听，排除字幕遗漏或有意精简。', gap))

    original = ''.join(line['normalized'] for line in lines)
    for m in _REPEAT.finditer(tape):
        phrase = m.group(1)
        span = cues(*m.span())
        if len(set(phrase)) < 3 or (len(phrase) < 16 and not _HAN.search(phrase)):
            continue
        if any(c['intentional'] for c in span) or any(y['start']-x['end'] > 2 for x,y in zip(span,span[1:])):
            continue
        if phrase + phrase in original or m.group() in original:
            continue
        anchor = next((line for line in lines if phrase in line['normalized']), None)
        issues.append(_issue('repeat', span, f'「{phrase}」连续出现，请试听是否重复起句或保留了两遍。', [anchor] if anchor else []))
    return hits, issues


def _layers(project):
    """Yield only onscreen text and asset metadata, never instructions or scene notes."""
    fps = _number(project.get('fps'), 30)
    if fps <= 0:
        return
    assets = {a.get('id'): a for a in project.get('assets') or [] if a.get('id')}
    plan = (project.get('production') or {}).get('plan') or {}
    targets = {s['scene_id']: s for s in plan.get('scenes', []) if s.get('scene_id')}
    cursor = 0
    for scene in project.get('scenes') or []:
        base = cursor / fps
        cursor += max(0, _number(scene.get('frames')))
        duration = cursor/fps - base
        sid, aid = scene.get('id'), scene.get('asset_id')
        target = targets.get(sid)
        if target:
            labels = target.get('editorial_labels', [target.get('label')]) or []
            title = target.get('editorial_title')
        else:
            labels, title = scene.get('labels') or [], scene.get('title')
        layers = [(item, '标注') for item in labels if item]
        if not layers and title:
            layers.append(({'text': title}, '标题'))
        if not target:
            layers.extend((item, '大字') for item in scene.get('hero_titles') or [])
            layers.extend((item, '画中画描述') for item in scene.get('overlays') or [])
        layers.append(({'asset_id': aid}, '素材描述'))
        for item, source in layers:
            start = max(0, _number(item.get('start')))
            end = min(duration, _number(item.get('end'), duration))
            if end-start < .35 or _number(item.get('opacity'), 1) <= 0:
                continue
            asset_id = item.get('asset_id', aid)
            if source.endswith('描述'):
                asset = assets.get(asset_id, {})
                texts = [asset.get('description'), *(asset.get('tags') or [])]
            else:
                texts = [item.get(k) for k in ('text', 'primary', 'secondary')]
            for text in texts:
                if isinstance(text, str) and text.strip():
                    yield base+start, base+end, sid, asset_id, source, text


def _tokens(text):
    for match in _LATIN.finditer(text):
        word = match.group()
        if re.search(r'(不是|并非|不含|非|not)\s*$', text[:match.start()], re.I):
            continue
        if word.casefold() not in ('the', 'and', 'for', 'with', 'from', 'today'):
            yield word
    for word in _HAN.findall(text):
        if 3 <= len(word) <= 10 and not word.startswith(('并非', '不是', '不含', '非')):
            yield word


def _visual_review(project, rows, lines, hits):
    layers = list(_layers(project))
    if not layers:
        return []
    # Inverted index of relevant terms only. Do not scan every caption for each shot.
    wanted = {normalize(term) for *_, text in layers for term in _tokens(text)}
    han = {word for word in wanted if _HAN.fullmatch(word)}
    lengths = {len(word) for word in han}
    mentions = defaultdict(list)
    starts = [r['start'] for r in rows]
    char_starts, count = [], 0
    for i, cue in enumerate(rows):
        char_starts.append(count)
        count += len(cue['normalized'])
        present = {normalize(m.group()) for m in _LATIN.finditer(cue['text'])}
        for span in _HAN.findall(cue['text']):
            for n in lengths:
                present.update(span[j:j+n] for j in range(len(span)-n+1) if span[j:j+n] in han)
        for term in present & wanted:
            mentions[term].append(i)
    line_by_row = {}
    for hit, line in zip(hits, lines):
        if hit:
            for i in range(bisect_right(char_starts, hit[0])-1, bisect_left(char_starts, hit[1])):
                line_by_row[i] = line
    issues, seen = [], set()
    for a,b,sid,aid,source,text in layers:
        left = max(0, bisect_right(starts, a)-1)
        if rows[left]['end'] <= a:
            left += 1
        right = bisect_left(starts, b)
        if right <= left:
            continue
        for word in _tokens(text):
            term = normalize(word)
            positions = mentions[term]
            j = bisect_left(positions, left)
            if not positions or (j < len(positions) and positions[j] < right):
                continue
            # Require the previous and next utterance to belong to different
            # contexts. Carryover of a device within its own chapter is normal.
            before = a - rows[positions[j-1]]['end'] if j else math.inf
            after = rows[positions[j]]['start'] - b if j < len(positions) else math.inf
            if before < .65 or after < .65:
                continue
            metadata = source.endswith('描述')
            if after <= 20 and (not j or before > 20) and (not metadata or after >= 1.5):
                expected = rows[positions[j]]['start']
                why = f'「{word}」在后面的字幕才出现，检查是否提前露出。'
            elif before <= 6 and after > 20 and not metadata:
                expected = rows[positions[j-1]]['start']
                why = f'「{word}」对应的是前面一句，检查是否沿用了上一段的标注。'
            else:
                continue
            key = (a, b, sid, term)
            if key in seen:
                continue
            seen.add(key)
            message = f'{source}中{why}' + ('素材描述仅供定位，请看原画面确认。' if metadata else '')
            line = line_by_row.get(left)
            issue = _issue('visual', rows[left:right], message, [line] if line else [],
                           scene_id=sid, asset_id=aid, term=word, evidence=source,
                           expected_start=expected)
            issue.update(start=round(max(a, rows[left]['start']), 6),
                         end=round(min(b, rows[right-1]['end']), 6))
            issues.append(issue)
    return issues


def evaluate(project, script=''):
    """Review current captions in playback order. No IO, model call or project mutation."""
    provided = isinstance(script, str) and bool(script.strip())
    source = script if provided else project.get('script') or ''
    lines = list(_passages(source)) if isinstance(source, str) else []
    rows = _cues(project)
    info = dict(available=bool(rows), script_source=('provided' if provided else 'project') if lines else 'none',
                caption_count=len(rows), script_count=len(lines), matched_count=0,
                counts={}, total=0, issues=[], scope=SCOPE, audio_verified=False, media_verified=False)
    if not rows:
        return dict(info, reason='当前时间线没有有效的带时间字幕，请先导入或生成字幕。')
    hits, issues = _text_review(rows, lines)
    issues.extend(_visual_review(project, rows, lines, hits))
    issues.sort(key=lambda i: (i['start'], i['end'], i['kind']))
    info.update(matched_count=sum(hit is not None for hit in hits), total=len(issues),
                counts=dict(Counter(issue['kind'] for issue in issues)), issues=issues)
    return info
