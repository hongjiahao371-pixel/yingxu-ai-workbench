"""生成同目录 MP4 的离线复用对照页。用实际渲染所用的完整时间线。

python examples/review_intervals.py --schema schema.json --plan E1.used.json --video E1.mp4 --out review.html

生成后将成片和 HTML 放在一起。只读 JSON，不复制视频，不需要服务器。
"""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.source_reuse import measure


def label(value, fallback):
    text = str(value).strip()
    return text if text and not re.search(r"[/\\:\x00-\x1f]", text) else fallback


def detail(unit, asset, left, right):
    for rule in unit.get("beats", []) + unit.get("needs", []):
        a, b = rule["range"]
        if asset in rule["assets"] and left < b and right > a:
            text = label(rule.get("text", ""), "")
            if text:
                return text + ("（仅列此素材）" if len(rule["assets"]) == 1 else "")
    return "该镜头没有单列的画面要求"


def report(cfg, plan):
    fps, segments = cfg["fps"], plan["segments"]
    rows = measure(cfg, segments)
    shots, sources, sections, items = {}, {}, [], []
    total = 0
    for i, (unit, segment, row) in enumerate(zip(cfg["units"], segments, rows)):
        section = f"第 {i + 1} 段 " + label(unit.get("name", ""), "")
        sections.append([section, row["overlap_frames"], row["allowed_frames"]])
        by_frame = {item["frame"]: item for item in row["items"]}
        frame = 0
        if segment.get("id", unit.get("id")) != unit.get("id", segment.get("id")):
            raise ValueError(f"第 {i + 1} 段编号不符")
        for j, (asset, start, length, speed, *_) in enumerate(segment["shots"]):
            info = cfg["assets"][asset]
            source = info.get("source_id", asset)
            lo = info.get("source_offset", 0) + start
            hi = lo + length * speed / fps
            current = dict(title=f"{section} · 第 {j + 1} 镜", rate=speed,
                           time=total / fps, duration=length / fps, lo=lo, hi=hi,
                           need=detail(unit, asset, frame, frame + length))
            shots[i, j] = current
            if frame in by_frame:
                hit = by_frame[frame]
                entry = sources.setdefault(source, [label(source, f"原片 {len(sources)+1}"), 0, 0])
                entry[1 + int(hit["allowed"])] += hit["frames"]
                pairs = []
                for key in hit["earlier"]:
                    earlier = shots[tuple(key)]
                    pairs.append(dict(a=earlier, b=current, lo=max(earlier["lo"], lo),
                                      hi=min(earlier["hi"], hi)))
                items.append(dict(source=entry[0], count=hit["frames"], allowed=hit["allowed"],
                                  still=bool(info.get("still")), pairs=pairs))
            frame += length
            total += length
        if frame != unit["frames"]:
            raise ValueError(f"第 {i + 1} 段镜头总帧数与脚本不符")
    return dict(fps=fps, duration=total / fps, sections=sections, sources=list(sources.values()), items=items)


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; media-src 'self' file:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>映序 · 成片复用对照</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#10191c;color:#ecf4f1;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1170px;padding:26px 4vw 50px;margin:auto}header{color:#95e1cc;letter-spacing:.16em}
h1{font-size:clamp(25px,4vw,36px);margin:12px 0 0}h2{font-size:17px;margin:0 0 10px}p,small{color:#b0c3c4;margin:6px 0 12px;display:block}
article,footer,.split{display:grid;grid-template-columns:minmax(0,1.85fr) minmax(0,1fr);gap:16px}
article,footer{margin-top:20px}.split,footer{grid-template-columns:repeat(2,minmax(0,1fr))}
aside,section{background:#19272b;border:1px solid #2c3a3d;border-radius:15px;padding:18px;overflow-wrap:anywhere}
video{width:100%;max-height:53vh;aspect-ratio:16/9;display:block;background:#080e10;border-radius:12px}
nav{display:flex;gap:9px;flex-wrap:wrap;margin:12px 0}button{border:1px solid #3b5157;border-radius:9px;background:#203238;color:inherit;font:inherit;cursor:pointer;padding:9px 14px}
button:hover{border-color:#8ed5c7}button:focus-visible,input:focus-visible{outline:3px solid #ffd793}
button[aria-pressed=true],#play{background:#9be3cf;border-color:#9be3cf;color:#102e28;font-weight:650}
.split{margin:12px 0;gap:8px}.split button{text-align:left;font-size:14px;white-space:pre-line;overflow-wrap:anywhere}
input{width:100%;accent-color:#9be3cf;margin:10px 0;cursor:pointer}strong,output{color:#abead9}#warn{color:#ffd793}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{font-weight:400;padding:7px 0;border-top:1px solid #334145;text-align:right}
th{color:#acc2c2}td:first-child,th:first-child{text-align:left;width:48%}[hidden]{display:none}
@media(max-width:780px){article,footer{grid-template-columns:minmax(0,1fr)}main{padding:17px 14px}aside,section{padding:14px}button{padding:9px;font-size:14px}}
</style>
<main><header>映序　/　成片复核</header><h1>同一段画面用了几次？</h1><p id="summary"></p>
<div id="review">
<nav id="clips" aria-label="按后一次使用的镜头选择"></nav>
<article><div>
<video id="v" playsinline controls preload="metadata"></video><p id="warn" role="alert"></p>
<div class="split"><button id="a"></button><button id="b"></button></div>
<output id="pos"></output><input id="seek" type="range" min="0" max="1" step="0.0001" aria-label="在共同素材内定位">
<nav><button id="play">播放当前区间</button><button id="context">连同前后各 1.5 秒播放</button></nav>
</div><aside>
<h2 id="source"></h2><p id="range"></p><nav id="owners" aria-label="选择较早的镜头"></nav>
<strong>A　较早的画面要求</strong><p id="needA"></p>
<strong>B　后来的画面要求</strong><p id="needB"></p>
<strong>复核提示</strong><p id="reason"></p>
<small>拖动滑块后切换 A、B，可对照同一原片时刻。播放上下文时，留意两处旁白需要的动作是否不同。</small>
</aside></article></div>
<footer><section><h2>复用原片 · 帧数</h2><table id="sources"></table></section>
<section><h2>成片段落 · 帧数</h2><table id="sections"></table></section></footer>
<p>按后一次使用的镜头计数。与多个早期镜头重合时，先合并原片区间，再按后一次的倍速折算成片帧数并取整。指定回看单列。静图按后一次整镜计。</p>
<small>时间按剪辑计划换算，区间不含终点。浏览器定位和变速采样可能有帧差。画面要求来自脚本，仅供核对，无法据此确定实际选镜原因。</small>
<noscript>请启用浏览器脚本以进行本地对照。</noscript></main>
<script>
const data=__DATA__, $=id=>document.getElementById(id), v=$('v'), seek=$('seek');
const sec=x=>x.toFixed(3)+' 秒', sum=i=>data.sections.reduce((n,s)=>n+s[i],0);
$('summary').textContent='全片重复 '+sum(1)+' 帧 · 指定回看 '+sum(2)+' 帧 · '+data.fps.toFixed(3)+' 帧/秒';
for(const id of ['sources','sections']){
 const t=$(id), head=t.insertRow();
 for(const col of [id==='sources'?'素材':'段落','重复','指定回看']){
  const th=document.createElement('th');th.textContent=col;head.append(th)
 }
 for(const row of data[id]){const tr=t.insertRow();for(const x of row)tr.insertCell().textContent=x}
}
let item,pair,side,stop=null,progress=.5;
function tabs(id,labels,fn){
 const root=$(id);root.replaceChildren();
 labels.forEach((name,i)=>{
  const b=document.createElement('button');b.textContent=name;
  b.onclick=()=>{for(const node of root.children)node.setAttribute('aria-pressed',node===b);fn(i)};
  root.append(b)
 });
 root.firstChild.click()
}
function bounds(s){
 if(item.still)return [s.time,s.time+s.duration];
 return [pair.lo,pair.hi].map(t=>s.time+(t-s.lo)/s.rate)
}
function show(p){
 progress=Math.max(0,Math.min(1,p));seek.value=progress;
 const [l,r]=bounds(pair[side]);
 $('pos').textContent=(item.still?'静图进度 '+Math.round(progress*100)+'%':'原片 '+sec(pair.lo+(pair.hi-pair.lo)*progress))+
   '　·　'+side.toUpperCase()+' 成片 '+sec(l+(r-l)*progress)
}
function select(key,p){
 v.pause();stop=null;side=key;
 for(const k of ['a','b']){
  const s=pair[k],[l,r]=bounds(s);
  $(k).textContent=k.toUpperCase()+'　'+s.title+'\n'+l.toFixed(3)+' – '+sec(r)+'　'+s.rate+'×';
  $(k).setAttribute('aria-pressed',k===key)
 }
 show(p);
 const [l,r]=bounds(pair[side]);
 if(v.readyState)v.currentTime=Math.min(r-Math.min(.001,(r-l)/2),l+(r-l)*progress)
}
function choose(i){
 item=data.items[i];$('source').textContent=item.source+' · 后一镜共 '+item.count+' 帧';
 $('reason').textContent=item.allowed?'脚本或素材设置允许回看。可检查这次回看能否帮助理解。':
 '此处未标为指定回看。若删去会丢失脚本所需的动作，宜先保留，再核对能否改用另一段画面。';
 $('owners').hidden=item.pairs.length<2;
 tabs('owners',item.pairs.map((q,j)=>'较早镜头 '+(j+1)),j=>{
  pair=item.pairs[j];$('needA').textContent=pair.a.need;$('needB').textContent=pair.b.need;
  $('range').textContent=item.still?'同一静图，按各镜头的相对进度对照。':'共同原片区间　'+pair.lo.toFixed(3)+' – '+sec(pair.hi);
  select('a',.5)
 })
}
function play(extra){
 if(!v.readyState)return;
 const [l,r]=bounds(pair[side]);stop=Math.min(v.duration,r+extra);
 v.currentTime=Math.max(0,l-extra);
 v.play().catch(e=>{if(e.name!=='AbortError')$('warn').textContent='请使用播放器的播放按钮。'})
}
function tick(){
 if(!v.paused&&!v.seeking){
  const [l,r]=bounds(pair[side]);
  if(v.currentTime>=l&&v.currentTime<r)show((v.currentTime-l)/(r-l));
  else $('pos').textContent='区间外 · 成片 '+sec(v.currentTime);
  if(stop!==null&&v.currentTime>=stop){v.pause();stop=null}
 }
 requestAnimationFrame(tick)
}
if(data.items.length){
 for(const key of ['a','b'])$(key).onclick=()=>select(key,progress);
 seek.oninput=()=>select(side,+seek.value);
 $('play').onclick=()=>play(0);$('context').onclick=()=>play(1.5);
 v.onloadedmetadata=()=>{
  if(Math.abs(v.duration-data.duration)>.15)$('warn').textContent='成片时长与计划不符，请核对版本。';
  select(side,progress)
 };
 v.onerror=()=>{$('warn').textContent='无法播放，请检查同目录下的成片文件及浏览器的解码支持。'};
 tabs('clips',data.items.map((q,i)=>(i+1)+'　'+q.source+' · '+q.count+' 帧'+(q.allowed?' 回看':'')),choose);
 v.src='./'+data.video;tick()
}else{$('review').hidden=true;$('summary').textContent+='　未检出复用区间。'}
</script></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("schema", "plan", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--video", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[^/\\:*?"<>|\x00-\x1f]+\.mp4', args.video, re.I):
        parser.error("--video 只接受同目录 MP4 的文件名")
    if args.out.suffix.lower() != ".html":
        parser.error("--out 需要以 .html 结尾")
    data = report(*(json.loads(path.read_text("utf-8-sig")) for path in (args.schema, args.plan)))
    data["video"] = quote(args.video, safe="")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")


if __name__ == "__main__":
    main()
