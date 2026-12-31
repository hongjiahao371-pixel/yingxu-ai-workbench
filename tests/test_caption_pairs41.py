import pytest
from yingxu_caption_pairs import pairs


def label(txt,f):
    return [f,f+20,'TL','tag',txt]


@pytest.mark.parametrize('prefix,first,last',[('样本','一','二'),('步骤','1','2'),('方案','A','B')])
def test_detect_ordinal_after_semantic_withdrawal(prefix,first,last):
    a,b=label(prefix+first+'｜坐着',0),label(prefix+last+'｜饮水',22)
    assert not pairs([a,b],[a,b])
    assert not pairs([b],[b])
    assert pairs([a,b],[b])[0]['frame']==22
    assert not pairs([a,b],[label('饮水',22)])
    assert not pairs([a,b],[label('样本二次复查',22)])
