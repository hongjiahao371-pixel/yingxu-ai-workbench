from backend.narration_checks import coverage


def test_long_asr_cue_does_not_hide_short_sentence_with_recognition_typo():
    row=coverage('剪片子 连续戴着它的时候',[{'text':'我平时坐在桌前办公剪片子连续带杂的时候呢','start':70.06,'end':73.26}])[0]
    assert row['status']=='text_not_matched' and not row['matches']
    candidate=row['candidates'][0]
    assert candidate['text_similarity']>.75 and 'matched_fragment' in candidate
    assert (candidate['start'],candidate['end'])==(70.06,73.26)
    assert '不是精确' in candidate['timing_scope']


def test_fragment_matching_cannot_join_across_unrelated_insertions_or_prove_missing():
    row=coverage('四款耳机全部支持主动降噪功能',[{'text':'四款耳机的外观很好看音质也不错佩戴舒适通话时支持降噪功能','start':1,'end':5}])[0]
    assert row['status']=='text_not_matched'
    assert all('matched_fragment' not in c for c in row['candidates'])
