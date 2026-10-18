import numpy as np
import soundfile as sf
import pytest
from voicedock import waveform
from voicedock.opus import OpusCodec


def test_waveform_range_and_sample_zoom_keep_absolute_time(tmp_path):
    x = np.zeros(160000, dtype=np.float32)
    x[80000:80010] = 0.8
    sf.write(tmp_path / "analysis.flac", x, 16000)
    waveform.build(tmp_path)
    whole = waveform.window(tmp_path, 0, 10, 100)
    assert len(whole["peaks"]) == 100
    assert max(p[1] for p in whole["peaks"]) > 0.79
    zoom = waveform.window(tmp_path, 5, 5.001, 100)
    assert zoom["source_step"] == 1
    assert 15 <= len(zoom["peaks"]) <= 17
    assert zoom["start"] == 5
    assert zoom["peaks"][0][1] > 0.79
    with pytest.raises(InterruptedError):
        waveform.build(tmp_path, lambda: (_ for _ in ()).throw(InterruptedError()))


@pytest.mark.parametrize("rate", [16000, 24000])
def test_real_opus_roundtrip_has_fixed_frames_and_compression(rate):
    encoder, decoder = OpusCodec(rate, encode=True), OpusCodec(rate)
    t = np.arange(rate, dtype=np.float32)/rate
    pcm = (np.sin(t*2*np.pi*440)*16000).astype("<i2").tobytes()
    packets, output = [], []
    frame_size = rate//50*2
    for i in range(0, len(pcm), frame_size):
        packet = encoder.process(pcm[i:i+frame_size])
        packets.append(packet)
        output.append(decoder.process(packet))
    assert sum(map(len, packets)) < len(pcm)/2
    assert len(b"".join(output)) == len(pcm)
    decoded = np.frombuffer(b"".join(output), dtype="<i2").astype(float)
    assert np.sqrt(np.mean(decoded[rate//10:]**2)) > 9000
    with pytest.raises(ValueError):
        encoder.process(b"bad")
    encoder.close(); decoder.close()


def test_streaming_speed_changes_duration_and_preserves_pitch():
    import threading
    from voicedock.tempo import StreamingTempo
    output = []
    stretch = StreamingTempo(0.8, lambda audio, rate: output.append(audio), threading.Event())
    tone = np.sin(np.arange(24000*2)*2*np.pi*440/24000).astype(np.float32)*0.3
    for i in range(0, len(tone), 4800):
        stretch.feed(tone[i:i+4800], 24000)
    stretch.close()
    result = np.concatenate(output)
    assert 2.4 < len(result)/24000 < 2.6
    section = result[12000:36000]
    frequency = np.argmax(np.abs(np.fft.rfft(section)))*24000/len(section)
    assert abs(frequency-440) < 3
