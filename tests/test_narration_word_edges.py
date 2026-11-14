from backend.narration_checks import boundary_evidence

WORDS=[{'text':t,'start':s,'end':e} for t,s,e in [
    ('就',25.4,26.66),('拿',26.66,26.86),('就',26.86,27.26),('拿',27.26,27.4),
    ('漫',27.4,27.56),('步',27.56,27.72),('者',27.72,27.82),('这',27.82,27.94),
    ('一',27.94,28.08),('家',28.08,28.22),('来',28.22,28.36),('说',28.36,28.6)]]

def evidence(start=27.26,end=28.6,text='就拿漫步者这一家来说'):
    return boundary_evidence({'take_id':'take','source_start':start,'source_end':end,'text':text},[{'words':WORDS}])

def test_caption_cannot_hide_excluded_first_word_evidence():
    rows=evidence()
    assert rows[0]['first_words'][0]['text']=='拿'
    assert rows[1]['code']=='possible_missing_start_word' and rows[1]['excluded_word']['text']=='就'

def test_corrected_take_has_full_original_word_edges():
    rows=evidence(start=26.86)
    assert len(rows)==1 and rows[0]['first_words'][0]['text']=='就'

def test_end_word_exclusion_is_reported_without_inventing_audio():
    rows=evidence(start=26.86,end=28.36)
    assert rows[-1]['code']=='possible_missing_end_word' and rows[-1]['excluded_word']['text']=='说'

def test_different_caption_or_missing_word_timing_does_not_assert_omission():
    assert len(evidence(text='这是漫步者产品介绍'))==1
    assert boundary_evidence({'source_start':0,'source_end':1,'text':'测试'},[{'text':'测试'}])==[]
