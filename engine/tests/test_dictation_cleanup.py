import pytest
from voicedock.dictation_cleanup import clean_disfluencies, clean_snapshot

@pytest.mark.parametrize('raw,expected',[
    ('呃，我现在测试。','我现在测试。'),
    ('我的呃，嗯，啊，哦，这些东西可以优化。','我的这些东西可以优化。'),
    ('嗯，然后，然后把这个设置打开。','然后把这个设置打开。'),
    ('然后然后继续，呃，测试 classification 和 Siri Glass。','然后继续，测试 classification 和 Siri Glass。'),
    ('啊！好啊，这个配额，不能删除。','啊！好啊，这个配额，不能删除。'),
    ('嗯。','嗯。'),
    ('请保留“嗯，呃，啊，哦”这些原文。','请保留“嗯，呃，啊，哦”这些原文。'),
    ('代码是 `嗯，然后，然后`，呃，不要改。','代码是 `嗯，然后，然后`，不要改。'),
    ('我说“嗯，然后，然后还没说完','我说“嗯，然后，然后还没说完'),
    ('这个不能做，金额 15000，不是 5000。','这个不能做，金额 15000，不是 5000。'),
    ('哦，I use ChatGPT 6.1 Extra High。','I use ChatGPT 6.1 Extra High。'),
    ('Um, I use VoiceDock, uh, for work.','I use VoiceDock, for work.'),
    ("The literal is 'um, uh, 然后然后'.","The literal is 'um, uh, 然后然后'."),
])
def test_only_unnecessary_fillers_are_removed(raw,expected):
    assert clean_disfluencies(raw)==expected
    assert clean_disfluencies(expected)==expected

def test_stable_prefix_always_belongs_to_cleaned_snapshot():
    raw='呃，我现在说“嗯”这个词，然后，然后测试 Siri Glass。'
    for boundary in range(len(raw)+1):
        output,stable=clean_snapshot(raw,boundary)
        assert 0<=stable<=len(output)
        assert output[:stable]==clean_disfluencies(raw[:boundary])[:stable]
    assert clean_snapshot(raw,len(raw))[1]==len(clean_disfluencies(raw))
