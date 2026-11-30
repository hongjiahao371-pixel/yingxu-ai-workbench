"""Remember delivered read results across context compaction, not completed QA."""
import hashlib,json

READS={'project_read','narration_read','content_audit','diagnostic_read','workflow_read','storyboard_read','production_read','sound_read'}


def remember(run,call,result,step):
    function=call.get('function',{});tool=function.get('name')
    if tool not in READS or not isinstance(result,dict) or result.get('error'):return None
    try:args=json.loads(function.get('arguments','{}'))
    except (ValueError,TypeError):return None
    query={k:v for k,v in args.items() if k!='project_id'}
    key=hashlib.sha256(json.dumps([tool,query],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    digest=hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    rows=run.setdefault('read_receipts',{});prior=rows.get(key,{})
    repeated=prior.get('revision')==run['observed_revision'] and prior.get('digest')==digest
    count=prior.get('count',0)+1 if repeated else 1
    row={'tool':tool,'arguments':query,'revision':run['observed_revision'],'digest':digest,'count':count,'step':step,
         'summary':{k:result[k] for k in ('total','available','current','next_offset','scope') if k in result}}
    rows.pop(key,None);rows[key]=row
    while len(rows)>48:rows.pop(next(iter(rows)))
    if count<2:return None
    return {'same_result_count':count,'previous_step':prior['step'],'current_step':step,
        'note':'同一版本、同一查询与上次结果完全相同，没有新增证据。已有结果会保留到上下文整理之后；请处理已定位问题或转到尚未检查的范围，不要反复重新开始。同一结果已送达不代表审阅通过。'}


def snapshot(run,revision):
    rows=[{k:v for k,v in row.items() if k!='digest'} for row in run.get('read_receipts',{}).values() if row['revision']==revision]
    return {'items':rows[-16:],'scope':'实际已送入模型的读取回执；不是判断、修改或验收。step可用agent_history_read取完整原始结果。'}
