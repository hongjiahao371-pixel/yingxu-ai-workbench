import copy
from backend import narration_local_review as local


def test_merged_retakes_are_flagged_without_rewriting_evidence():
    caps=[{'words':[{'start':776.96,'end':778.26,'text':'保'},
                     {'start':778.26,'end':780.22,'text':'持'},
                     {'start':780.22,'end':780.36,'text':'相'}]}]
    before=copy.deepcopy(caps);rows=local.timing_candidates(caps)
    assert [r['text'] for r in rows]==['保','持'] and caps==before
    assert rows[1]['duration']==1.96


def test_timing_threshold_accounts_for_multichar_words_and_window():
    caps=[{'words':[{'start':1,'end':3,'text':'LolliClip'},
                     {'start':4,'end':5.4,'text':'SE'},
                     {'start':6,'end':8,'text':'保'},
                     {'start':9,'end':12,'text':'，'}]}]
    assert [r['text'] for r in local.timing_candidates(caps)]==['SE','保']
    assert [r['text'] for r in local.timing_candidates(caps,4,6)]==['SE']
    assert local.timing_candidates(caps,0,1)==[]


def test_summary_warns_about_conflicting_asr_without_changing_binding():
    report={'id':'x','project_id':'p','start':1,'end':5,'binding':{'fingerprint':'same'},
            'created':'now','scope':'read only','captions':[{'text':'保持','words':[
                {'start':1,'end':3,'text':'保'},{'start':3,'end':5,'text':'持'}]}]}
    before=copy.deepcopy(report);result=local.summary(report)
    assert result['binding']==report['binding'] and result['text']=='保持'
    assert len(result['word_timing_candidates'])==2 and '互不重叠' in result['timing_note']
    assert report==before
