import copy
from backend import narration_coverage as coverage

def cue(text,a=0,b=1):return {'text':text,'start':a,'end':b}

def test_omitted_sentence_with_no_selected_take_is_visible():
    script='首先介绍耳机的佩戴结构\n液态硅胶包裹高弹钛弧的组合\n最后来看音质方面的表现'
    caps=[cue(script.splitlines()[0]),cue(script.splitlines()[2],1,2)]
    p={'script':script,'source_transcript':{'captions':[cue(x,i,i+1) for i,x in enumerate(script.splitlines())]},'captions':caps,
       'voice_compilation':{'mapping':[{'take_id':'a','start':0,'end':1,'source_start':0,'source_end':1},{'take_id':'b','start':1,'end':2,'source_start':2,'source_end':3}]}}
    before=copy.deepcopy(p);rows=coverage.candidates(p,{'transcript':caps})
    assert len(rows)==1 and rows[0]['script_text']==script.splitlines()[1]
    assert rows[0]['suggested_after_take_id']=='a' and rows[0]['suggested_before_take_id']=='b'
    assert p==before

def test_displayed_caption_does_not_prove_spoken_audio_exists():
    text='而且把APP里的杜比空间音效打开之后'
    p={'script':text,'source_transcript':{'captions':[cue(text)]},'captions':[cue(text)],'voice_compilation':{'mapping':[]}}
    rows=coverage.candidates(p,{'transcript':[cue('看电影或者看现场视频')]})
    assert len(rows)==1 and rows[0]['caption_without_matching_audio_candidate']

def test_similar_asr_and_unsupported_script_are_not_confident_omissions():
    text='四款耳机的发声单元尺寸都是12毫米'
    p={'script':text+'\n另外新增一段原始录音里不存在的宣传','source_transcript':{'captions':[cue(text)]},'captions':[], 'voice_compilation':{'mapping':[]}}
    assert coverage.candidates(p,{'transcript':[cue('四块耳机的发声单元尺寸都是12毫米')]})==[]
