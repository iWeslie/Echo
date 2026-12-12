"""English for engine messages: chosen by ECHO_LANGUAGE, applied to responses only.

The source keeps its Chinese text (logic and the other tests compare it). The
completeness test at the end walks Engine/echo and fails when a message has no
English entry in echo/assets/messages-en.json.
"""
import ast
import itertools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import validate

from echo import diagnostics, localization, studio
from echo.models import CATALOG, INTERACTIVE, models
from echo.server import TOKEN, app

client = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})
ENGINE = Path(localization.__file__).parent
EVENT_SCHEMA = json.loads((Path(__file__).parents[2] / "Contracts/event.schema.json").read_text())
CJK = re.compile(r'[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]')


@pytest.fixture
def chinese():
    previous = localization.set_language('zh-Hans')
    yield
    localization.set_language(previous)


@pytest.fixture
def english():
    previous = localization.set_language('en')
    yield
    localization.set_language(previous)


@pytest.fixture
def job():
    """A stored job that uses every text field a client can see."""
    value = dict(
        id='job_localization', kind='series', state='error', progress=0.5, stage=2,
        message='部分视频未完成，请查看详情', created_at='2026-12-11T00:00:00+00:00',
        log=['S1 探测素材与字幕', '提取 3 条本地字幕用于核对', '第一集.mkv：复用已完成的画面字幕',
             '视频 2/3 失败：素材不存在', '已忽略质量不达标的参考声音：重叠说话、背景音乐偏高'],
        stage_timings=[dict(media_id='media_1', stage=1, label='探测素材与字幕', elapsed_s=0.5)],
        failures=[dict(media_id='media_2', message='素材不存在')],
        results=[dict(text='你好，今天我们一起完成一个新的计划。', transcript='你好', cer=0.1)],
    )
    studio.JOBS[value['id']] = value
    yield value
    studio.JOBS.pop(value['id'], None)


# Choosing the language

@pytest.mark.parametrize('value,expected', [
    (None, 'zh-Hans'), ('', 'zh-Hans'), ('zh-Hans', 'zh-Hans'), ('zh', 'zh-Hans'), ('fr', 'zh-Hans'),
    ('english', 'zh-Hans'), ('en', 'en'), ('EN', 'en'), ('en-US', 'en'), ('en_GB', 'en'),
])
def test_language_values(value, expected):
    previous = localization.set_language(value)
    try:
        assert localization.language() == expected
    finally:
        localization.set_language(previous)


@pytest.mark.parametrize('value,expected', [(None, 'zh-Hans'), ('en', 'en'), ('de', 'zh-Hans')])
def test_language_is_read_from_the_environment_at_startup(value, expected):
    environment = {key: item for key, item in os.environ.items() if key != 'ECHO_LANGUAGE'}
    if value is not None:
        environment['ECHO_LANGUAGE'] = value
    script = ('from echo import localization as l; '
              'print(l.language(), l.localize("处理中"), sep="|")')
    output = subprocess.run([sys.executable, '-c', script], cwd=ENGINE.parent, env=environment,
                            capture_output=True, text=True, check=True).stdout.strip()
    assert output == f"{expected}|{'Processing' if expected == 'en' else '处理中'}"


def test_catalog_is_inside_the_package_folder_that_the_app_copies():
    # Scripts/package.py copies Engine/echo whole, next to model-files.json.
    assert localization.CATALOG_PATH == ENGINE / 'assets' / 'messages-en.json'
    assert localization.CATALOG_PATH.is_file() and (ENGINE / 'model-files.json').is_file()


# Default language: nothing changes

def test_default_language_returns_the_same_objects(chinese, job):
    catalog = models.catalog()
    issues = ['重叠说话']
    assert localization.localize('无效内存档位') == '无效内存档位'
    assert localization.localized_job(job) is job
    assert localization.localized_models(catalog) is catalog
    assert localization.localized_texts(issues) is issues


