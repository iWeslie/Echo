"""QA-only conditioning comparison, preemptible by real Fn dictation.

Never installs a candidate, changes a reference, or uses a target editor.
Speaker identity still requires human listening; scores are diagnostic only.
"""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

sys.dont_write_bytecode = True
import tts_voice_identity_probe as probe


class ForegroundSpeech(Exception):
    pass


def main(args):
    from voicedock import store
    from voicedock.models import models
    from voicedock.memory_usage import available_memory_mb
    from voicedock.qwen_stream import QwenStream
    from voicedock.scheduling import SpeechPriority

    status = store.ROOT / 'dictation-status.json'

    def speaking():
        try:
            data = json.loads(status.read_text())
            return data.get('stage') not in ('finished', 'cancelled', 'error', 'idle')
        except (OSError, ValueError):
            return False

    headroom = available_memory_mb()
    if headroom is None or headroom < 8192 or speaking():
        raise ForegroundSpeech('Defer QA: live dictation or insufficient 8 GiB headroom')

    original_conditioning = probe.conditioning_candidate
    original_generate = QwenStream.generate
    original_run = SpeechPriority.run
    original_init = SpeechPriority.__init__

    def utility_priority(owner, live_quality=0x19):
        original_init(owner, live_quality=0x11)

    def guarded_run(owner, function, arguments):
        if speaking():
            raise ForegroundSpeech('Real Fn dictation preempted QA before compute')
        done = threading.Event()
        preempted = threading.Event()
        # This optional probe never creates an interactive request in the app.
        # Its own cancellation event is the normal generator cancellation path.
        cancel = arguments[4] if getattr(function, '__name__', '') == 'synthesize' else None

        def watch():
            while not done.wait(.1):
                if speaking() or (available_memory_mb() or 0) < 4096:
                    preempted.set()
                    if cancel is not None:
                        cancel.set()
                    return

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            result = original_run(owner, function, arguments)
        finally:
            done.set()
            watcher.join(timeout=.3)
        if preempted.is_set() or (cancel is not None and cancel.is_set()) or speaking():
            raise ForegroundSpeech('Real Fn dictation preempted QA; partial candidate rejected')
        return result

    @contextmanager
    def conditioning(name):
        if name == 'auto-language':
            def generate(runtime, text, reference, transcript, language, *positional, **kwargs):
                yield from original_generate(runtime, text, reference, transcript,
                                             'auto', *positional, **kwargs)
            with patch.object(QwenStream, 'generate', generate):
                yield dict(language='auto', only_language_prefix_changed=not args.reference)
        else:
            with original_conditioning(name) as control:
                yield dict(control, language='Chinese', only_language_prefix_changed=not args.reference)

    options = argparse.Namespace(voice_id=args.voice_id, output=args.output,
        models=['tts-quality'], seed_offsets=[0], variants=['current', 'auto-language'],
        reference=args.reference, reference_text_file=args.reference_text_file, texts_file=args.texts_file,
        canonical_speaker=args.canonical_speaker, adapter=None)
    options.variants = args.variants
    with patch.object(SpeechPriority, '__init__', utility_priority), \
         patch.object(SpeechPriority, 'run', guarded_run), \
         patch.object(probe, 'conditioning_candidate', conditioning):
        probe.main(options)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-id', required=True)
    parser.add_argument('--texts-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--reference-text-file', type=Path)
    parser.add_argument('--canonical-speaker', action='store_true')
    parser.add_argument('--variants', nargs='+', choices=['current', 'auto-language'],
                        default=['current', 'auto-language'])
    args = parser.parse_args()
    if bool(args.reference) != bool(args.reference_text_file):
        parser.error('Candidate audio and exact transcript must be supplied together')
    try:
        main(args)
    except ForegroundSpeech as error:
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output/'deferred.json').write_text(json.dumps(dict(
            deferred=True, reason=str(error), candidate_accepted=False,
            production_reference_changed=False), indent=2)+'\n')
        print(str(error), flush=True)
        raise SystemExit(3)
