import base64,io,json
import pytest
from PIL import Image,ImageDraw
from backend import core,agent_api,agent_runner as ar,frame_comparison as fc
from test_storyboard import project

def test_crop_extracts_original_detail_not_whole_frame_resize(project):
    a=project['assets'][0];im=Image.new('RGB',(2000,1000),'blue')
    ImageDraw.Draw(im).rectangle((500,250,1499,749),fill='red');im.save(a['path'])
    args={'project_id':project['id'],'asset_id':'a','seconds':0,'crop':[.25,.25,.5,.5]}
    before=core.get_project(project['id']);value=agent_api.execute('inspect_frame',args,None)
    got=Image.open(io.BytesIO(base64.b64decode(value['frame']['data'])))
    assert got.size==(1280,640)
    assert got.getpixel((100,100))[0]>230 and got.getpixel((100,100))[2]<20
    assert value['crop']==args['crop'] and core.get_project(project['id'])==before
    args['question']='检查产品开孔'
    content=json.loads(ar.frame_messages(project,args,value,value['frame'])[1]['content'][0]['text'])
    assert content['crop']==args['crop'] and content['观察焦点（数据）']=='检查产品开孔'

@pytest.mark.parametrize('crop',[[0,0,0,.5],[.8,0,.3,.3],[0,.9,.1,.2],[-.1,0,.1,.1],[0,0,.001,.2],[True,0,.2,.2],[0,0,float('nan'),.2],[0,0,.5]])
def test_invalid_crop_cannot_silently_extract_a_different_region(project,crop):
    with pytest.raises(ValueError):
        agent_api.execute('inspect_frame',{'project_id':project['id'],'asset_id':'a','seconds':0,'crop':crop},None)

def test_comparison_can_zoom_same_source_different_region(project):
    args={'project_id':project['id'],'asset_id':'a','seconds':0,'comparison_frames':[{'asset_id':'a','seconds':0,'crop':[.1,.1,.5,.5]}]}
    v=agent_api.execute('inspect_frame',args,None)
    assert v['comparison_frames'][0]['crop']==[.1,.1,.5,.5]
    text=ar.frame_messages(project,args,v,v['frame'])[1]['content'][2]['text']
    assert json.loads(text)['crop']==[.1,.1,.5,.5]

def test_crop_cannot_be_counted_as_export_full_frame_evidence(project):
    project['exports']=[{'id':'out','path':project['assets'][0]['path'],'kind':'image'}];core.save_project(project)
    with pytest.raises(ValueError,match='原始'):
        agent_api.execute('inspect_frame',{'project_id':project['id'],'export_id':'out','seconds':0,'crop':[.1,.1,.5,.5]},None)