def test_default_language_responses_are_unchanged(chinese, job):
    response = client.post('/v1/profile', json={'profile': 'nope'})
    assert response.status_code == 400
    assert response.json() == {'code': 'INVALID_REQUEST', 'message': '无效内存档位'}
    assert TestClient(app).get('/v1/health').json() == {'code': 'UNAUTHORIZED', 'message': '需要本地引擎凭据'}
    response = client.post('/v1/training/jobs', json={})
    assert response.status_code == 410
    assert response.json() == {'detail': '远程训练已移除；所有模型和音色在本机运行'}
    INTERACTIVE.set()
    try:
        response = client.post('/v1/diagnostics/check', json={})
    finally:
        INTERACTIVE.clear()
    assert response.status_code == 409 and response.json() == {'detail': '请先结束当前语音任务，再运行自检'}
    response = client.get('/v1/jobs/missing')
    assert response.status_code == 404 and response.json() == {'detail': 'Not Found'}
    assert client.get('/v1/jobs/' + job['id']).json() == json.loads(json.dumps(job))
    names = {item['id']: item['name'] for item in CATALOG}
    for path in ['/v1/models', '/v1/health', '/v1/diagnostics']:
        body = client.get(path).json()
        listed = body if isinstance(body, list) else body['models']
        assert {item['id']: item['name'] for item in listed} == names
    with client.websocket_connect('/v1/tts/stream') as ws:
        ws.send_json({'type': 'start', 'voice_id': 'does-not-exist'})
        event = ws.receive_json()
    validate(event, EVENT_SCHEMA)
    assert event['type'] == 'error' and event['message'] == '请先创建或导入音色'


# English through the real app

def test_english_value_error_is_a_400_with_the_same_shape(english):
    response = client.post('/v1/profile', json={'profile': 'nope'})
    assert response.status_code == 400
    assert response.json() == {'code': 'INVALID_REQUEST', 'message': 'The model preset isn’t valid.'}


def test_english_middleware_errors_keep_their_codes(english):
    response = TestClient(app).get('/v1/health')
    assert response.status_code == 401
    assert response.json() == {'code': 'UNAUTHORIZED', 'message': 'The speech engine’s credential is required.'}


def test_english_http_exception_keeps_status_and_detail_shape(english):
    INTERACTIVE.set()
    try:
        response = client.post('/v1/diagnostics/check', json={})
    finally:
        INTERACTIVE.clear()
    assert response.status_code == 409
    assert response.json() == {'detail': 'Finish the current speech task before running the self-check.'}
    response = client.post('/v1/training/preflight', json={})
    assert response.status_code == 410
    assert response.json() == {'detail': 'Remote training has been removed. All models and voices run on this Mac.'}
    response = client.get('/v1/jobs/missing')
    assert response.status_code == 404 and response.json() == {'detail': 'Not Found'}
    # Request validation is FastAPI's own text and structure, untouched.
    response = client.post('/v1/projects', json={})
    assert response.status_code == 422 and isinstance(response.json()['detail'], list)


def test_english_websocket_error_event(english):
    with client.websocket_connect('/v1/tts/stream') as ws:
        ws.send_json({'type': 'start', 'voice_id': 'does-not-exist'})
        event = ws.receive_json()
    validate(event, EVENT_SCHEMA)
    assert event['type'] == 'error' and event['code'] == 'ValueError' and event['retryable'] is False
    assert event['message'] == 'Create or import a voice first.'


def test_english_job_is_a_translated_copy_and_the_stored_job_keeps_chinese(english, job):
    stored = json.loads(json.dumps(job))
    body = client.get('/v1/jobs/' + job['id']).json()
    assert body['message'] == 'Some videos didn’t finish. See the details.'
    assert body['log'] == [
        'S1 Inspecting media and subtitles',
        'Extracted 3 embedded subtitles for verification',
        '第一集.mkv: reused the on-screen subtitles already read',
        'Video 2 of 3 failed: The media can’t be found.',
        'Ignored a target voice selection that isn’t clear enough: Overlapping speech, Background music too loud',
    ]
    assert body['stage_timings'] == [dict(stored['stage_timings'][0], label='Inspecting media and subtitles')]
    assert body['failures'] == [dict(media_id='media_2', message='The media can’t be found.')]
    # Spoken text and transcripts are the person's content, never translated.
    assert body['results'] == stored['results']
    assert {key: body[key] for key in ['id', 'kind', 'state', 'progress', 'stage', 'created_at']} == \
        {key: stored[key] for key in ['id', 'kind', 'state', 'progress', 'stage', 'created_at']}
    assert set(body) == set(stored)
    assert job == stored and studio.JOBS[job['id']] is job
    # Pausing answers with the job too, and logic still sees the stored text.
    paused = client.post(f"/v1/jobs/{job['id']}/pause", json={}).json()
    assert paused['message'] == 'Some videos didn’t finish. See the details.' and paused['cancel'] is True
    assert job['message'] == '部分视频未完成，请查看详情'


