"""Silent before/after evaluation of a voice's Breeze setup on the fixed review presets.

Streams the 4 presets of VoiceDock/Resources/VoiceReviewScripts.json through a disposable
source engine (same /v1/tts/stream path as the app: continuous lanes, original precision,
all 16 codebooks) for each seed, then scores every sentence with Tools/voice_metrics.py:
CAM++ similarity to the 167 user-confirmed clips' centroid and to the reference, Qwen3-ASR
error rate, pause noise floor and trailing silence. Whatever Breeze adapter the voice record
in --data currently enables is the one evaluated (or none with --no-adapter).

  Engine/.venv/bin/python Tools/breeze_adapter_eval.py --label old-adapter --output Artifacts/qa/weslie2-breeze-2026-11/eval-old
"""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tools'))
from qwen_stream_bench import Engine, SCRIPTS, STATION, supply, write_wav  # noqa: E402


VARIANTS = {
    # Official mlx-community bf16 conversion of BreezeBlue/Breeze-TTS-2 (probe only).
    'bf16': ('mlx-community/Breeze-TTS-2-mlx', '3c8829fb7fd335818f085cd2ef49b4100c0e46c8',
             ['LICENSE', 'NOTICE', 'audio_tokenizer/config.json', 'audio_tokenizer/configuration.json',
              'audio_tokenizer/model.safetensors', 'audio_tokenizer/preprocessor_config.json', 'config.json',
              'generation_config.json', 'model-00001-of-00002.safetensors', 'model-00002-of-00002.safetensors',
              'model.safetensors.index.json', 'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json']),
}


def prelude(variant):
    if not variant:
        return ''
    repo, revision, files = VARIANTS[variant]
    return f'''
import voicedock.breeze_options as B
B.REPO, B.REVISION = {repo!r}, {revision!r}
import voicedock.models as M, voicedock.downloads as D
next(x for x in M.CATALOG if x['id'] == 'tts-breeze').update(repo=B.REPO, revision=B.REVISION)
_manifest = D.manifest
def manifest(mid):
    entry = _manifest(mid)
    return dict(entry, repo=B.REPO, revision=B.REVISION, files={{f: {{}} for f in {files!r}}}) if mid == 'tts-breeze' else entry
D.manifest = manifest
'''


async def run(args):
    scripts = json.loads(SCRIPTS.read_text())
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    items, cases = [], []
    async with Engine(args.data, out / 'engine-stderr.log', prelude(args.variant)) as engine:
        began = time.monotonic()
        await engine.use_tts(args.model)
        load_s = time.monotonic() - began
        voice = next(v for v in (await engine.client.get(engine.url + '/v1/voices')).raise_for_status().json()
                     if v['id'] == args.voice_id)
        reference = args.data.resolve() / 'voices' / voice['id'] / voice['references'][0]['audio']
        options = dict(mode='direction', emotion='reference', use_adapter=not args.no_adapter, seed=args.seeds[0])
        began = time.monotonic()
        await engine.post('/v1/tts/prepare', voice_id=voice['id'], preview_text=scripts[0]['sentences'][0], breeze=options)
        prepare_s = time.monotonic() - began
        sys.path.insert(0, str(ROOT / 'Engine'))
        from voicedock.memory_usage import process_memory
        for seed in args.seeds:
            for script in scripts:
                pcm, packets, spans, events, elapsed = await engine.stream(
                    voice['id'], ''.join(script['sentences']), breeze=dict(options, seed=seed))
                name = f'{script["id"]}-seed{seed}'
                write_wav(out / f'{name}.wav', pcm)
                duration = len(pcm) / 48000
                case = dict(name=name, seed=seed, preset=script['id'], duration_s=round(duration, 2),
                            elapsed_s=round(elapsed, 2), rtf=round(elapsed / duration, 3),
                            first_packet_ms=round(packets[0][0], 1), sentences=len(spans),
                            expected=len(script['sentences']), supply={b: supply(packets, b) for b in (0, 3000)},
                            plan=[e for e in events if e['type'] == 'playback_plan'])
                cases.append(case)
                print(json.dumps({k: v for k, v in case.items() if k != 'plan'}, ensure_ascii=False), flush=True)
                for index, span in enumerate(spans):
                    items.append(dict(id=f'{name}#{index}', group=script['id'], audio=str(out / f'{name}.wav'),
                                      start=span['start'], end=span['end'], text=span['text']))
        report = dict(label=args.label, model=args.model, variant=args.variant or '8bit', data=str(args.data.resolve()), voice_id=voice['id'],
                      breeze_fine_tune=voice.get('breeze_fine_tune'), use_adapter=not args.no_adapter,
                      seeds=args.seeds, load_s=round(load_s, 2), prepare_s=round(prepare_s, 2),
                      memory_mb=process_memory(engine.process.pid), cases=cases)
    (out / 'stream.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (out / 'metrics-input.json').write_text(json.dumps(
        dict(reference=str(reference), centroid=str(args.centroid), items=items), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', type=Path, default=ROOT / 'Build/TestData')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--label', required=True)
    parser.add_argument('--model', default='tts-breeze')
    parser.add_argument('--voice-id', default='voice_8aac2ca47ee940c0')
    parser.add_argument('--seeds', type=int, nargs='+', default=[42, 7])
    parser.add_argument('--no-adapter', action='store_true')
    parser.add_argument('--variant', choices=sorted(VARIANTS), help='probe a candidate Breeze checkpoint (no adapter)')
    parser.add_argument('--centroid', type=Path, default=STATION)
    parser.add_argument('--score-only', action='store_true')
    args = parser.parse_args()
    if args.variant and not args.no_adapter:
        parser.error('--variant needs --no-adapter: adapters are bound to the 8bit checkpoint')
    if not args.score_only:
        asyncio.run(run(args))
    subprocess.run([sys.executable, str(ROOT / 'Tools/voice_metrics.py'), '--data', str(args.data),
                    '--input', str(args.output / 'metrics-input.json'), '--output', str(args.output / 'metrics.json')],
                   check=True)
