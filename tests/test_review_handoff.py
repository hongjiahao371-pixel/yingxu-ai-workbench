import pytest
from backend import agent_v2,core,media,picture_check
from test_workbench import client, project


def test_review_can_be_read_without_scanning_and_survives_scan(project,monkeypatch):
    pid=project['id']
    project['exports']=[dict(id='e1',revision=0,path=project['assets'][0]['path'],start=5)]
    core.save_project(project)
    monkeypatch.setattr(media,'probe',lambda path:dict(duration=10,width=640,height=360,fps=30))
    url='/api/projects/'+pid+'/review-notes'
    book=client.get(url+'?source=export&id=e1').json()
    assert book['version']==0
    note=dict(id='r1',at=4,end=5,rect=[.2,.1,.5,.1],text='把上面的字去掉',category='字幕',status='repair')
    changes=dict(source='export',id='e1',fingerprint=book['fingerprint'],expected_version=0,
                 marks={'shake|1|1.6|1.23':'keep'},notes=[note])
    assert client.post(url,json=changes).json()['version']==1
    assert client.post(url,json=changes).status_code==400
    def query(**kw):
        return agent_v2.execute('export_verify',dict(project_id=pid,action='review_read',export_id='e1',**kw),None)
    assert query()['items']==[dict(note,manual=True)]
    core.write_json(picture_check._file(pid,'export','e1'),dict(source='export',export_revision=0,
        version=picture_check.VERSION,fingerprint=book['source_fingerprint'],
        candidates=[dict(kind='shake',start=1.0,peak=1.23,end=1.6,detail='核对机位')]))
    r=query(limit=1)
    assert r['total']==2 and not r['stale'] and r['timeline_offset']==5 and r['next_offset']==1
    assert r['items'][0]['status']=='keep' and query(offset=1)['items'][0]['at']==4
    with pytest.raises(ValueError):query(offset=-1)
    assert core.get_project(pid)==project
