"""Fast, conservative disfluency cleanup. No model, network or extra audio."""
import re

# Quoted words, code, URLs and identifiers are literal content, not hesitations.
_LITERAL = re.compile(r'''```[\s\S]*?(?:```|$)|`[^`\n]*(?:`|$)|“[^”]*(?:”|$)|‘[^’]*(?:’|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|"[^"\n]*(?:"|$)|(?<![A-Za-z0-9])'[^'\n]*(?:'|$)|https?://\S+''')
_FILLER = re.compile(r'(?<![A-Za-z\u3400-\u9fff])(?:呃+|嗯+|唔+|额+|啊+|哦+|噢+)(?:[，,、。．…\s]+)(?=[\s\S])')
_HESITATION = re.compile(r'(?<![呃嗯唔])[呃嗯唔]+[啊哦噢]*[，,、。．…\s]+(?=[\s\S])')
# ASR does not always add a comma after hesitation. Do not broaden this to
# 啊/哦/额: they can be emphasis or part of names and words (啊Q、额外).
# 嗯哼 and 呃逆 also carry meaning and must survive without punctuation.
_JOINED_HESITATION = re.compile(r'(?<![A-Za-z呃嗯啊哦噢])[呃嗯]+[啊哦噢]*(?![呃嗯啊哦噢哼逆])(?=[A-Za-z\u3400-\u9fff\uFFFC])')
_REPEAT = re.compile(r'(然后|就是|所以|但是|这个|那个|我觉得)(?:[，,、\s]*\1)+')
_EN_FILLER = re.compile(r'(?<![A-Za-z])(?:um+|uh+|erm+)[,，…\s]+(?=[A-Za-z\u3400-\u9fff\uFFFC])',re.I)


def _clean(text, followed_by_literal=False):
    # A protected span is still following content, not the end of an utterance.
    # This marker is never emitted or sent to a model; none of the rules eat it.
    if followed_by_literal: text += '\uFFFC'
    text = _FILLER.sub('', text)
    text = _HESITATION.sub('', text)
    text = _JOINED_HESITATION.sub('', text)
    text = _REPEAT.sub(r'\1', text)
    text = _EN_FILLER.sub('',text)
    return text[:-1] if followed_by_literal else text


def clean_disfluencies(text):
    pieces, offset = [], 0
    for match in _LITERAL.finditer(text):
        pieces.extend([_clean(text[offset:match.start()], followed_by_literal=True), match[0]])
        offset = match.end()
    pieces.append(_clean(text[offset:]))
    result = ''.join(pieces)
    # An affirmative "嗯。" or expressive "啊！" is a whole utterance.
    # Do not turn a meaningful short answer into an empty transcription.
    return result if re.search(r'[A-Za-z0-9\u3400-\u9fff]', result) else text


def clean_snapshot(text, stable_length):
    output = clean_disfluencies(text)
    prefix = clean_disfluencies(text[:stable_length])
    common = 0
    for a, b in zip(prefix, output):
        if a != b: break
        common += 1
    return output, common
