import pytest
from voicedock.dictation_cleanup import clean_disfluencies, clean_snapshot

@pytest.mark.parametrize('raw,expected',[
    ('呃，我现在测试。','我现在测试。'),
    ('呃我想，嗯，然后，然后测试 Siri Glass。','我想，然后测试 Siri Glass。'),
    ('呃呃嗯嗯我现在开始。','我现在开始。'),
    ('呃啊我需要这个，嗯我再确认一次。','我需要这个，我再确认一次。'),
    ('呃啊，呃嗯，哦，我想测试。','我想测试。'),
    ('我想呃把金额改成 15000，嗯不是 5000。','我想把金额改成 15000，不是 5000。'),
    ('嗯Hello，呃ChatGPT 6.1 Extra High。','Hello，ChatGPT 6.1 Extra High。'),
    ('我的呃，嗯，啊，哦，这些东西可以优化。','我的这些东西可以优化。'),
    ('嗯，然后，然后把这个设置打开。','然后把这个设置打开。'),
    ('然后然后继续，呃，测试 classification 和 Siri Glass。','然后继续，测试 classification 和 Siri Glass。'),
    ('啊！好啊，这个配额，不能删除。','啊！好啊，这个配额，不能删除。'),
    ('嗯哼。这个症状叫呃逆，额外的配额，啊Q正传。','嗯哼。这个症状叫呃逆，额外的配额，啊Q正传。'),
    ('啊原来是这样哦！','啊原来是这样哦！'),
    ('嗯。','嗯。'),
    ('请保留“嗯，呃，啊，哦”这些原文。','请保留“嗯，呃，啊，哦”这些原文。'),
    ('请保留“呃我想，嗯这个”原文。','请保留“呃我想，嗯这个”原文。'),
    ('呃，“Siri Glass”这个名字不要改。','“Siri Glass”这个名字不要改。'),
    ('呃“Siri Glass”是原名。','“Siri Glass”是原名。'),
    ('Um, "uh, Siri Glass" is literal.','"uh, Siri Glass" is literal.'),
    ('`嗯Hello` 和 https://example.com/嗯测试 原样保留。','`嗯Hello` 和 https://example.com/嗯测试 原样保留。'),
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

@pytest.mark.parametrize('raw',[
    '呃，我现在说“嗯”这个词，然后，然后测试 Siri Glass。',
    '呃我想，嗯，然后，然后测试 Siri Glass。',
    '嗯哼，这个症状叫呃逆。',
    '呃呃嗯嗯我现在开始，嗯Hello。',
])
def test_stable_prefix_always_belongs_to_cleaned_snapshot(raw):
    for boundary in range(len(raw)+1):
        output,stable=clean_snapshot(raw,boundary)
        assert 0<=stable<=len(output)
        assert output[:stable]==clean_disfluencies(raw[:boundary])[:stable]
    assert clean_snapshot(raw,len(raw))[1]==len(clean_disfluencies(raw))


def test_long_hesitation_does_not_rewrite_literals_or_truncate_content():
    # Also exercises failed matches on a long run, without a brittle time limit.
    hesitation='呃'*10000
    assert clean_disfluencies(hesitation)==hesitation
    assert clean_disfluencies(hesitation+'我的配额不是 5000。')=='我的配额不是 5000。'
    assert clean_disfluencies('“'+hesitation+'”')=='“'+hesitation+'”'
