"""Actual local TTS streaming/identity acceptance; no voice or timeline writes.

Supply a UTF-8 text file and an existing local voice. All audio packets are
measured before the secondary speaker/content checks. A 200ms target failure
is recorded as failure, never hidden by pre-generated output or file playback.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'engine'))
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--model', default='tts-quality', choices=['tts-quality', 'tts-standard', 'tts-light'])
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--transcribe', action='store_true')
    parser.add_argument('--prepare', action='store_true', help='Record cold preparation separately, then test the ready service')
    parser.add_argument('--prepare-text', action='store_true', help='Also plan the already-known text; no target audio is pre-generated')
    args = parser.parse_args()
    if args.prepare_text and not args.prepare:
        parser.error('--prepare-text requires --prepare so its cost is recorded')
    import numpy as np
    import soundfile as sf
    import mlx.core as mx
    from scipy.signal import resample_poly
    from voicedock import store
    from voicedock.models import models
    from voicedock.tts import SpeechSplitter
    from voicedock.scheduling import SpeechPriority
    from voicedock.process_activity import ProcessActivity
    from voicedock.analysis import embedding
    voice = store.voice(args.voice_id)
    ref = voice['references'][0]
    reference = store.ROOT/'voices'/voice['id']/ref['audio']
    digest = hashlib.sha256(reference.read_bytes()).hexdigest()
    phrases = SpeechSplitter().feed(args.text_file.read_text(), final=True)
    args.output.mkdir(parents=True, exist_ok=False)
    mx.set_cache_limit(256*1048576)
    models.active_tts = args.model
    report = dict(model=args.model, reference_sha256=digest, first_packet_ms=80, later_packets_max_ms=240, cases=[],
                  latency_target_ms=200, scope='Real local PCM emission; speaker output separately tested natively')
    if args.prepare:
        with ProcessActivity():
            report['preparation'] = SpeechPriority().run(models.prepare_tts, (reference, ref['text'], phrases if args.prepare_text else ()))
        report['scope'] += '; preparation time is separate and is not claimed as a sub-200ms cold start'
        report['known_text_planned'] = args.prepare_text
    virtual_end = None
    origin = time.monotonic()
    all_audio = []
    for index, text in enumerate(phrases):
        chunks, packets, gaps = [], [], []
        start = time.monotonic()
        def output(wave, rate):
            nonlocal virtual_end
            now = time.monotonic()
            assert rate == 24000 and wave.ndim == 1 and np.isfinite(wave).all()
            packets.append(dict(arrived_ms=(now-origin)*1000, samples=len(wave)))
            if virtual_end is not None:
                gaps.append(max(0, now-virtual_end)*1000)
            virtual_end = max(virtual_end or now, now)+len(wave)/rate
            chunks.append(wave.copy())
        with ProcessActivity():
            metadata = SpeechPriority().run(models.synthesize, (text, reference, ref['text'], output, threading.Event()))
        audio = np.concatenate(chunks)
        all_audio.append(audio)
        sf.write(args.output/f'{index+1:02}.wav', audio, 24000)
        loud = np.flatnonzero(np.abs(audio) >= .003)
        report['cases'].append(dict(index=index+1, text=text, first_ms=packets[0]['arrived_ms']-(start-origin)*1000,
            elapsed_s=time.monotonic()-start, seconds=len(audio)/24000, max_supply_gap_ms=max(gaps, default=0),
            leading_quiet_ms=float(loud[0]/24) if len(loud) else None, packets=packets, synthesis=metadata))
        (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print('streamed', index+1, 'first_ms', round(report['cases'][-1]['first_ms']), flush=True)
    # Repetition and cancellation must not pollute cached reference decoder/KV.
    expected = all_audio[0]
    check = []
    repeated = SpeechPriority().run(models.synthesize, (phrases[0], reference, ref['text'], lambda a,s: check.append(a.copy()), threading.Event()))
    report['exact_repeat'] = np.array_equal(expected, np.concatenate(check))
    report['repeat_codes_identical'] = report['cases'][0]['synthesis']['codes_sha256'] == repeated['codes_sha256']
    report['repeat_max_sample_error'] = float(np.max(np.abs(expected-np.concatenate(check))))
    cancelled = threading.Event()
    SpeechPriority().run(models.synthesize, (phrases[0], reference, ref['text'], lambda a,s: cancelled.set(), cancelled))
    check.clear()
    repeated = SpeechPriority().run(models.synthesize, (phrases[0], reference, ref['text'], lambda a,s: check.append(a.copy()), threading.Event()))
    report['exact_repeat_after_cancel'] = np.array_equal(expected, np.concatenate(check))
    report['cancel_repeat_codes_identical'] = report['cases'][0]['synthesis']['codes_sha256'] == repeated['codes_sha256']
    report['cancel_repeat_max_sample_error'] = float(np.max(np.abs(expected-np.concatenate(check))))
    models.unload(args.model)
    ref_audio, sr = sf.read(reference)
    ref_vec = embedding(resample_poly(ref_audio, 16000, sr).astype(np.float32))
    for row, wave in zip(report['cases'], all_audio):
        row['reference_cosine'] = float(embedding(resample_poly(wave, 2, 3).astype(np.float32))@ref_vec)
        row['window_cosines'] = [float(embedding(resample_poly(wave[i:i+38400], 2, 3).astype(np.float32))@ref_vec)
            for i in range(0, max(1, len(wave)-28800), 19200) if len(wave[i:i+38400]) >= 24000]
    models.unload('speaker')
    if args.transcribe:
        report['reference_transcript_check'] = models.transcribe(resample_poly(ref_audio, 16000, sr).astype(np.float32))
        for row, wave in zip(report['cases'], all_audio):
            row['asr_transcript'] = models.transcribe(resample_poly(wave, 2, 3).astype(np.float32))
    report['warm_first_ms'] = [row['first_ms'] for row in report['cases'][1:]]
    report['warm_200ms_passed'] = bool(report['warm_first_ms']) and max(report['warm_first_ms']) < 200
    report['all_200ms_passed'] = max(row['first_ms'] for row in report['cases']) < 200
    report['max_supply_gap_ms'] = max(row['max_supply_gap_ms'] for row in report['cases'])
    report['reference_unchanged'] = hashlib.sha256(reference.read_bytes()).hexdigest() == digest
    for key in list(models.loaded):
        models.unload(key)
    (args.output/'acceptance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({key:value for key,value in report.items() if key != 'cases'},ensure_ascii=False,indent=2),flush=True)
    for row in report['cases']:
        print(row['index'],round(row['first_ms']),round(row['reference_cosine'],3),row.get('asr_transcript',''),flush=True)
    # Adaptive packet sizes can change float32 vocoder rounding; they must not
    # change even one acoustic code or exceed two PCM16 least-significant bits.
    assert report['repeat_codes_identical'] and report['cancel_repeat_codes_identical'] and report['reference_unchanged']
    assert max(report['repeat_max_sample_error'], report['cancel_repeat_max_sample_error']) <= 2/32768


if __name__ == '__main__':
    main()