def test_english_self_check_results(english):
    jid = 'job_localization_check'
    studio.JOBS[jid] = dict(id=jid, kind='self-test', state='running', progress=0, message='准备中', stage=0, log=[])
    try:
        diagnostics.check(models, jid, load_models=False)
        stored = studio.JOBS[jid]
        assert stored['message'] == '自检完成' and stored['results'][0]['name'] == '本地引擎'
        body = client.get('/v1/jobs/' + jid).json()
    finally:
        studio.JOBS.pop(jid, None)
    assert body['state'] == 'done' and body['message'] == 'Self-check finished'
    assert body['results'][0] == dict(
        name='Speech Engine', status='passed',
        detail='The engine is running on this Mac, and every management request needs its own authorization.')
    assert [item['name'] for item in body['results'][1:4]] == ['Audio Processing Tool', 'Media Probe Tool', 'Opus Audio']
    assert body['result']['checks'] == body['results'] and len(body['results']) == 8
    assert [item['status'] for item in body['results']] == [item['status'] for item in stored['results']]
    for item in body['results']:
        assert not CJK.search(item['name'] + item['detail']), item


def test_english_model_catalog_changes_only_names(english):
    expected = {
        'separator': 'Mel-Band RoFormer · Vocal Separation',
        'aligner': 'Qwen3 · Word Alignment',
        'vad': 'Silero · Voice Activity Detection',
        'speaker': 'CAM++ · Voiceprint (Chinese and English)',
        'overlap': 'Pyannote · Overlapping Speech Detection',
        'asr-standard': 'Qwen3 ASR · 1.7B',
    }
    source = {item['id']: item for item in models.catalog()}
    for path in ['/v1/models', '/v1/health', '/v1/diagnostics']:
        body = client.get(path).json()
        listed = {item['id']: item for item in (body if isinstance(body, list) else body['models'])}
        assert list(listed) == [item['id'] for item in CATALOG]
        for mid, name in expected.items():
            assert listed[mid]['name'] == name
        for mid, item in listed.items():
            assert not CJK.search(item['name']), item['name']
            assert {**item, 'name': None} == {**json.loads(json.dumps(source[mid])), 'name': None}
    assert next(item for item in CATALOG if item['id'] == 'separator')['name'] == 'Mel-Band RoFormer · 人声分离'


def test_english_quality_issues_on_clips_and_review_queue(english):
    from echo import store
    project = client.post('/v1/projects', json={'name': '本地化 项目'}).json()
    assert project['name'] == '本地化 项目'
    with store.project_db(project['id']) as db:
        db.execute("INSERT INTO candidates(id,media_id,start_ms,end_ms,text,dur_s) VALUES(?,?,?,?,?,?)",
                   ('clip_l10n', 'media_l10n', 0, 1000, '时长不符', 1))
    queue = store.ROOT / 'projects' / project['id'] / 'review-queue.json'
    queue.write_text(json.dumps(dict(matched=True, clip_ids=['clip_l10n'],
                                     excluded={'clip_l10n': ['时长不符', '精细声纹不匹配']})))
    rows = client.get(f"/v1/projects/{project['id']}/candidates").json()
    assert rows[0]['quality_issues'] == ['Duration out of range', 'Voiceprint doesn’t match']
    # The clip's own text is content even when it equals an engine term.
    assert rows[0]['text'] == '时长不符'
    body = client.get(f"/v1/projects/{project['id']}/review-queue").json()
    assert body['excluded'] == {'clip_l10n': ['Duration out of range', 'Voiceprint doesn’t match']}
    assert json.loads(queue.read_text())['excluded'] == {'clip_l10n': ['时长不符', '精细声纹不匹配']}
    response = client.patch('/v1/clips/clip_l10n', json={'project_id': project['id'], 'status': 'accepted'})
    assert response.status_code == 400 and response.json()['message'] == \
        'This clip was left out by the quality check. Process it again or adjust the matching options first.'


