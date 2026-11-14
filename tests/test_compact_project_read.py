from backend import core,agent_api

def read(p,**args):return agent_api.execute('project_read',{'project_id':p['id'],**args},None)

def test_large_raw_project_summary_never_expands_transcripts_or_draft():
    p=core.create_project('长项目')
    large=[{'text':'语音明细'*1000,'words':[{'text':'字','start':0,'end':1}]*500}]*100
    p.update(source_transcript={'captions':large,'duration':1000},
        narration_draft={'id':'draft','takes':large,'inserts':[],'warnings':large,'source_selections':large},
        voice_compilation={'id':'compiled','duration':1000,'mapping':large,'cut_reviews':large},
        script='文稿\n'*10000,storyboard={'assignments':large},versions=large)
    core.save_project(p);out=read(p)
    assert len(core.dump(out))<8000
    assert out['narration_draft']['take_count']==100 and out['voice_compilation']['id']=='compiled'
    assert out['counts']['versions']==100 and out['script_characters']==30000
    assert '语音明细' not in core.dump(out) and 'words' not in core.dump(out)
    assert core.get_project(p['id'])['source_transcript']['captions']==large

def test_scene_pages_have_lossless_cursor_and_bounded_size():
    p=core.create_project('镜头')
    p['scenes']=[{'id':str(i),'frames':90,'subtitle':'产品信息'*200,'note':'依据'*100} for i in range(60)]
    core.save_project(p);rows=[];offset=0
    while True:
        out=read(p,section='scenes',offset=offset,limit=100)
        assert len(core.dump(out))<14100
        assert out['items'];rows.extend(out['items'])
        offset=out['next_offset']
        if offset is None:break
    assert rows==p['scenes'] and len(rows)==60

def test_searchable_scene_index_preserves_actual_timeline_positions():
    p=core.create_project('镜头定位')
    p['scenes']=[{'id':f's{i}','frames':30*(i+1),'asset_id':'a','subtitle':'Q2' if i%2 else 'SE'} for i in range(5)]
    core.save_project(p)
    out=read(p,section='scene_overview',query='q2',limit=1)
    assert out['total']==2 and out['next_offset']==1
    first=out['items'][0];assert (first['index'],first['id'],first['start'],first['end'])==(1,'s1',1,3)
    second=read(p,section='scene_overview',query='Q2',offset=out['next_offset'],limit=1)['items'][0]
    assert (second['index'],second['start'],second['end'])==(3,6,10)
    assert read(p,section='scenes',offset=second['index'],limit=1)['items'][0]==p['scenes'][3]

def test_script_and_versions_remain_explicitly_retrievable():
    p=core.create_project('原文保留');p['script']='第一句\n\n第三句';p['versions']=[{'id':'v1','note':'旧版'}];core.save_project(p)
    assert read(p,section='script',offset=1,limit=2)['items']==[{'index':1,'text':''},{'index':2,'text':'第三句'}]
    assert read(p,section='versions')['items']==p['versions']

def test_scene_index_uses_current_caption_corrections_not_stale_storyboard():
    p=core.create_project('字幕更正')
    p['scenes']=[{'id':'s0','frames':60,'subtitle':'五感悬浮佩戴'},{'id':'s1','frames':60,'subtitle':'旧文字'}]
    p['captions']=[{'start':0,'end':2,'text':'无感悬浮佩戴'},{'start':2,'end':4,'text':'新的下一句'}];core.save_project(p)
    out=read(p,section='scene_overview',query='无感')
    assert out['total']==1 and out['items'][0]['text']=='无感悬浮佩戴'
    assert out['items'][0]['text_source']=='current_captions' and out['items'][0]['caption_indices']==[0]
    assert read(p,section='scene_overview',offset=1)['items'][0]['text']=='新的下一句'
    assert core.get_project(p['id'])['scenes'][0]['subtitle']=='五感悬浮佩戴'

def test_scene_current_caption_overlap_keeps_all_applicable_fragments():
    p=core.create_project('句间镜头')
    p['scenes']=[{'id':'s0','frames':30,'subtitle':'整句旧稿'},{'id':'s1','frames':90,'subtitle':'整句旧稿'}]
    p['captions']=[{'start':0,'end':2,'text':'前半句'},{'start':2,'end':3,'text':'后半句'}];core.save_project(p)
    items=read(p,section='scene_overview')['items']
    assert items[0]['caption_indices']==[0] and items[1]['caption_indices']==[0,1]
    assert items[1]['text']=='前半句 后半句'
