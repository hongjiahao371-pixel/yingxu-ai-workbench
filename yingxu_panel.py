"""Create an optional local ballot from the pending panel, without exposing its key."""
import argparse
from hashlib import sha256
from pathlib import Path
import json
import re


def build(root):
    root = Path(root).resolve(strict=True)
    directory = root / 'review'
    if directory.is_symlink() or directory.resolve(strict=True).parent != root:
        raise ValueError('复评目录不可用')
    brief = directory / 'brief.txt'
    manifest = root / 'sources.json'
    if brief.is_symlink() or manifest.is_symlink():
        raise ValueError('只支持本地复评文件')
    groups = json.loads(manifest.read_text('utf8'))['groups']
    instructions = brief.read_text('utf8')
    data = []
    for i, group in enumerate(groups, 1):
        ticks = group['ticks']
        if not ticks or not all(type(n) is int and n >= 0 for n in ticks) or sorted(set(ticks)) != ticks:
            raise ValueError('抽帧位置异常')
        images = []
        for j, record in enumerate(group['images']):
            name = str(i) + chr(65+j) + '.jpg'
            image = directory / name
            if (record['name'] != name or image.is_symlink() or
                    sha256(image.read_bytes()).hexdigest() != record['hash']):
                raise ValueError('匿名图片缺失或已变化')
            images.append(name)
        if not images:
            raise ValueError('无候选图片')
        cue = re.search(r'^第 '+str(i)+r' 组[^\n]*\n([^\n]*)', instructions, re.M)
        data.append(dict(files=images, ticks=ticks, cue=cue.group(1) if cue else ''))
    if not data:
        raise ValueError('缺少复评组')
    txt = json.dumps(data, ensure_ascii=False).replace('<',r'\u003c')
    page = directory / '匿名复评.html'
    with page.open('x',encoding='utf8') as out:
        out.write(HTML.replace('__INPUT__', txt))
    return page


HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>映序 · 匿名视觉复评</title>
<style>
*{box-sizing:border-box}body{background:#10191b;color:#edf3f0;font:15px/1.65 "Microsoft YaHei",system-ui;margin:0}main{max-width:1390px;margin:auto;padding:18px}
b{color:#9ee6cf}header,nav,.row{display:flex;align-items:center;gap:9px;flex-wrap:wrap}header{justify-content:space-between}
p{color:#c4cfcc;margin:8px 0}summary{cursor:pointer}button,select,textarea{font:inherit;padding:6px 12px;background:#19282c;color:inherit;border-radius:8px;border:1px solid #435450}
button,select{cursor:pointer}button[aria-pressed=true],#save:enabled{color:#132525;background:#a4e9d1}button:disabled{opacity:.48;cursor:default}button:focus-visible{outline:2px solid #facc78}
img{display:block;width:100%;height:auto}figure{margin:8px 0;max-height:55vh;overflow:auto;background:#080e10}figure.big img{min-width:1450px}
label{display:inline-flex;align-items:center;gap:6px}textarea{display:block;margin:10px 0;width:100%;height:78px}nav{margin-top:10px}details{color:#c4cfcc}
</style><main><header><b>映序　/　匿名视觉复评</b><div class="row"><span id="status"></span><button id="save" disabled>导出 scores.json</button></div></header>
<details><summary>审片与打分说明</summary><p>请逐张看完，按主体表现和构图、叙事与情绪、信息清晰度独立打分。5 分可以直接用，4 分有小瑕疵，3 分有明显缺口，2 分需重剪，1 分失效。可同分。只评能看到的内容，不猜作者、声音或动物心理。选一帧，写下画面依据。切换保留输入，关闭页面会清空。完成后导出并将文件放进当前目录。</p></details>
<nav id="groups"></nav><p id="cue"></p><nav id="clips"></nav>
<figure id="box"><img id="pic" alt="匿名候选时序抽帧"></figure>
<div class="row" id="form"></div><textarea id="why" minlength="5" maxlength="240" placeholder="记录一处具体的画面依据，5 至 240 字。"></textarea>
<p id="tip">按时间从左到右逐行阅读。每一组都会重新抽签。</p></main>
<script>
const data=__INPUT__,$=id=>document.getElementById(id);
let i=0,j=0;
const visits=data.map(x=>x.files.map(()=>false)),answers=data.map(x=>x.files.map(()=>[0,0,0,-1,'']));
function ok(x){return x.slice(0,3).every(n=>n>=1&&n<=5)&&x[3]>=0&&x[4].trim().length>=5&&x[4].trim().length<=240}
function update(){
 let n=0,m=0;answers.forEach((g,u)=>g.forEach((a,v)=>{m++;if(visits[u][v]&&ok(a))n++}));
 $('save').disabled=n!==m;$('status').textContent='已填写 '+n+' / '+m;
}
function add(parent,label,fn,state){const b=document.createElement('button');b.textContent=label;b.onclick=fn;if(state!==undefined)b.setAttribute('aria-pressed',state);$(parent).append(b)}
function show(u,v){
 i=u;j=v;const row=answers[i][j],q=data[i];
 for(const id of ['groups','clips','form'])$(id).replaceChildren();
 data.forEach((g,k)=>add('groups','第 '+(k+1)+' 组',()=>show(k,0),i===k));
 q.files.forEach((file,k)=>add('clips','候选 '+String.fromCharCode(k+65),()=>show(i,k),k===j));
 add('clips','展开细节',()=>$('box').classList.toggle('big'));
 $('cue').textContent=q.cue;$('box').scrollTo(0,0);
 $('pic').onload=()=>{visits[u][v]=true;update()};
 $('pic').onerror=()=>{$('tip').textContent='未能读取图片，请核对复评目录。';visits[u][v]=false;update()};
 $('pic').src=q.files[j];
 ['主体和构图','叙事与情绪','信息清晰度','证据帧'].forEach((title,k)=>{
   const label=document.createElement('label'),s=document.createElement('select');
   label.textContent=title;s.add(new Option('请选择',k===3?-1:0));
   for(const n of k===3?q.ticks:[1,2,3,4,5])s.add(new Option(k===3?'f '+n:n,n));
   s.value=row[k];s.onchange=()=>{row[k]=Number(s.value);update()};label.append(s);$('form').append(label);
 });
 $('why').value=row[4];$('why').oninput=()=>{row[4]=$('why').value.trim();update()};
 update()
}
$('save').onclick=()=>{
 if($('save').disabled)return;
 const a=document.createElement('a');a.download='scores.json';a.href=URL.createObjectURL(new Blob([JSON.stringify(answers)],{type:'application/json'}));
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
};
show(0,0)
</script></html>"""


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('panel',type=Path)
    print(build(parser.parse_args().panel))
