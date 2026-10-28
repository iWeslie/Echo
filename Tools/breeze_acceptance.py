"""Silent local Breeze integration acceptance: exports WAVs, never plays them.

Reuses a reviewed reference and the selected voice-bound Breeze adapter. Reports
real packet timing, cancellation recovery, determinism and ASR content checks.
It does not edit settings, labels, source media or reference recordings.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', USE_TORCH='0')


def run(args):
    import numpy as np
    import soundfile as sf
    import mlx.core as mx
    from scipy.signal import resample_poly
    from voicedock import store
    from voicedock.models import models
    from voicedock.breeze_stream import BreezeTokenizer
    from voicedock.breeze_options import REVISION
    from voicedock.memory_usage import process_memory, available_memory_mb, system_memory_pressure_level
    from huggingface_hub import snapshot_download
    from voicedock.downloads import manifest
    from transformers import PreTrainedTokenizerFast
    args.output.mkdir(parents=True, exist_ok=False)
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT/'voices'/voice['id']/ref['audio']
    digest = hashlib.sha256(reference.read_bytes()).hexdigest()
    path = snapshot_download('mlx-community/Breeze-TTS-2-mlx-8bit', revision=REVISION,
                             local_files_only=True, allow_patterns=list(manifest('tts-breeze')['files']))
    native, lightweight = PreTrainedTokenizerFast.from_pretrained(path), BreezeTokenizer(path)
    texts = ['[S0]现在先生成草稿，再继续修改。', '[S0]<ins_bos>温柔地说。<ins_eos>[笑] 太好了！',
             '[S0](sigh) Please review VoiceDock 2.0.', '[S0]中文 English 混合 2026。']
    parity = all(native(text, add_special_tokens=True)['input_ids'] == lightweight(text)['input_ids'] for text in texts)
    if not parity:
        raise ValueError('轻量分词器与上游不一致')
    del native, lightweight
    models.active_tts = 'tts-breeze'
    target = '现在先生成草稿，再继续修改。'
    report = dict(voice_id=voice['id'], reference_sha256=digest, tokenizer_parity=parity,
                  revision=REVISION, playback='none; WAV export only', cases=[])
    def save():
        report['reference_unchanged'] = hashlib.sha256(reference.read_bytes()).hexdigest() == digest
        (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    options = dict(mode='clone', max_audio_seconds=20)
    start = time.perf_counter()
    report['preparation'] = models.prepare_tts(reference, ref['text'], (target,), options=options)
    report['cold_preparation_seconds'] = time.perf_counter()-start
    cases = [('clone', target, options, 1., 0),
             ('clone-repeat', target, options, 1., 0),
             ('cancel', '现在测试停止播放，然后继续工作。', options, 1., 3),
             ('after-cancel', target, options, 1., 0),
             ('gentle', '别着急，我们一步一步来。', dict(mode='direction', emotion='gentle', max_audio_seconds=20), 1., 0),
             ('events', '[叹气] 请再等一下。[笑] 太好了！', dict(mode='direction', emotion='natural', max_audio_seconds=20), 1., 0),
             ('design', 'Hello, welcome to VoiceDock.', dict(mode='design', voice_description='A calm and clear adult voice.', max_audio_seconds=20), 1., 0)]
    arrays = []
    for name, text, control, speed, stop_after in cases:
        prepared = models.prepare_tts(reference, ref['text'], (text,), options=control)
        chunks, arrivals = [], []
        cancelled = threading.Event()
        start = time.perf_counter()
        def output(wave, rate):
            assert rate == 24000 and np.isfinite(wave).all()
            chunks.append(wave.copy())
            arrivals.append((time.perf_counter()-start)*1000)
            if stop_after and len(chunks) >= stop_after:
                cancelled.set()
        meta = models.synthesize(text, reference, ref['text'], output, cancelled, speed, control)
        elapsed = time.perf_counter()-start
        wave = np.concatenate(chunks)
        assert wave.size and np.max(np.abs(wave)) > 1e-4
        sf.write(args.output/(name+'.wav'), wave, 24000, subtype='PCM_16')
        arrays.append(wave)
        row = dict(name=name, text=text, controls=control, preparation=prepared, first_packet_ms=arrivals[0],
            seconds=len(wave)/24000, elapsed_seconds=elapsed, rtf=elapsed/(len(wave)/24000),
            max_packet_interval_ms=max(np.diff(arrivals), default=0),
            pcm_sha256=hashlib.sha256(wave.tobytes()).hexdigest(), synthesis=meta,
            memory=process_memory(os.getpid()), mlx_peak_mb=mx.get_peak_memory()/1048576,
            available_mb=available_memory_mb(), pressure=system_memory_pressure_level())
        report['cases'].append(row)
        save()
        print(json.dumps({key:row[key] for key in ('name', 'seconds', 'first_packet_ms', 'rtf', 'mlx_peak_mb')}, ensure_ascii=False), flush=True)
    report['repeat_identical'] = np.array_equal(arrays[0], arrays[1])
    report['cancel_recovery_identical'] = np.array_equal(arrays[0], arrays[3])
    assert report['repeat_identical'] and report['cancel_recovery_identical']
    for mid in list(models.loaded):
        models.unload(mid)
    for row, wave in zip(report['cases'], arrays):
        if row['name'] != 'cancel':
            row['transcript'] = models.transcribe(resample_poly(wave, 2, 3).astype(np.float32))
            print(row['name'], row['transcript'], flush=True)
            save()
    for mid in list(models.loaded):
        models.unload(mid)
    report['scope'] = 'Local file/stream checks. Speaker identity and emotion strength still require human listening.'
    save()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    from voicedock.scheduling import SpeechPriority, SpeechResidency
    from voicedock.process_activity import ProcessActivity
    residency = SpeechResidency()
    residency.acquire(6144)
    try:
        with ProcessActivity():
            SpeechPriority(live_quality=0x19).run(run, (args,))
    finally:
        generation = residency.release()
        if generation is not None:
            residency.restore_if_idle(generation)
