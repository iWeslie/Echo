"""Engine text in the interface language, applied where it leaves the process.

Messages are written in Simplified Chinese where they are raised or assigned;
program logic and tests compare those strings. Only responses and events are
translated, from the catalog in ``assets/messages-en.json``. Text the engine
did not write (transcripts, names, paths, library errors) is returned as is.
"""

import copy
import functools
import json
import os
import re
from pathlib import Path

DEFAULT_LANGUAGE = 'zh-Hans'
LANGUAGES = (DEFAULT_LANGUAGE, 'en')
CATALOG_PATH = Path(__file__).with_name('assets') / 'messages-en.json'
_CJK = re.compile(r'[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]')
_PLACEHOLDER = re.compile(r'\{(\w+)(?::([^{}|]*)\|([^{}|]*))?\}')


def _normalize(value):
    value = str(value or '').strip().replace('_', '-').lower()
    return 'en' if value == 'en' or value.startswith('en-') else DEFAULT_LANGUAGE


_language = _normalize(os.environ.get('ECHO_LANGUAGE'))


def language():
    return _language


def set_language(value):
    """Switch the language in this process (tests); returns the previous one."""
    global _language
    previous, _language = _language, _normalize(value)
    return previous


@functools.lru_cache(maxsize=1)
def catalog():
    data = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
    patterns = [(re.compile(item['pattern'], re.S), item['template'],
                 frozenset(item.get('translate', ())), dict(item.get('lists', {})))
                for item in data['patterns']]
    return dict(data['exact']), patterns


def _render(template, values):
    def fill(match):
        value = values[match.group(1)]
        if match.group(2) is None:
            return value
        return match.group(2) if value == '1' else match.group(3)
    return _PLACEHOLDER.sub(fill, template)


def english(text, depth=0):
    """The English form of one engine message; unknown text is returned unchanged."""
    exact, patterns = catalog()
    found = exact.get(text)
    if found is not None:
        return found
    if depth > 3 or not _CJK.search(text):
        return text
    for pattern, template, translate, lists in patterns:
        match = pattern.fullmatch(text)
        if match is None:
            continue
        values = {key: value or '' for key, value in match.groupdict().items()}
        for key in translate:
            values[key] = english(values[key], depth + 1)
        for key, separator in lists.items():
            values[key] = ', '.join(english(part, depth + 1) for part in values[key].split(separator))
        return _render(template, values)
    return text


def localize(text):
    if _language == DEFAULT_LANGUAGE or not isinstance(text, str) or not text:
        return text
    return english(text)


def localized_texts(values):
    """A list of engine-written labels, such as a clip's quality issues."""
    if _language == DEFAULT_LANGUAGE or not isinstance(values, list):
        return values
    return [localize(value) for value in values]


def _checks(items):
    # Self-check rows are {name, status, detail}; evaluation rows carry the
    # spoken text and its transcript and are left alone.
    if not isinstance(items, list):
        return items
    return [dict(item, name=localize(item['name']), detail=localize(item['detail']))
            if isinstance(item, dict) and {'name', 'status', 'detail'} <= set(item) else item
            for item in items]


def localized_job(job):
    """A copy of a job for a client. The stored job keeps its Chinese text."""
    if _language == DEFAULT_LANGUAGE or not isinstance(job, dict):
        return job
    out = dict(job)
    if 'message' in out:
        out['message'] = localize(out['message'])
    if isinstance(out.get('log'), list):
        out['log'] = [localize(line) for line in out['log']]
    if isinstance(out.get('stage_timings'), list):
        out['stage_timings'] = [dict(item, label=localize(item['label']))
                                if isinstance(item, dict) and 'label' in item else item
                                for item in out['stage_timings']]
    if isinstance(out.get('failures'), list):
        out['failures'] = [dict(item, message=localize(item['message']))
                           if isinstance(item, dict) and 'message' in item else item
                           for item in out['failures']]
    if 'results' in out:
        out['results'] = _checks(out['results'])
    if isinstance(out.get('result'), dict) and 'checks' in out['result']:
        out['result'] = dict(out['result'], checks=_checks(out['result']['checks']))
    return out


def localized_models(items):
    """Model catalog entries with their display names translated."""
    if _language == DEFAULT_LANGUAGE:
        return items
    return [dict(item, name=localize(item['name'])) if isinstance(item, dict) and 'name' in item
            else copy.copy(item) for item in items]
