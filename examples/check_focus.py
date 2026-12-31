"""Read-only preflight for exact subtitle highlights. No media or provider needed."""
from pathlib import Path
import argparse
import json


def inspect(schema, plan, char_limit=8, count_limit=3):
    if min(char_limit, count_limit) < 1:
        raise ValueError("长度和数量限制必须为正")
    rows = []
    for unit, seg in zip(schema["units"], plan["segments"], strict=True):
        if unit["id"] != seg["id"]:
            raise ValueError("段落顺序与脚本不符")
        phrases = seg.get("focus", [])
        if not isinstance(phrases, list) or any(not isinstance(t, str) for t in phrases):
            raise ValueError("focus 须为文字数组")
        issues, placed = [], []
        if len(phrases) > count_limit:
            issues.append(dict(kind="超量", count=len(phrases), limit=count_limit))
        for i, word in enumerate(phrases):
            if len(word) > char_limit:
                issues.append(dict(kind="超长", text=word, count=len(word), limit=char_limit))
            if word in phrases[:i]:
                issues.append(dict(kind="重复", text=word))
            hits = []
            for left, right, line in unit["cues"]:
                if word.strip() and word in line:
                    hits.append([left, right, line.index(word)])
            if not hits:
                issues.append(dict(kind="未命中单条字幕", text=word))
            else:
                placed.append(dict(text=word, intervals=hits))
        rows.append(dict(id=unit["id"], issues=issues, matched=placed))
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="只读检查高亮词在原有字幕中的位置与长度")
    p.add_argument("--schema", type=Path, required=True)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--chars", type=int, default=8)
    p.add_argument("--count", type=int, default=3)
    p.add_argument("--strict", action="store_true", help="有疑点时以状态码 1 退出")
    args = p.parse_args()
    schema, plan = [json.loads(f.read_text(encoding="utf-8-sig")) for f in (args.schema, args.plan)]
    results = inspect(schema, plan, args.chars, args.count)
    print(json.dumps(results, indent=2, ensure_ascii=False))
    if args.strict and any(row["issues"] for row in results):
        raise SystemExit(1)
