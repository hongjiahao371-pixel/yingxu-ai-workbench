from backend import agent_runner as ar

def test_source_frame_is_an_observation_not_full_editing_instruction():
    p={'assets':[{'id':'a','name':'sample.mp4','log_profile':'dlog2'}]}
    messages=ar.frame_messages(p,{'asset_id':'a'},{'seconds':1.2},{'data':'test-image'})
    assert len(messages)==2 and '单帧观察器' in messages[0]['content']
    text=messages[1]['content'][0]['text']
    assert 'dlog2' in text and '未应用' in text and 'source' in text
    assert 'goal' not in text and 'instruction' not in text
    assert messages[1]['content'][1]['image_url']['url'].endswith('test-image')

def test_reference_and_export_describe_rendered_evidence():
    for args,marker in [({'reference':True},'参考片已编码画面'),({'export_id':'e'},'实际导出画面')]:
        text=ar.frame_messages({},args,{'seconds':2},{'data':'image'})[1]['content'][0]['text']
        assert marker in text and '未应用' not in text
