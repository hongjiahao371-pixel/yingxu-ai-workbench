"""Accumulate one SSE response; incomplete tool instructions never escape."""
import json,time

class ModelResponseError(ValueError):
    def __init__(self,message,usage=None):
        super().__init__(message)
        self.usage=usage if isinstance(usage,dict) else {}

def receive_sse(lines,progress=None,clock=time.monotonic,max_seconds=600):
    started=clock();last_progress=started;usage={};calls={};content=[];reasoning=[]
    finish=None;done=False;buffer=[];received=0;chunks=0
    def consume(raw):
        nonlocal finish,done,received,chunks,last_progress,usage
        if raw.strip()=='[DONE]':done=True;return
        try:value=json.loads(raw)
        except (ValueError,TypeError):raise ModelResponseError('模型流式数据损坏，未执行工具指令。',usage) from None
        if not isinstance(value,dict):raise ModelResponseError('模型流式数据格式无效。',usage)
        if isinstance(value.get('usage'),dict):usage=value['usage']
        if value.get('error'):raise ModelResponseError('模型流式错误：'+str(value['error'])[:500],usage)
        chunks+=1
        for choice in value.get('choices') or []:
            if choice.get('index',0)!=0:continue
            delta=choice.get('delta') or {}
            for field,target in (('content',content),('reasoning_content',reasoning)):
                text=delta.get(field)
                if text is not None:
                    if not isinstance(text,str):raise ModelResponseError('模型流式文字格式无效。',usage)
                    target.append(text);received+=len(text)
            for item in delta.get('tool_calls') or []:
                index=item.get('index',0)
                if type(index)!=int or not 0<=index<8:raise ModelResponseError('模型流式工具编号或数量无效。',usage)
                call=calls.setdefault(index,{'id':'','type':'function','function':{'name':'','arguments':''}})
                if item.get('id'):
                    if call['id'] and call['id']!=item['id']:raise ModelResponseError('模型流式工具编号发生变化。',usage)
                    call['id']=item['id']
                if item.get('type') not in (None,'function'):raise ModelResponseError('模型流式工具类型不支持。',usage)
                for field in ('name','arguments'):
                    text=(item.get('function') or {}).get(field)
                    if text is not None:
                        if not isinstance(text,str):raise ModelResponseError('模型流式工具参数格式无效。',usage)
                        call['function'][field]+=text;received+=len(text)
            if choice.get('finish_reason') is not None:finish=choice['finish_reason']
        if received>1000000:raise ModelResponseError('模型流式回复超过本机接收上限，未执行。',usage)
        now=clock()
        if progress and (chunks==1 or now-last_progress>=5):
            progress({'chunks':chunks,'received_chars':received,'elapsed_seconds':round(now-started,1)})
            last_progress=now
    try:
        for line in lines:
            if clock()-started>max_seconds:raise ModelResponseError('模型单次流式回复超过时限，未自动重试。',usage)
            if len(line)>1000000:raise ModelResponseError('模型流式事件过大，未执行。',usage)
            if line=='':
                if buffer:consume('\n'.join(buffer));buffer=[]
                if done:break
            elif line.startswith('data:'):buffer.append(line[5:].lstrip(' '))
        if buffer and not done:consume('\n'.join(buffer))
    except ModelResponseError:raise
    except Exception as exc:raise ModelResponseError('模型流式连接中断，可能已计费，未自动重试：'+str(exc)[:300],usage) from None
    if not done:raise ModelResponseError('模型流式回复缺少结束标记，未执行可能不完整的工具指令。',usage)
    if finish not in ('stop','tool_calls','length'):raise ModelResponseError('模型流式回复未正常完成：'+str(finish),usage)
    message={'content':''.join(content)}
    if reasoning:message['reasoning_content']=''.join(reasoning)
    if calls:
        ordered=[calls[k] for k in sorted(calls)]
        for call in ordered:
            if not call['id'] or not call['function']['name']:raise ModelResponseError('模型流式工具指令缺少编号或名称。',usage)
        message['tool_calls']=ordered
    if progress:progress({'chunks':chunks,'received_chars':received,'elapsed_seconds':round(clock()-started,1),'complete':True})
    return {'choices':[{'message':message,'finish_reason':finish}],'usage':usage}
