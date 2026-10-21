"""Conservative spoken word cues and local macOS word-boundary protection.

This is not a general semantic parser. Content and punctuation stay intact;
one ambiguous sequencing phrase receives an ordinary word space. Native word
ranges protect length cuts only, never decide pronunciation or rewrite words.
"""
import ctypes
import functools
import re
import sys


# Do not turn 张先生成功 / 先生成为 / 先生成绩 into a generation command.
# Admit only a clear sequencing context; leave unknown contexts untouched.
SEQUENCE = re.compile(
    r"(?P<lead>^|[\s，,。！？!?；;：:“‘「『]|"
    r"(?:请|我们|你们|他们|它们|需要|应该|必须|可以|能够|会|将|要|改为|然后|还是))"
    r"(?P<action>先生成)(?![功为长名年人熟效就绩])"
)


def spoken_word_cues(text):
    return SEQUENCE.sub(lambda match: match['lead'] + '先 生成', text)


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
