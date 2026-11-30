import json
from backend import agent_read_receipts as reads,agent_api
import pytest


def call(name='project_read',**args):return {'function':{'name':name,'arguments':json.dumps(args)}}


def test_repeat_receipt_survives_context_but_not_revision_or_result_changes():
    r={'observed_revision':1};c=call(section='caption_overview',query='看中');v={'items':[],'total':0}
    assert reads.remember(r,c,v,0) is None
    receipt=reads.remember(r,c,v,1);assert receipt['same_result_count']==2 and receipt['previous_step']==0
    r=json.loads(json.dumps(r));snapshot=reads.snapshot(r,1)
    assert snapshot['items'][0]['summary']['total']==0 and '不是判断' in snapshot['scope']
    assert reads.remember(r,c,{'items':['new'],'total':1},2) is None
    r['observed_revision']=2
    assert not reads.snapshot(r,2)['items'] and reads.remember(r,c,v,3) is None


def test_write_failure_and_new_queries_are_not_repeat_reads():
    r={'observed_revision':1};v={'total':1}
    assert reads.remember(r,call('project_edit'),v,0) is None and not r.get('read_receipts')
    assert reads.remember(r,call(),{'error':'bad'},1) is None and not r.get('read_receipts')
    for i in range(60):assert reads.remember(r,call(offset=i),v,i) is None
    assert len(r['read_receipts'])==48 and len(reads.snapshot(r,1)['items'])==16


def test_array_error_reports_actual_limit_before_any_large_payload():
    item={'id':'i','status':'deferred','note':'PRIVATE'*100,'evidence':'PRIVATE'*100}
    with pytest.raises(ValueError) as e:
        agent_api.validate_arguments('diagnostic_update',{'project_id':'p','expected_revision':0,'expected_review_revision':0,'snapshot':'s','items':[item]*11})
    message=str(e.value)
    assert '最多 10 项，实际 11 项' in message and '拆成多批' in message and 'PRIVATE' not in message and len(message)<200
