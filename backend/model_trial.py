"""Small provider checks. No project access, no agent execution or retries."""
from __future__ import annotations
import base64
import json
import re
import secrets
import threading
import time
from . import core, agent_runner

EDIT_GUIDE=('按原稿顺序把每句的编号、动词和要证明的对象绑定到一个镜头编号，逐句独立选择。'
            '实物出场跟随口播。设想用标明设想的示意，实际接入看操作界面，摆放看手部动作。'
            '区分费用证据与人的反应，参数按准确型号和项目匹配，区分否定与肯定。'
            '保留口播和试听保护。检查是否有缺号、串句、重复用镜或不够长的镜头。'
            '有冲突先抽帧或回听，缺依据就标待核。素材描述不能当作已看过画面。')
VERSION='cut-1'
_LOCK=threading.Lock()

def choice_instruction(count):
    return (EDIT_GUIDE+f' 每个编号独立填写一个大写英文字母，共{count}项，按对应行内的选项选择。'
            '只返回一个 JSON 对象，键是字符串形式的原行号，值是一个大写选项字母。不要合并为一串，不附解释。')

def strict_object(text):
    def pairs(rows):
        d=dict(rows)
        if len(d)!=len(rows):raise ValueError('重复编号')
        return d
    if not isinstance(text,str) or len(text)>12000:raise ValueError('未得到有效正文')
    value=json.loads(re.sub(r'^' + chr(96)*3 + r'(?:json)?\s*|\s*' + chr(96)*3 + r'$','',text.strip()),object_pairs_hook=pairs)
    if type(value) is not dict:raise ValueError('需按题号返回')
    return value

def choices(text, deck):
    data=strict_object(text)
    if set(data)!={str(c['line']) for c in deck} or not all(
        type(data[str(c['line'])]) is str and data[str(c['line'])] in c['shots'] for c in deck):
        raise ValueError('题号或选项不一致')
    return [data[str(c['line'])] for c in deck]

# No user material or correct answers leave this module during a check.
# These are deliberately synthetic editing scenarios, independent of any project.
CASES=[
 ('否定动作','它在食盆边坐了半天，一口也没吃。',['宠物低头咀嚼','宠物坐着望向食盆，未进食','给食盆倒粮'],1),
 ('设想与实测','我当时想，能不能让温度超标的消息自己弹出来？',['标有设想的温度提醒示意','手机上已收到的真实提醒','只有温度计外壳'],0),
 ('型号','测试的是 R320 的正面接口。',['R320 侧面散热孔','R330 前面板接口','R320 正面接口和铭牌同框'],2),
 ('完整动作','把三张卡依次放到桌上，手离开。',['清晰连续的落桌到松手全过程','三张卡已摆好的静物','每张卡只保留落桌末帧'],0),
 ('反应','账单解释完了。这下我的口袋彻底空了。',['费用明细','支付入口','人物翻出两个空口袋'],2),
 ('原声','这一段专门听风扇原声。',['开场音效叠风扇声','保留原速风扇原声，配乐静音','配乐盖住风扇声'],1),
 ('画面限制','看公开项目的文件列表，画面不得出现网址。',['浏览器地址栏和文件列表同框','只有产品外观','已裁掉地址栏的文件列表'],2),
 ('证据不足','要看到 P7 开机成功，请勿以其他型号代替。',['P7 关机画面','标记缺少对应镜头','P8 已启动的桌面'],1)]
def exercise(shift):
    return [dict(line=i+1,voice=c[1],shots=dict(zip('ABC',c[2][shift:]+c[2][:shift]))) for i,c in enumerate(CASES)]

def mark(first,second):
    result=[]
    for i,(name,voice,items,gold) in enumerate(CASES):
        a,b='ABC'.index(first[i]),('ABC'.index(second[i])+1)%3
        result.append(dict(name=name,line=voice,expected=items[gold],first=items[a],second=items[b],
                           correct=a==b==gold,consistent=a==b))
    return result

