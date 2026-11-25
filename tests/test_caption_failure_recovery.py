import copy,json
import pytest
from backend import core,agent_failure
from test_agent_runner import project,start,wait,response
from backend import agent_runner as ar


def test_wrong_merged_sentence_rejected_then_exact_row_repairs_without_retiming(project,monkeypatch):
    p=project;p['captions']=[{'start':0,'end':1,'text':'LolliCilp SE 和 Ultra'},
                            {'start':1,'end':2,'text':'采用深海鲸腔结构'}]
    core.save_project(p);before=copy.deepcopy(p);captured=[]
    def model(config,messages,tools,vision):
        n=len(captured);captured.append(copy.deepcopy(messages))
        if n==0:
            return response('captions_refine',dict(project_id=p['id'],expected_revision=0,reflow=False,dry_run=False,
                replacements=[dict(index=0,expected_text='LolliCilp SE 和 Ultra 采用深海鲸腔结构',text='错误整句')]),'bad'),{}
        if n==1:
            result=json.loads(messages[-1]['content'])
            assert '内容已变化' in result['error']
            assert core.get_project(p['id'])==before
            exact=result['recovery']['caption_rows'][0]
            assert exact['exists'] and exact['text']=='LolliCilp SE 和 Ultra'
            return response('captions_refine',dict(project_id=p['id'],expected_revision=result['recovery']['current_revision'],reflow=False,dry_run=False,
                replacements=[dict(index=exact['index'],expected_text=exact['text'],text=exact['text'].replace('LolliCilp','LolliClip'))]),'fixed'),{}
        return {'content':'只修正显示字幕，未改变声音。'},{}
    monkeypatch.setattr(ar,'request_model',model)
    run=wait(start(p,scope='full')['id']);after=core.get_project(p['id'])
    assert run['status']=='review' and run['requests']==3
    assert after['revision']==1 and after['captions'][0]['text']=='LolliClip SE 和 Ultra'
    assert after['captions'][1]==before['captions'][1]
    assert after['scenes']==before['scenes'] and after['narration']==before['narration']
    assert after['captions'][0]['start']==0 and after['captions'][0]['end']==1


def test_recovery_is_bounded_current_read_and_never_crosses_project(project):
    run={'scope':'full','project_id':project['id']}
    def call(**args):return {'function':{'name':'captions_refine','arguments':json.dumps(args)}}
    args={'project_id':project['id'],'expected_revision':100,'replacements':[{'index':i} for i in range(20)]}
    before=copy.deepcopy(project);result=agent_failure.caption_recovery(run,call(**args))
    assert len(result['caption_rows'])==8 and result['truncated']
    assert result['current_revision']==0 and result['caption_rows'][1]['exists'] is False
    assert agent_failure.caption_recovery(run,call(**{**args,'project_id':'other'})) is None
    assert agent_failure.caption_recovery({**run,'scope':'inspect'},call(**args)) is None
    assert agent_failure.caption_recovery(run,{'function':{'name':'captions_refine','arguments':'invalid'}}) is None
    assert core.get_project(project['id'])==before
