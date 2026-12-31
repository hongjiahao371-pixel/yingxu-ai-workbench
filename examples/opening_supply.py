"""Inspect first-shot evidence and competing later uses without modifying a cut."""
from pathlib import Path
import argparse
import json
import sys

if __package__ in ("", None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import opening_story as story


def inspect(cfg, plan):
    units, segments = cfg["units"], plan["segments"]
    if [u["id"] for u in units] != [s["id"] for s in segments]:
        raise ValueError("脚本与方案的段号未对齐")
    result = []
    for idx, (u, seg) in enumerate(zip(units, segments, strict=True)):
        rules = story._rules(u) if u.get("opening") else []
        if not rules:
            continue
        spans = list(story.ad.spans(seg["shots"]))
        a, b, original = spans[0]
        later = segments[idx + 1:]
        for rule in rules:
            l, r, text = u["cues"][rule["cue"]]
            if not (a < r and l < b):
                continue

            def accepted(takes):
                unit = dict(u, opening=dict(u["opening"], later_shots=takes))
                pool = story._offers(cfg, unit, seg, a, b, spans, [rule])
                return sorted({x[0] for x in pool if story._line(cfg, u, [(a, b, x)], rule)["ok"]})

            available = accepted([])
            remain = accepted([x for row in later for x in row["shots"]])
            used = {k: [row["id"] for row in later if any(story.ao._source(cfg, y[0]) ==
                    story.ao._source(cfg, k) for y in row["shots"])] for k in available if k not in remain}
            result.append(dict(unit=u["id"], phrase=text, goal=rule.get("target",text),
                               shot=original[0], frames=b-a,
                               passed=story._line(cfg, u, [spans[0]], rule)["ok"],
                               before=available, after=remain, also_used=used))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="沿用首镜长度，核对后段选材对开场证据的影响")
    p.add_argument("--schema", type=Path, required=True)
    p.add_argument("--plan", type=Path, required=True)
    args = p.parse_args()
    schema, plan = [json.loads(f.read_text(encoding="utf-8-sig")) for f in (args.schema, args.plan)]
    print(json.dumps(inspect(schema, plan), indent=2, ensure_ascii=False))
