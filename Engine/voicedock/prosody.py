"""Conservative spoken word cues and local macOS word-boundary protection.

This is not a general semantic parser. Content and punctuation stay intact;
ambiguous sequencing phrases receive a private word cue. Native word
ranges protect length cuts only, never decide pronunciation or rewrite words.
"""
import ctypes
import functools
import re
import sys


# Do not turn 张先生成功 / 先生成为 / 先生成绩 into a generation command.
# Admit only a clear sequencing context; leave unknown contexts untouched.
# “生成年度报告 / 长期计划 / 名单 / 人声” contains an object of 生成;
# the first object character alone must not be mistaken for 成年 / 成长 etc.
# Keep the title exclusions unless an explicit object disambiguates them.
GENERATION_OBJECT = r"(?:年度|年报|年份|长期|长篇|长文|长度|名单|名册|名称|名字|人声|人物|人像|人脸|人体)"
SEQUENCE = re.compile(
    r"(?P<lead>^|[\s，,。！？!?；;：:“‘「『]|"
    r"(?:请|我们|你们|他们|它们|需要|应该|必须|可以|能够|会|将|要|改为|然后|还是|现在|接着|随后))"
    rf"(?P<action>先生成)(?:(?={GENERATION_OBJECT})|(?![功为长名年人熟效就绩]))"
)
FOLLOWUP = re.compile(r"(?P<lead>[，,、]\s*)(?P<action>再生成)")
SHORT_ACTION = re.compile(r"^(?P<polite>请)?先生成(?P<ending>[。.!！]?)$")


def spoken_word_cues(text):
    # On a bare/emphatic command an ordinary word space worsened the model's
    # stress in real audio tests. U+2060 preserves the action as a continuous
    # word, without replacing a character or flattening ! into a full stop.
    if match := SHORT_ACTION.fullmatch(text):
        return (match['polite'] or '') + '先\u2060生成' + match['ending']
    # A normal space can make the model pronounce 先生 / 成 in this context.
    # A word joiner is invisible and keeps the spoken phrase flowing while
    # nudging the tokenizer away from the title-like 先生 reading.
    result, count = SEQUENCE.subn(lambda match: match['lead'] + '先\u2060生成', text)
    if count:
        # Both parallel actions need the cue. Cueing only the first action in
        # “先生成年度报告，再生成长期计划” still failed actual pronunciation.
        result = FOLLOWUP.sub(lambda match: match['lead'] + '再\u2060生成', result)
    return result


class _Range(ctypes.Structure):
    _fields_ = [('location', ctypes.c_long), ('length', ctypes.c_long)]


@functools.lru_cache(maxsize=1)
def _word_api():
    if sys.platform != 'darwin':
        return None
    try:
        api = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        pointer, index = ctypes.c_void_p, ctypes.c_long
        api.CFStringCreateWithBytes.argtypes = [pointer, ctypes.c_char_p, index,
                                               ctypes.c_uint32, ctypes.c_bool]
        api.CFStringCreateWithBytes.restype = pointer
        api.CFLocaleCreate.argtypes = [pointer, pointer]
        api.CFLocaleCreate.restype = pointer
        api.CFStringTokenizerCreate.argtypes = [pointer, pointer, _Range,
                                               ctypes.c_ulong, pointer]
        api.CFStringTokenizerCreate.restype = pointer
        api.CFStringTokenizerAdvanceToNextToken.argtypes = [pointer]
        api.CFStringTokenizerAdvanceToNextToken.restype = ctypes.c_ulong
        api.CFStringTokenizerGetCurrentTokenRange.argtypes = [pointer]
        api.CFStringTokenizerGetCurrentTokenRange.restype = _Range
        api.CFRelease.argtypes = [pointer]
        api.CFRelease.restype = None
        return api
    except (AttributeError, OSError):
        return None


def word_spans(text):
    """Return Python character ranges, releasing every per-call CF object.

    The locale is explicit: the desktop's English UI cannot select English
    word boundaries for Chinese speech. CF ranges use UTF-16, not Python's
    code-point offsets; non-BMP text must not shift a later cut into a word.
    """
    api = _word_api()
    if api is None:
        return []
    owned = []

    def string(value):
        encoded = value.encode('utf-8')
        result = api.CFStringCreateWithBytes(None, encoded, len(encoded), 0x08000100, False)
        if not result:
            raise ValueError('Unable to create a local tokenizer string')
        owned.append(result)
        return result

    try:
        value = string(text)
        locale = api.CFLocaleCreate(None, string('zh_Hans'))
        if not locale:
            return []
        owned.append(locale)
        positions, units = {0: 0}, 0
        for index, char in enumerate(text, 1):
            units += 2 if ord(char) > 0xffff else 1
            positions[units] = index
        tokenizer = api.CFStringTokenizerCreate(None, value, _Range(0, units), 0, locale)
        if not tokenizer:
            return []
        owned.append(tokenizer)
        result = []
        while api.CFStringTokenizerAdvanceToNextToken(tokenizer):
            span = api.CFStringTokenizerGetCurrentTokenRange(tokenizer)
            end = span.location + span.length
            if span.length > 0 and span.location in positions and end in positions:
                result.append((positions[span.location], positions[end]))
        return result
    except (UnicodeError, ValueError, OSError):
        return []
    finally:
        for value in reversed(owned):
            api.CFRelease(value)


def word_safe_cut(text, cut):
    if not 0 < cut < len(text):
        return cut
    # Bound CPU work and preserve enough right context for a crossing word.
    context = text[:min(len(text), cut + 64)]
    spans = word_spans(context) if re.search(r'[\u3400-\u9fff]', context) else []
    spans += [match.span('action') for match in SEQUENCE.finditer(context)]
    spans += [match.span('action') for match in FOLLOWUP.finditer(context)]
    spans += [match.span() for match in re.finditer(r'(?:先|再)\u2060生成', context)]
    # Union overlapping ranges; adjacent words still have a valid boundary.
    barriers = []
    for start, end in sorted(spans):
        if barriers and start < barriers[-1][1]:
            barriers[-1] = (barriers[-1][0], max(end, barriers[-1][1]))
        else:
            barriers.append((start, end))
    for start, end in barriers:
        if start < cut < end:
            return start if start else end
    return cut
