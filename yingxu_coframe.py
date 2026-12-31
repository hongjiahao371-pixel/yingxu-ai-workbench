"""Protect co-visible object statements after a recut. Never overwrite inputs."""
from copy import deepcopy
from math import isfinite
from pathlib import Path
import argparse
import json
import re
from backend.auto_director import spans
from backend.semantic_recheck import confirmed


def subjects(text, rules):
    if text in rules.get("claims", {}):
        terms = rules["claims"][text]
        if not isinstance(terms, list) or any(not isinstance(t, str) or not t for t in terms):
            raise ValueError("同框要求应为角色列表")
        return set(terms)
    if not re.search("同框|同时入镜|同时可见", text) or re.search("没|未|不|是否|[?？]", text):
        return set()
    vocab = {"摄像头": "camera", "水面": "surface", "饮水机": "bowl",
             "显卡": "gpu", "主板": "motherboard", "手机": "phone", "猫咪": "pet"}
    vocab.update(rules.get("terms", {}))
    return {role for word, role in vocab.items() if word and word in text}


def supported(cfg, seg, item, roles, rules):
    # Never union two adjacent shots to justify a co-visibility claim.
    start, end = item[:2]
    fps = cfg["fps"]
    for l, r, shot in spans(seg["shots"]):
        if not l <= start < end <= r:
            continue
        k, pos, n, speed, motion, transition = shot
        src = cfg["assets"][k]
        if motion != "still" or transition != "cut" or src.get("excluded") or src.get("still"):
            return False
        lo = pos + (start-l)*speed/fps
        hi = pos + (end-l)*speed/fps
        if not 0 <= lo < hi or not isfinite(hi):
            return False
        def covers(pair):
            return pair[0] <= lo + 1e-6 and pair[1] >= hi - 1e-6
        if not covers(src.get("subject_range", (src["start"], src["end"]))):
            return False
        extra = rules.get("bounds", {}).get(k, {})
        for term in roles:
            if term in extra:
                if not any(covers(pair) for pair in extra[term]):
                    return False
            elif term not in src.get("roles", ()) or not covers(
                    src.get("role_bounds", {}).get(term, (src["start"], src["end"]))):
                return False
        return True
    return False


def review(cfg, before, chosen, rules):
    out = deepcopy(chosen)
    events = []
    for u, old, s in zip(cfg["units"], before["segments"], out["segments"], strict=True):
        if not u["id"] == old["id"] == s["id"]:
            raise ValueError("需相同脚本顺序")
        labels = s.get("labels", [])
        for j, item in enumerate(labels):
            roles = subjects(item[-1], rules)
            if len(roles) < 2 or supported(cfg, s, item, roles, rules):
                continue
            anchors = [x for x in old.get("labels",[]) if x[2:]==item[2:]]
            row = dict(unit=u["id"], text=item[-1], requires=sorted(roles),
                       current=item[:2], action="review", reason="需要逐项核对同框区间")
            events.append(row)
            if len(anchors)!=1 or sum(x[2:]==item[2:] for x in labels)!=1:
                continue
            first = anchors[0]
            row["submitted"] = first[:2]
            if any(d.get(z) for d in (u,old,s) for z in ("locked","preserve_labels","events")) or (
                    confirmed(item,u,old,s) or confirmed(first,u,old,s)):
                row["reason"]="保持锁定、动作关联或确认状态"
                continue
            if (first[1]-first[0] != item[1]-item[0] or first[1]-first[0]<cfg["fps"] or
                    any(k!=j and x[0]<first[1] and x[1]>first[0] for k,x in enumerate(labels)) or
                    any(first[0]<=fx[0]<first[1] or (item[0]<=fx[0]<item[1] and
                        not any(k!=j and z[0]==fx[0] and z in old.get("labels",[])
                                for k,z in enumerate(labels))) for fx in s.get("fx",()))):
                continue
            if (supported(cfg, old, first, roles, rules) and supported(cfg, s, first, roles, rules)):
                labels[j] = deepcopy(first)
                row.update(action="restore",reason="原时段同时支持所有主体，移位后证据不足")
        if any(e["unit"]==u["id"] and e["action"]=="restore" for e in events):
            labels.sort(key=lambda x:x[0])
    return out, events


def main():
    p = argparse.ArgumentParser(description="检查多主体同框图注，按原时段证据另存待审方案")
    for name in ("schema","submitted","chosen","evidence","out"):
        p.add_argument("--"+name,type=Path,required=name not in ("out","evidence"))
    a = p.parse_args()
    if a.out and a.out.exists():
        p.error("请为新草稿选一个尚不存在的文件名")
    inputs = [json.loads(f.read_text("utf-8-sig")) if f else {}
              for f in (a.schema,a.submitted,a.chosen,a.evidence)]
    draft, log = review(*inputs)
    print(json.dumps(log,ensure_ascii=False,indent=2))
    if a.out:
        with a.out.open("x", encoding="utf8") as out:
            json.dump(draft,out,ensure_ascii=False,indent=2)


if __name__=="__main__":
    main()
