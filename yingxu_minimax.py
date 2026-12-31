"""Opt-in MiniMax compact edit request. Only named files are included."""
import argparse, base64, hashlib, json, re, time
from pathlib import Path

MODEL='MiniMax-M3.1-Flash'

def bundle(brief, images, review=None):
    if not 1 <= len(images) <= 4:
        raise ValueError('只接受 1 至 4 张已检查的 JPEG 索引图')
    text=Path(brief).read_text('utf-8-sig')
    if review is not None:
        text+='\n'+Path(review).read_text('utf-8-sig')
    if len(text.encode())>80000 or re.search(r'(?i)sk-[a-z0-9_-]{15,}|https?://|[a-z]:[/\\]|\b\d{10,}\b|\b[\w.-]+@[\w.-]+\.[a-z]+',text):
        raise ValueError('请检查提交文本长度、路径、密钥、账号或链接')
    raw=[Path(img).read_bytes() for img in images]
    if any(not z.startswith(b'\xff\xd8\xff') or not z.endswith(b'\xff\xd9') or len(z)>2500000 for z in raw):
        raise ValueError('图片必须是小于 2.5 MB 的 JPEG')
    sha=lambda x:hashlib.sha256(x).hexdigest()
    digest=sha('|'.join([MODEL,sha(text.encode()),*map(sha,raw)]).encode())
    content=[dict(type='text',text=text)]+[
        dict(type='image_url',image_url={'url':'data:image/jpeg;base64,'+base64.b64encode(z).decode('ascii')})
        for z in raw]
    return digest,[dict(role='user',content=content)]


def submit(brief,images,review,output,approval,cfg=None):
    digest,msgs=bundle(brief,images,review)
    if not approval:
        print('仅本机检查。提交前请逐张核对隐私及口播文字。资料摘要',digest)
        return
    from backend import core,agent_runner
    output=Path(output)
    receipt=output.with_suffix('.receipt.json')
    if output==receipt or output.exists() or receipt.exists():
        raise FileExistsError('请另选未用过的输出路径')
    if cfg is None:
        core.init()
        cfg=core.provider_config()
    model=MODEL
    base=cfg['base_url'].rstrip('/')
    if base not in ('https://api.minimax.cn/v1','https://api.minimaxi.com/v1') or cfg.get('model')!=model or approval!=digest:
        raise ValueError('需匹配国内官方地址、MiniMax-M3.1-Flash 和本次资料摘要')
    if not core.api_key():
        raise ValueError('请先在工作台配置模型密钥')
    params=dict(base_url=base,model=model,vision_model=model,max_tokens=6400,timeout=175,agent_reasoning_effort='low')

    # Capture only provider model identity from SSE. Never log credentials or chain of thought.
    seen=set()
    real=agent_runner.receive_sse
    def events(lines):
     for ln in lines:
      if ln.startswith('data:'):
       try:
        r=json.loads(ln[5:].strip());m=r.get('model')
        if m and re.fullmatch('[A-Za-z0-9._-]{1,80}',m):seen.add(m)
       except Exception:pass
      yield ln
    agent_runner.receive_sse=lambda lines,*a,**kw:real(events(lines),*a,**kw)
    t=time.monotonic()
    try:
     reply,count=agent_runner.request_model(params,msgs,vision=True)
    except Exception as exc:
     msg=str(exc)
     print(type(exc).__name__, re.findall(r'(?i)返回 [45]\d\d|response [45]\d\d|api key|连接中断|余额|额度|超时|模型不存在|quota|billing|timeout|too many requests|rate limit|无效|overloaded|权限|未返回|拒绝访问|forbidden|denied|unsupported|invalid|unknown model|context length|expired|\b\d{4}\b',msg)[:10])
     raise SystemExit(2) from None
    finally:
     agent_runner.receive_sse=real
    body=reply['content'].strip()
    body=re.sub(r'^' + chr(96)*3 + r'(?:json)?\s*|\s*'+chr(96)*3+r'$','',body)
    with output.open('xb') as f:
     f.write(body.encode())
    record=dict(endpoint=base,requested=model,reported=sorted(seen),elapsed=round(time.monotonic()-t,2),input_hash=digest,usage={k:count.get(k) for k in ('prompt_tokens','completion_tokens','total_tokens')},bytes=output.stat().st_size,sha256=hashlib.sha256(body.encode()).hexdigest())
    with receipt.open('x',encoding='utf8') as f:
        json.dump(record,f,indent=2)
    print(model,record['reported'],record['bytes'],'字节')
    if record['bytes']>6000 or record['reported']!=[model]:
        raise ValueError('返回超过预算或模型身份未确认，已保存供检查，不能直接进入自动剪辑')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description='只对指定的简报和脱敏索引图调用国内 MiniMax，一次一稿')
    cli.add_argument('--brief',required=True)
    cli.add_argument('--images',nargs='+',required=True)
    cli.add_argument('--review')
    cli.add_argument('--out',required=True)
    cli.add_argument('--send',help='将已核对的本轮资料摘要作为参数。省略时绝不请求模型。')
    a=cli.parse_args()
    submit(a.brief,a.images,a.review,a.out,a.send)
