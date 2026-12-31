"""Read-only queue for better rated renders rejected by automatic checks."""
from pathlib import Path
import argparse
import json
import math


def queue(schema, report):
    fps = schema["fps"]
    if not isinstance(fps, (float, int)) or not math.isfinite(fps) or fps <= 0:
        raise ValueError("需要有效帧率")
    offset, rows = 0, []
    for unit, section in zip(schema["units"], report["sections"], strict=True):
        n = unit["frames"]
        if section.get("frames") != n:
            raise ValueError("复核与脚本时长不符")
        screen = section["screening"]
        selected = [x for x in screen["candidates"] if x["name"] == screen["winner"]]
        if len(selected) != 1:
            raise ValueError("无法确认入选稿")
        ref = selected[0]
        base = (ref.get("panel42") or {}).get("total")
        for c in screen["candidates"]:
            grade = (c.get("panel42") or {}).get("total")
            if (c is ref or not c.get("blocked") or grade is None or
                    base is None or grade <= base):
                continue
            # Consolidate adjacent detections and inspect what happens next.
            events = sorted(set(f["frame"] for f in c.get("flags", [])
                                if type(f.get("frame")) is int and 0 <= f["frame"] < n))
            groups = []
            for f in events:
                if not groups or f - groups[-1][-1] > max(1, round(.35 * fps)):
                    groups.append([])
                groups[-1].append(f)
            for group in groups or [[]]:
                left = max(0, group[0] - math.ceil(fps)) if group else 0
                right = min(n, 1 + group[-1] + math.ceil(fps)) if group else n
                rows.append(dict(unit=unit["id"], selected=ref["name"],
                    selected_grade=base, rejected=c["name"], rejected_grade=grade,
                    selected_video=ref["hash"], rejected_video=c["hash"],
                    flagged=group, start_frame=offset+left, end_frame=offset+right,
                    reasons=list(dict.fromkeys(str(f.get("text","")) for f in c.get("flags", [])
                                               if f.get("frame") in group)),
                    actions=c.get("content",{}).get("action_windows",[])))
        offset += n
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="检查被自动拦截的更高视觉评分稿，不更改选稿")
    p.add_argument("--schema", type=Path, required=True)
    p.add_argument("--audit", type=Path, required=True)
    a = p.parse_args()
    cfg, report = [json.loads(f.read_text(encoding="utf-8-sig")) for f in (a.schema, a.audit)]
    print(json.dumps(queue(cfg, report), indent=2, ensure_ascii=False))
