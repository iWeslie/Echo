"""Official Silero ONNX and CAM++ learned speaker embeddings, bounded-memory input."""

import numpy as np
import soundfile as sf
from .models import models


def voice_activity(path, threshold=0.5, min_speech=0.25, min_silence=0.3, check=lambda: None, progress=lambda x: None):
    models.load("vad")
    session = models.loaded["vad"]
    state = np.zeros((2, 1, 128), dtype=np.float32)
    context = np.zeros((1, 64), dtype=np.float32)
    start = None
    silence = None
    segments = []
    offset = 0
    with sf.SoundFile(path) as f:
        if f.samplerate != 16000 or f.channels != 1:
            raise ValueError("VAD 需要 16kHz 单声道分析音频")
        for block in f.blocks(blocksize=512, dtype="float32"):
            check()
            progress(offset / max(1, len(f)))
            length = len(block)
            block = np.pad(block, (0, 512 - length)).reshape(1, -1)
            output, state = session.run(
                None,
                dict(
                    input=np.concatenate([context, block], axis=1),
                    state=state,
                    sr=np.array(16000, dtype=np.int64),
                ),
            )
            context = block[:, -64:]
            seconds = offset / 16000
            probability = float(output[0][0])
            if probability >= threshold:
                if start is None:
                    start = seconds
                silence = None
            elif start is not None:
                if silence is None:
                    silence = seconds
                if seconds - silence >= min_silence:
                    if silence - start >= min_speech:
                        segments.append(
                            dict(start=max(0, start - 0.15), end=silence + 0.15)
                        )
                    start = None
                    silence = None
            offset += length
        if start is not None and offset / 16000 - start >= min_speech:
            segments.append(dict(start=max(0, start - 0.15), end=offset / 16000))
    return segments


def embedding(audio, sr=16000):
    import kaldi_native_fbank as knf

    if sr != 16000:
        raise ValueError("CAM++ 需要 16kHz 音频")
    models.load("speaker")
    session = models.loaded["speaker"]
    opts = knf.FbankOptions()
    opts.frame_opts.dither = 0
    opts.frame_opts.samp_freq = 16000
    opts.mel_opts.num_bins = 80
    fbank = knf.OnlineFbank(opts)
    fbank.accept_waveform(16000, np.asarray(audio, dtype=np.float32).tolist())
    fbank.input_finished()
    if fbank.num_frames_ready < 10:
        raise ValueError("声纹音频过短")
    features = np.stack([fbank.get_frame(i) for i in range(fbank.num_frames_ready)])
    features -= features.mean(axis=0, keepdims=True)
    vector = session.run(None, {"input": features[None].astype(np.float32)})[0].reshape(
        -1
    )
    return vector / max(np.linalg.norm(vector), 1e-9)


def overlap_ratio(audio):
    """Pyannote powerset classes 4/5/6 represent two simultaneous speakers."""
    models.load("overlap")
    session = models.loaded["overlap"]
    overlap = []
    for offset in range(0, len(audio), 160000):
        x = audio[offset:offset+160000]
        valid = len(x)/160000
        x = np.pad(x, (0, 160000-len(x))).reshape(1, 1, -1).astype(np.float32)
        scores = session.run(None, {session.get_inputs()[0].name: x})[0][0]
        classes = scores[:max(1, round(len(scores)*valid))].argmax(axis=-1)
        overlap.extend((classes >= 4).tolist())
    return float(np.mean(overlap)) if overlap else 0.0


def cluster(path, segments, threshold=0.65, check=lambda: None, progress=lambda x: None):
    centers = []
    counts = []
    output = []
    with sf.SoundFile(path) as f:
        for index, part in enumerate(segments):
            check(); progress(index / max(1, len(segments)))
            for start in np.arange(part["start"], part["end"], 8):
                check()
                end = min(start + 8, part["end"])
                f.seek(int(start * 16000))
                audio = f.read(int((end - start) * 16000), dtype="float32")
                if len(audio) < 4000:
                    continue
                vector = embedding(audio)
                scores = [float(np.dot(vector, c)) for c in centers]
                if scores and max(scores) >= threshold:
                    index = int(np.argmax(scores))
                    counts[index] += 1
                    center = centers[index] + (vector - centers[index]) / counts[index]
                    centers[index] = center / np.linalg.norm(center)
                else:
                    index = len(centers)
                    centers.append(vector)
                    counts.append(1)
                record = dict(
                    start=float(start), end=float(end), speaker=f"speaker_{index}"
                )
                if (
                    output
                    and output[-1]["speaker"] == record["speaker"]
                    and record["start"] - output[-1]["end"] < 0.4
                ):
                    output[-1]["end"] = record["end"]
                else:
                    output.append(record)
    return output