# The translator itself

def test_patterns_carry_values_and_translate_engine_parts(english):
    localize = localization.localize
    assert localize('已下载 12.5 / 1900.0 MB') == 'Downloaded 12.5 of 1900.0 MB'
    assert localize('Breeze top_k 须在 0–200 之间') == 'Breeze top_k must be between 0 and 200.'
    assert localize('准备视频 1/4 · 提取波形音轨') == 'Preparing video 1 of 4 · Extracting audio for the waveform'
    assert localize('候选片段字幕 2/5 批 · a：b.mp4') == 'Candidate clip subtitles: batch 2 of 5 · a：b.mp4'
    assert localize('匹配与逐段核对完成 · 1 段可审核') == 'Matching and verification finished · 1 clip to verify'
    assert localize('匹配与逐段核对完成 · 12 段可审核') == 'Matching and verification finished · 12 clips to verify'
    assert localize('独立验证至少需要四组互不重叠的已审核内容，当前为 1 组') == \
        'Independent validation needs at least four groups of verified recordings that don’t overlap. There is 1 now.'
    assert localize('视频 1/2 失败：无法读取 3.5 秒处的视频帧') == \
        'Video 1 of 2 failed: The video frame at 3.5 seconds can’t be read.'
    assert localize('视频 1/2 失败：[Errno 2] No such file') == 'Video 1 of 2 failed: [Errno 2] No such file'
    assert localize('内存压力较高，训练已暂停并释放模型 (余量 3120 MiB，压力 2)') == \
        'Memory is under pressure, so training was paused and the model was unloaded (3120 MiB free, pressure level 2).'
    assert localize('2/3 个素材完成，请查看失败项并重试') == \
        '2 of 3 media items finished. Check the ones that failed and try again.'
    assert localize('3/3 个素材完成') == '3 of 3 media items finished'


def test_text_the_engine_did_not_write_is_returned_unchanged(english):
    for text in ['', 'Not Found', "KeyError('path')", '今天下午三点开会', '我的项目', '处理中。', ' 处理中',
                 '视频 一/二 完成', 'S1', '处理中\n处理中']:
        assert localization.localize(text) == text
    for value in [None, 3, ['处理中'], {'message': '处理中'}]:
        assert localization.localize(value) is value
    assert localization.localized_job(None) is None
    assert localization.localized_texts(None) is None


# The catalog as data

def _catalog_file():
    def unique(pairs):
        keys = [key for key, _ in pairs]
        assert len(keys) == len(set(keys)), sorted(key for key in set(keys) if keys.count(key) > 1)
        return dict(pairs)
    return json.loads(localization.CATALOG_PATH.read_text(encoding='utf-8'), object_pairs_hook=unique)


def test_catalog_entries_are_well_formed():
    data = _catalog_file()
    assert data['language'] == 'en' and data['exact'] and data['patterns']
    for source, target in data['exact'].items():
        assert CJK.search(source), source
        assert isinstance(target, str) and target.strip() == target and target, source
        assert not CJK.search(target), (source, target)
        assert '!' not in target and "'" not in target, (source, target)
    for item in data['patterns']:
        assert set(item) <= {'pattern', 'template', 'translate', 'lists'}, item
        assert item['pattern'].startswith('^') and item['pattern'].endswith('$'), item['pattern']
        compiled = re.compile(item['pattern'], re.S)
        groups = set(compiled.groupindex)
        assert compiled.groups == len(groups), item['pattern']  # named groups only
        template = item['template']
        assert not CJK.search(template) and '!' not in template and "'" not in template, template
        used = {match.group(1) for match in localization._PLACEHOLDER.finditer(template)}
        assert used and used <= groups, (item['pattern'], template)
        assert '{' not in localization._PLACEHOLDER.sub('', template) and '}' not in localization._PLACEHOLDER.sub('', template)
        assert set(item.get('translate', [])) <= used and set(item.get('lists', {})) <= used, item
        assert not set(item.get('translate', [])) & set(item.get('lists', {})), item


# Completeness: every Chinese message in the source has an English one

