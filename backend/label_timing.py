"""Shot-local optional tags. Never generate or rewrite a claim."""
import re
from .revision_review import clean

# A scene-level marker or a persistent comparison can intentionally span shots.
_OVERVIEW = re.compile(r'全程|全过程|对照组|对比|连续观察|同一?机位|判断标准|如何|识别逻辑|步骤|教程|[?？]')
_ACTION = re.compile('舔嘴|舔毛|走近|靠近|起身|低头|抬头|放下|拿起|放上|走开|离开|转身|停留|蹲下|回头|挥手|转头|按下|点击|跳起')
_SPECIFIC = {'drinking', 'feeding', 'sleep', 'idle', 'contrast', 'portrait', 'contact'}
_NEG = re.compile('没有|并非|未见|不曾|未|没|不在|不是')


def _observed(asset, shot, left, a, b, text, fps):
    """Use a positive moment inside the retained part, not merely a file tag."""
    words = set(_ACTION.findall(text))
    if not words or _NEG.search(text) or asset.get('still'):
        return False
    start = shot[1] + (a-left)*shot[3]/fps
    stop = shot[1] + (b-left)*shot[3]/fps
    return any(min(stop, y) > max(start, x) and not _NEG.search(desc)
               and any(word in desc for word in words)
               for x, y, desc in asset.get('moments', ()))


def align(item, shots, assets, windows, roles, minimum, fps, log):
    """Only trim a short spill. A trim cannot create a collision or hide a cut."""
    a, b, place, style, text = item
    if style != 'tag' or _OVERVIEW.search(text):
        return item
    if not (_SPECIFIC.intersection(roles) or _ACTION.search(text)):
        return item
    touched = [(l, r, x) for l, r, x in shots if l < b and a < r]
    if len(touched) < 2:
        return item
    cut = touched[1][0]

    def check(reason):
        log('图注', cut, f'「{text}」跨镜，{reason}，保留待复核', 'review')
        return item

    if len(touched) != 2:
        return check('涉及多个切点')
    if touched[0][2][0] == touched[1][2][0]:
        return check('同源动作可能连续')
    lead, tail = cut-a, b-cut
    if min(lead, tail) > fps*.50 or 3*min(lead, tail) > b-a:
        return check('未能确认所属镜头')
    left, right, shot = touched[int(tail > lead)]
    u, v = max(a, left), min(b, right)
    if v-u < minimum:
        return check('贴合切点后阅读时间不足')
    asset = assets[shot[0]]
    if asset.get('reading') or not any(l <= u and v <= r for l, r in windows):
        return check('缺少可用动作区间')
    if roles:
        if not set(asset.get('roles', ())).intersection(roles):
            return check('主镜头缺少匹配角色')
    elif not _observed(asset, shot, left, u, v, text, fps):
        return check('主镜头缺少对应动作标注')
    log('图注', cut, f'「{text}」对齐第 {cut} 帧切镜，由 {a}–{b} 帧缩至 {u}–{v} 帧', 'move')
    return [u, v, place, style, text]
