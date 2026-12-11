"""Long numbered listening review of the installed voice, without mutating it."""
import hashlib
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'Artifacts/qa/weslie2-long-v2'
ORIGINAL = (Path(__file__).resolve().parents[1]/'Build/TestData')
VOICE = 'voice_8aac2ca47ee940c0'
TEXTS = [
    '请先生成年度报告，再生成长期计划。',
    '接下来，请检查这句话的停顿和语气。',
    '等等，这个结果不对，我们再核对一遍！',
    '太好啦，这次终于成功了！',
    '别着急，我们先把事情说明白，再一步一步处理。',
    '昨天的任务已经完成，今天我们继续检查新的声音。',
    '构建十三。',
    '已解锁，现在可以继续了。',
    '你刚才说的那件事，后来到底怎么样了？',
    '我还以为你已经走了，没想到你一直在这里等我。',
    '如果现在出发，我们应该还能赶上最后一班车。',
    '先别急着下结论，把前后的记录都看清楚再说。',
    '真的没关系，这次没做好，我们下次再试就行。',
    '太好了，你终于回来了，大家都在等你的消息呢！',
    '等一下，你听见了吗，门外好像有人在说话。',
    '我知道这件事不容易，但我们已经比昨天进步很多了。',
    '请把桌上的那份文件拿过来，我想再确认一下日期。',
    '原来如此，难怪刚才的结果和我们预想的不太一样。',
    '这里应该先生成一份草稿，再根据反馈逐句修改。',
    '这条路虽然绕了一点，不过沿途的风景确实很好。',
    '你不用一次把所有事情做完，先把最重要的那一件处理好。',
    '说到这里，我突然想起一个问题，明天的会议改到几点了？',
    '如果还有不确定的地方，我们就停下来一起核对，不要勉强往下走。',
    '谢谢你耐心听到最后，希望这句话也能保持最初那个熟悉的声音。',
]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    os.environ.update(VOICEDOCK_DATA=str(OUT / 'data'),
                      HF_HOME=str(ORIGINAL / 'models/huggingface'),
                      HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0, str(ROOT / 'Engine'))
    import numpy as np
    import soundfile as sf
    import mlx.core as mx
    from voicedock import store
    from voicedock.models import models, EXECUTOR
    from voicedock.scheduling import SpeechPriority
    os.nice(10)

    source = ORIGINAL / 'voices' / VOICE
    bindings = {str(p.relative_to(source)): sha(p) for p in source.rglob('*') if p.is_file()}
    target = store.ROOT / 'voices' / VOICE
    shutil.copytree(source, target)
    voice = json.loads((target / 'voice.json').read_text())
    store.save_voice(voice)
    reference = voice['references'][0]
    adapter_sha = voice['fine_tune']['sha256']
    report = dict(voice_id=VOICE, adapter_sha256=adapter_sha, cases=[], cues=[],
                  quality_accepted=False, source_bindings=bindings,
                  scope='Current installed voice copied for offline streaming listening review; no retraining or voice changes',
                  previous_feedback=[dict(number=4, text='太好啦，这次终于成功了！', verdict='unlike_target'),
                                     dict(number=7, text='构建十三。已解锁，现在可以继续了。', verdict='slight_identity_drift')])

    def save():
        (OUT / 'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))

    def wait_for_dictation():
        # This only reads our own diagnostic stage, never the target editor.
        while True:
            try:
                status = json.loads((ORIGINAL / 'dictation-status.json').read_text())
                idle = status.get('stage') in {'idle', 'finished', 'cancelled', 'error'}
            except FileNotFoundError:
                idle = True
            if idle:
                return
            time.sleep(.25)

    def run():
        mx.set_wired_limit(1024 ** 3)
        models.active_tts = 'tts-quality'
        waves = []
        offset = 0
        try:
            for number, text in enumerate(TEXTS, 1):
                # No competing offline inference while the user holds Fn.
                wait_for_dictation()
                chunks, arrivals = [], []
                started = time.perf_counter()

                def output(audio, rate):
                    assert rate == 24000
                    arrivals.append(time.perf_counter() - started)
                    chunks.append(audio.copy())
                    wait_for_dictation()

                result = models.synthesize(text, target / reference['audio'], reference['text'], output, threading.Event())
                assert result['voice_adapter_voice_id'] == VOICE
                assert result['voice_adapter_sha256'] == adapter_sha
                wave = np.concatenate(chunks)
                assert len(chunks) > 1 and np.isfinite(wave).all() and len(wave) > 0
                filename = f'{number:02}-weslie2.wav'
                sf.write(OUT / filename, wave, 24000, subtype='PCM_16')
                row = dict(number=number, name=f'{number:02}-weslie2', text=text, audio=filename,
                           duration_s=len(wave) / 24000, wall_s=time.perf_counter() - started,
                           first_chunk_s=arrivals[0], chunks=len(chunks), synthesis=result)
                report['cases'].append(row)
                report['cues'].append(dict(number=number, start_s=offset / 24000,
                                           end_s=(offset + len(wave)) / 24000, text=text))
                waves.extend([wave, np.zeros(7200, dtype=np.float32)])
                offset += len(wave) + 7200
                save()
                print(json.dumps({k: row[k] for k in ['number', 'text', 'duration_s', 'wall_s', 'chunks']}, ensure_ascii=False), flush=True)
            audio = np.concatenate(waves)
            sf.write(OUT / 'weslie2-24-lines.wav', audio, 24000, subtype='PCM_16')
            report.update(duration_s=len(audio) / 24000, completed=True,
                          preview_audio=str(OUT / 'weslie2-24-lines.wav'),
                          source_unchanged=bindings == {str(p.relative_to(source)): sha(p) for p in source.rglob('*') if p.is_file()})
            assert report['source_unchanged']
            (OUT / 'numbered-transcript.txt').write_text('\n'.join(
                f"{c['number']:02}. [{c['start_s']:06.2f}s] {c['text']}" for c in report['cues']) + '\n')
        finally:
            for mid in list(models.loaded):
                models.unload(mid)
            save()

    EXECUTOR.submit(lambda: SpeechPriority(live_quality=0x11).run(run, ())).result()


if __name__ == '__main__':
    main()