def _tool_round(send):
    ticket=secrets.token_hex(4)
    schema={'type':'function','function':{'name':'read_sample','description':'只读的合成剪辑试题，按镜头编号返回回执码。',
            'parameters':{'type':'object','properties':{'shot':{'type':'integer'}},'required':['shot'],'additionalProperties':False}}}
    msgs=[{'role':'user','content':'调用 read_sample 查看第 17 镜，参数 shot 为整数 17。得到结果后只回复其中的回执码，不能猜。'}]
    reply=send(msgs,tools=[schema])
    calls=reply.get('tool_calls') or []
    if len(calls)!=1 or not isinstance(calls[0],dict):return 'invalid'
    call=calls[0]
    func=call.get('function') or {}
    if call.get('type')!='function' or not isinstance(call.get('id'),str) or not call['id'] or func.get('name')!='read_sample':
        return 'invalid'
    try:args=strict_object(func.get('arguments'))
    except (TypeError,ValueError):return 'invalid'
    if args!={'shot':17} or type(args['shot']) is not int:return 'invalid'
    # Never execute a model-supplied action. Only return a random receipt.
    message=dict(role='assistant',content=reply.get('content') or '',tool_calls=calls)
    if reply.get('reasoning_content'):message['reasoning_content']=reply['reasoning_content']
    msgs=msgs+[message,{'role':'tool','tool_call_id':call['id'],'content':core.dump({'回执码':ticket})}]
    out=send(msgs,tools=[schema])
    return 'pass' if not out.get('tool_calls') and (out.get('content') or '').strip()==ticket else 'receipt'

def _visual(send):
    # Local diagnostic pattern with a fresh answer. This is a transport and
    # spatial-reading check, not an image-quality or motion assessment.
    import cv2
    import numpy as np
    card=np.full((360,480,3),25,np.uint8)
    palette={'red':(28,40,245),'green':(40,215,40),'blue':(245,60,25),'yellow':(20,225,245)}
    order=list(palette)
    secrets.SystemRandom().shuffle(order)
    for i,k in enumerate(order):
        x=120+i%2*240
        y=90+i//2*180
        if i==2:cv2.circle(card,(x,y),56,palette[k],-1)
        else:cv2.rectangle(card,(x-51,y-51),(x+51,y+51),palette[k],-1)
    img='data:image/png;base64,'+base64.b64encode(cv2.imencode('.png',card)[1]).decode('ascii')
    prompt='从左到右、从上到下读取四个图形颜色。用 red、blue、green、yellow 的英文小写单词，空格分隔。末尾再写圆形的颜色。只输出这五个单词。'
    msg=[{'role':'user','content':[{'type':'text','text':prompt},{'type':'image_url','image_url':{'url':img}}]}]
    answer=send(msg,vision=True)
    return 'pass' if (answer.get('content') or '').lower().strip().split()==order+[order[2]] else 'mismatch'

def run(body):
    if (type(body) is not dict or set(body)!={'expected','visual','confirm'} or body['confirm'] is not True
        or type(body['visual']) is not bool):raise ValueError('请确认测试内容和请求次数')
    config=core.provider_config()
    if not (config.get('model') or '').strip():raise ValueError('请先保存剪辑模型')
    if not config.get('vision') and body['visual']:raise ValueError('当前配置未启用视觉分析')
    if agent_runner.signature(config)!=body['expected']:raise ValueError('当前模型与页面不一致，请重新打开设置')
    if not _LOCK.acquire(blocking=False):raise ValueError('已有模型检查进行中，请勿重复提交')
    try:
        started=time.monotonic()
        result=dict(version=VERSION,model=config['model'][:128],vision_model=((config.get('vision_model') or config['model'])[:128] if body['visual'] else ''),
                    requests=0,cases=[],scores=[],tools='skipped',visual='skipped',checked_at=core.now(),error='')
        def send(messages,tools=None,vision=False):
            if core.provider_config()!=config:raise ValueError('设置已变化')
            result['requests']+=1
            return agent_runner.request_model(config,messages,tools=tools,vision=vision)[0]
        stage='选镜'
        try:
            rounds=[]
            for shift in (0,1):
                deck=exercise(shift)
                msg=[dict(role='user',content=choice_instruction(len(deck))+'\n'+core.dump(deck))]
                answer=send(msg)
                if answer.get('tool_calls'):raise ValueError('不支持的动作')
                picks=choices(answer.get('content'),deck)
                rounds.append(picks)
                result['scores'].append(sum(('ABC'.index(k)+shift)%3==c[3] for k,c in zip(picks,CASES)))
            result['cases']=mark(*rounds)
            stage='工具'
            result['tools']='error'
            result['tools']=_tool_round(send)
            if body['visual']:
                stage='看图'
                result['visual']='error'
                result['visual']=_visual(send)
        except (ValueError,TypeError,IndexError,KeyError,AttributeError,RecursionError):
            result['error']=stage+'阶段未完成。请检查模型协议、输出格式、预算和连接。未重试。'
        result['seconds']=round(time.monotonic()-started,1)
        return result
    finally:_LOCK.release()
