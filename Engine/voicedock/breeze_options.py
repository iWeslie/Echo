"""Validated, persisted Breeze controls; importing this module never loads MLX."""
import math
import re
from .tts import speech_text

MODEL_ID = 'tts-breeze'
REPO = 'mlx-community/Breeze-TTS-2-mlx-8bit'
REVISION = 'c6e4a2ff6ab9afba68b7853de802273ffe23fb49'
ACTIVATION_POLICY = 'native-acoustic-dtype-v2'
EMOTIONS = {
    'reference': '',
    'natural': '自然、口语化地表达，停顿顺畅，避免播报腔。',
    'happy': '开心、轻快地说，保留自然的重音与停顿。',
    'sad': '低落、克制地说，语气柔和，不夸张表演。',
    'serious': '认真、清晰地说，语气坚定。',
    'angry': '带着生气的情绪说，重音鲜明，不要尖叫。',
    'gentle': '温柔、亲切地说，语气放松。',
    'excited': '兴奋、有活力地说，语气有起伏。',
    'whisper': '用轻柔的耳语表达。',
    'custom': '',
}
DEFAULTS = dict(mode='direction', emotion='reference', instruction='',
                voice_description='清晰、自然的普通话，语气亲切。', language='auto',
                cfg_scale=2.0, temperature=.9, top_p=1., top_k=50,
                repetition_penalty=1., seed=42, chunk_ms=160,
                max_audio_seconds=60, use_adapter=True)
# Native Chinese sound actions documented for Breeze-TTS-2 (docs.breezeblue.ai audio tags);
# they pass through text() unchanged. Effect of each tag on the open weights is listened for, not assumed.
VOCAL_EVENTS = ('笑', '轻笑', '叹气', '吸气', '咳嗽', '清嗓子')
ENGLISH_EVENTS = re.compile(r'\((laugh|laughs|cough|coughs|clears throat|sigh|sighs)\)', re.I)


def validate(value=None):
    if value is None:
        return dict(DEFAULTS)
    if not isinstance(value, dict):
        raise ValueError('Breeze 声音设置须为对象')
    unknown = set(value) - set(DEFAULTS)
    if unknown:
        raise ValueError('未知的 Breeze 设置：' + ', '.join(sorted(unknown)))
    result = {**DEFAULTS, **value}
    for key, values in [('mode', ('clone', 'direction', 'design')),
                        ('emotion', EMOTIONS), ('language', ('auto', 'zh', 'en'))]:
        if not isinstance(result[key], str) or result[key] not in values:
            raise ValueError('无效的 Breeze ' + key)
    for key, limit in [('instruction', 1000), ('voice_description', 1000)]:
        if not isinstance(result[key], str) or len(result[key]) > limit:
            raise ValueError('声音描述须为最多 1000 字的文字')
        result[key] = result[key].strip()
    if result['mode'] == 'design' and not result['voice_description']:
        raise ValueError('请填写新声音的描述')
    for key, low, high, integer in [
        ('cfg_scale', 1, 5, False), ('temperature', 0, 1.5, False),
        ('top_p', 0, 1, False), ('top_k', 0, 200, True),
        ('repetition_penalty', 1, 2, False), ('seed', 0, 2147483647, True),
        ('chunk_ms', 80, 640, True), ('max_audio_seconds', 5, 120, True),
    ]:
        number = result[key]
        if (isinstance(number, bool) or not isinstance(number, (int, float))
                or not math.isfinite(number) or not low <= number <= high
                or (integer and int(number) != number)):
            raise ValueError(f'Breeze {key} 须在 {low}–{high} 之间')
        result[key] = int(number) if integer else float(number)
    if not isinstance(result['use_adapter'], bool):
        raise ValueError('微调开关须为布尔值')
    return result


def instruction(options):
    options = validate(options)
    if options['mode'] == 'clone':
        return ''
    parts = [options['voice_description']] if options['mode'] == 'design' else []
    parts += [EMOTIONS[options['emotion']], options['instruction']]
    if options['language'] == 'zh':
        parts.append('使用普通话，按原文保留英文词语。')
    elif options['language'] == 'en':
        parts.append('Speak naturally in English, preserving any Chinese words in the text.')
    if options['mode'] == 'direction' and any(parts):
        parts.insert(0, '保持参考录音中同一说话人的音色和身份。')
    return ' '.join(part for part in parts if part)


def text(value):
    # The Qwen readout normalizer treats parentheses as punctuation. Preserve
    # Breeze's documented vocal events without changing other parentheses.
    protected = []
    def keep(match):
        protected.append(match[0])
        return f'\ue000{len(protected)-1}\ue001'
    normalized = speech_text(ENGLISH_EVENTS.sub(keep, value))
    for index, event in enumerate(protected):
        normalized = normalized.replace(f'\ue000{index}\ue001', event)
    return normalized


def model_text(value):
    """Keep word-boundary pronunciation cues out of visible segment text."""
    from .prosody import spoken_word_cues
    return spoken_word_cues(text(value))
