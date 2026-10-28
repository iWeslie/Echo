"""Exact human-reviewed audio survives WAV metadata without admitting new PCM."""
import hashlib
import importlib.util
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

spec = importlib.util.spec_from_file_location('dataset_extract', Path(__file__).resolve().parents[2] / 'Tools/tts_voice_dataset.py')
extract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract)


def reviewed(tmp_path):
    wave = np.array([0., .25, -.5, .125], dtype=np.float32)
    source = tmp_path / 'reviewed.wav'
    sf.write(source, wave, 24000, subtype='FLOAT')
    return source, wave, hashlib.sha256(source.read_bytes()).hexdigest()


def test_review_preserves_exact_file_and_wave(tmp_path):
    source, wave, digest = reviewed(tmp_path)
    destination = tmp_path / 'dataset.wav'
    assert extract.save_reviewed_wave(destination, wave, digest, source) == digest
    assert destination.read_bytes() == source.read_bytes()


def test_review_rejects_changed_wave_even_if_file_hash_matches(tmp_path):
    source, wave, digest = reviewed(tmp_path)
    wave[-1] = np.nextafter(wave[-1], np.float32(1.))
    with pytest.raises(ValueError, match='采样不一致'):
        extract.save_reviewed_wave(tmp_path / 'dataset.wav', wave, digest, source)
    assert not (tmp_path / 'dataset.wav').exists()


def test_review_rejects_stale_listened_file(tmp_path):
    source, wave, _ = reviewed(tmp_path)
    with pytest.raises(ValueError, match='摘要不匹配'):
        extract.save_reviewed_wave(tmp_path / 'dataset.wav', wave, '0' * 64, source)


def test_review_requires_listened_file(tmp_path):
    _, wave, digest = reviewed(tmp_path)
    with pytest.raises(ValueError, match='reviewed-cache'):
        extract.save_reviewed_wave(tmp_path / 'dataset.wav', wave, digest)


def test_review_rejects_changed_sample_rate(tmp_path):
    source, wave, _ = reviewed(tmp_path)
    sf.write(source, wave, 48000, subtype='FLOAT')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='采样不一致'):
        extract.save_reviewed_wave(tmp_path / 'dataset.wav', wave, digest, source)