HOLE = '\x00'
# Modules that hold language data (word lists, punctuation, prompts for the
# models). There, only text in a message position needs English; everywhere
# else every Chinese literal does, wherever it sits.
DATA_MODULES = {
    'breeze_guard': 'character-range pattern for counting Chinese characters',
    'breeze_options': 'emotion and style sentences spoken to the Breeze model, vocal sound tags',
    'context_correction': 'prompt and heuristics for the correction model',
    'dictation_cleanup': 'filler-word and punctuation patterns',
    'llm': 'prompt for the cleanup model',
    'prosody': 'pronunciation rules for Chinese text',
    'sentence_pcm': 'sentence punctuation',
    'text': 'sentence punctuation and text normalization',
    'tts': 'numerals, punctuation, interjections and reading rules',
}
# Chinese literals outside those modules that are deliberately not translated.
NOT_TRANSLATED = {
    ('asr_acceleration', '。'): 'full stop token checked during ASR suffix replay',
    ('asr_acceleration', '？'): 'question mark token checked during ASR suffix replay',
    ('asr_acceleration', '！'): 'exclamation mark token checked during ASR suffix replay',
    ('evaluation', '你好，今天我们一起完成一个新的计划。'): 'evaluation sentence, spoken by the voice',
    ('evaluation', '声音留在这里，灵感可以去任何地方。'): 'evaluation sentence, spoken by the voice',
    ('evaluation', '请问下一班列车什么时候出发？'): 'evaluation sentence, spoken by the voice',
    ('evaluation', '太好了，我们终于完成了第一步！'): 'evaluation sentence, spoken by the voice',
    ('evaluation', '今天用 SwiftUI 写一个 macOS App。'): 'evaluation sentence, spoken by the voice',
    ('evaluation', '今天下午三点，我们会讨论 MLX 和 Claude 的接口。'): 'evaluation sentence, spoken by the voice',
    ('evaluation', '这是一段比较长的测试句子，用来检查连续生成时的清晰度，以及声音在句子结束时是否自然。'): 'evaluation sentence, spoken by the voice',
    ('server', '你的回答将被直接转成语音。用口语化的短句；先用一句不超过12个字的话直接回应；不要使用Markdown、列表、表情符号或代码块。'): 'default system prompt for the conversation model, a setting the person can edit',
    ('models', '\u3400'): 'character range used to pick the alignment language',
    ('models', '\u9fff'): 'character range used to pick the alignment language',
    ('video_matching', '、'): 'separator of the issue list; the whole line is translated by a pattern',
    ('store', '未命名项目'): 'default project name, stored as the project name (content) when a client sends none',
    ('studio', '新音色'): 'default voice name, stored as the voice name (content) when a client sends none',
}
MESSAGE_KEYWORDS = {'message', 'detail', 'name', 'label'}
MESSAGE_CALLS = {'stage', 'phase', 'add', 'notify', 'HTTPException', 'JSONResponse'}


