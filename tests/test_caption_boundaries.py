import copy
import pytest
from backend import caption_rebuild as rebuild
from test_narration_repair import project,args
from backend import core


def check(tokens,texts,boundary):
    words=[{'text':t} for t in tokens]
    groups=[{'word_start':0,'word_end':boundary,'text':texts[0]},
            {'word_start':boundary,'word_end':len(words),'text':texts[1]}]
    return rebuild.check_boundaries(words,groups)


@pytest.mark.parametrize('tokens,texts,boundary,suggested',[
    (['咱们','就来','看看','不同','价位','的耳机'],['咱们就来看看','不同价位的耳机'],4,3),
    (['咱们','就来','看看','不同','价位','的耳机'],['咱们就来看看不同','价位的耳机'],3,4),
])
def test_exact_boundary_phrase_rejected_with_actionable_word_index(tokens,texts,boundary,suggested):
    with pytest.raises(ValueError,match=f'从{boundary}改为{suggested}'):
        check(tokens,texts,boundary)


@pytest.mark.parametrize('tokens,texts,boundary',[
    (['咱们','就来','看看','不同','价位','的耳机'],['咱们就来看看','不同价位的耳机'],3),
    (['那','LolliCilp','SE','声音','更好'],['那 LolliClip SE','声音更好'],3),
    (['咱们','就来','看看','不同','不同','价位'],['咱们就来看看','不同价位'],4),
    (['咱们','就来','看','不同','价位'],['咱们就来','看不同价位'],3),
    (['静态','办公室','完全','够用'],['静态办公时','完全够用'],2),
])
def test_valid_corrections_and_ambiguous_repeated_or_single_char_words_remain_allowed(tokens,texts,boundary):
    check(tokens,texts,boundary)


def test_invalid_boundary_does_not_mutate_project_or_audio(project):
    p=project;a=args(p);before=copy.deepcopy(p)
    # Actual words: 周围 / 轰鸣声 / 依然 / 进耳朵.
    a['groups']=[{'word_start':0,'word_end':3,'text':'周围轰鸣声'},
                 {'word_start':3,'word_end':4,'text':'依然进耳朵'}]
    for dry in (True,False):
        with pytest.raises(ValueError,match='断句与字音错位'):
            rebuild.rebuild(dict(a,dry_run=dry))
        assert core.get_project(p['id'])==before