def _variants(node):
    """Every string an expression can build, with HOLE where a value is inserted."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append([value.value])
            else:
                inner = [item for item in _variants(value.value) if item != HOLE]
                parts.append(inner or [HOLE])
        return [''.join(choice) for choice in itertools.product(*parts)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        joined = [left + right for left in _variants(node.left) for right in _variants(node.right)]
        return joined if any(item.strip(HOLE) for item in joined) else [HOLE]
    if isinstance(node, ast.IfExp):
        return _variants(node.body) + _variants(node.orelse)
    return [HOLE]


def _builds_text(parent, child):
    return (isinstance(parent, (ast.JoinedStr, ast.FormattedValue))
            or (isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Add))
            or (isinstance(parent, ast.IfExp) and child is not parent.test))


def _message_position(node, parents):
    """Whether an expression is raised, or handed to something that shows it."""
    child, current = node, parents.get(node)
    while current is not None:
        if isinstance(current, ast.Raise):
            return True
        if isinstance(current, ast.keyword) and current.arg in MESSAGE_KEYWORDS:
            return True
        if isinstance(current, ast.Assign) and child is current.value and any(
                isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                and target.slice.value == 'message' for target in current.targets):
            return True
        if isinstance(current, ast.Call):
            function = current.func
            if isinstance(function, ast.Name) and function.id in MESSAGE_CALLS:
                return True
            if (isinstance(function, ast.Attribute) and function.attr == 'append'
                    and isinstance(function.value, ast.Subscript)
                    and isinstance(function.value.slice, ast.Constant) and function.value.slice.value == 'log'):
                return True
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            return False
        child, current = current, parents.get(current)
    return False


def collect_messages(source, module):
    """(line, text) for each Chinese message a module can produce."""
    tree = ast.parse(source)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    docstrings = {node.body[0].value for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    units = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str) and CJK.search(node.value)):
            continue
        if node in docstrings:
            continue
        # The literal inside an inserted value is a message of its own (a term)...
        inner = node
        while inner in parents and _builds_text(parents[inner], inner) and not isinstance(parents[inner], ast.FormattedValue):
            inner = parents[inner]
        # ...and the whole expression around it is the message that is shown.
        outer = inner
        while outer in parents and _builds_text(parents[outer], outer):
            outer = parents[outer]
        for unit in {inner, outer}:
            units[id(unit)] = unit
    found = []
    for unit in units.values():
        if module in DATA_MODULES and not _message_position(unit, parents):
            continue
        for text in _variants(unit):
            if CJK.search(text) and (module, text) not in NOT_TRANSLATED:
                found.append((unit.lineno, text))
    return found


def _english_for(text):
    """The English of a collected message; None when it has none."""
    for fill in ['3', '3.5', 'x']:
        sample = text.replace(HOLE, fill)
        result = localization.english(sample)
        if result != sample and not CJK.search(result):
            return result
    return None


def test_collector_finds_each_kind_of_message():
    source = '''
"""文档字符串不算"""
LABELS = ['并列标签']
def work(job, n, items, failed):
    """文档"""
    job['message'] = '直接赋值'
    job.update(message=f'进度 {n + 1}/{len(items)}')
    job['log'].append('前缀：' + '、'.join(items))
    stage(1, '阶段名', work)
    previous = job.get('message', '默认')
    if job.get('message') == '比较': pass
    raise ValueError(f"{'甲' if n else '乙'} {n} 个" + ('，请重试' if failed else ''))
'''
    texts = {text for _, text in collect_messages(source, 'example')}
    assert texts == {'并列标签', '直接赋值', f'进度 {HOLE}/{HOLE}', f'前缀：{HOLE}', '、', '阶段名', '默认', '比较',
                     '甲', '乙', f'甲 {HOLE} 个', f'乙 {HOLE} 个', f'甲 {HOLE} 个，请重试', f'乙 {HOLE} 个，请重试'}
    # In a language-data module only message positions count.
    data = {text for _, text in collect_messages(source, 'tts')}
    assert data == texts - {'并列标签', '默认', '比较'}


def test_every_engine_message_has_english():
    missing, sources = [], set()
    for path in sorted(ENGINE.glob('*.py')):
        for line, text in collect_messages(path.read_text(encoding='utf-8'), path.stem):
            sources.add(text)
            if _english_for(text) is None:
                missing.append(f"{path.name}:{line}: {text.replace(HOLE, '{…}')}")
    assert len(sources) > 300  # the walk really reads the engine
    assert not missing, (
        'Add English for these messages to echo/assets/messages-en.json '
        '(or list them in NOT_TRANSLATED with a reason):\n' + '\n'.join(missing))


def test_allow_list_and_catalog_have_no_stale_entries():
    produced = {}
    for path in sorted(ENGINE.glob('*.py')):
        source = path.read_text(encoding='utf-8')
        produced[path.stem] = {node.value for node in ast.walk(ast.parse(source))
                               if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    for (module, text), reason in NOT_TRANSLATED.items():
        assert reason and text in produced.get(module, set()), (module, text)
        assert module not in DATA_MODULES, module
    assert set(DATA_MODULES) <= set(produced)
    collected = {text for path in sorted(ENGINE.glob('*.py'))
                 for _, text in collect_messages(path.read_text(encoding='utf-8'), path.stem)}
    stale = sorted(set(_catalog_file()['exact']) - collected)
    assert not stale, f'No engine code produces these entries any more; remove them: {stale}'
    samples = [text.replace(HOLE, fill) for text in collected if HOLE in text for fill in ['3', '3.5', 'x']]
    samples.append('S3 处理中')  # stage lines in a job log are built without a Chinese literal
    for pattern, template, _, _ in localization.catalog()[1]:
        assert any(pattern.fullmatch(sample) for sample in samples), f'No engine code produces {pattern.pattern}'
