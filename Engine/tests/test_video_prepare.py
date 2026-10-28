"""Video import must stay lossless, resumable and independent of training work."""
import json
from pathlib import Path
import pytest
from voicedock import store, studio, video_studio as video


def registered(tmp_path, *, extension='mp4', video_codec='h264', audio_count=1, audio_stream=0):
    source=tmp_path/f'source.{extension}'
    source.write_bytes(b'original source')
    info=dict(fingerprint='fixture',size=source.stat().st_size,audio_stream=audio_stream,
        format=dict(duration='30',format_name='mov,mp4,m4a,3gp,3g2,mj2' if extension in ('mp4','mov') else extension),
        streams=[dict(index=0,codec_type='video',codec_name='mjpeg',disposition=dict(attached_pic=1)),
                 dict(index=1,codec_type='video',codec_name=video_codec,pix_fmt='yuv420p')]+[
                     dict(index=2+i,codec_type='audio',codec_name='aac') for i in range(audio_count)])
    pid=store.create_project('isolated preparation')['id']
    mid=store.uid('media');folder=store.ROOT/'projects'/pid/'media'/mid
    folder.mkdir(parents=True)
    with store.project_db(pid) as db:
        db.execute('INSERT INTO media VALUES(?,?,?)',(mid,str(source),json.dumps(info)))
    return pid,mid,folder,source


def output_writer(calls):
    def run(args):
        calls.append(args)
        for arg in args:
            if '.partial.' in str(arg): Path(arg).write_bytes(b'complete output')
        return ''
    return run


def test_native_mp4_skips_full_transcode_and_ignores_attached_cover(tmp_path,monkeypatch):
    pid,mid,folder,source=registered(tmp_path)
    monkeypatch.setattr(studio,'run',lambda _:pytest.fail('native movie must not be transcoded'))
    video.prepare_proxy(pid,mid,dict())
    status=video.status(pid,mid)
    assert status['preview_path']==str(source) and status['preview_mode']=='source'
    assert not status['proxy'] and not status['prepared']
    (folder/'waveform').mkdir();(folder/'waveform/index.json').write_text('{}')
    assert video.status(pid,mid)['prepared']


@pytest.mark.parametrize(('extension','audio_count','audio_stream'),[('mkv',1,0),('mp4',2,1)])
def test_compatible_codecs_remux_without_quality_loss_and_keep_selected_track(tmp_path,monkeypatch,extension,audio_count,audio_stream):
    pid,mid,folder,_=registered(tmp_path,extension=extension,audio_count=audio_count,audio_stream=audio_stream)
    calls=[];monkeypatch.setattr(studio,'run',output_writer(calls))
    video.prepare_proxy(pid,mid,dict())
    assert len(calls)==1
    args=calls[0]
    assert args[args.index('-c')+1]=='copy'
    assert args[args.index('-map')+1]=='0:1' and f'0:a:{audio_stream}' in args
    assert '-vf' not in args and '-c:a' not in args
    assert json.loads((folder/'preview.json').read_text())['mode']=='remux'


def test_unsupported_movie_retains_proxy_fallback_and_correct_video_track(tmp_path,monkeypatch):
    pid,mid,folder,_=registered(tmp_path,extension='webm',video_codec='vp9')
    calls=[];monkeypatch.setattr(studio,'run',output_writer(calls))
    video.prepare_proxy(pid,mid,dict())
    args=calls[0]
    assert args[args.index('-map')+1]=='0:1'
    assert args[args.index('-c:v')+1]=='h264_videotoolbox'
    assert video.status(pid,mid)['preview_path']==str(folder/'proxy.mp4')


def test_existing_proxy_remains_available_with_original_offline(tmp_path,monkeypatch):
    pid,mid,folder,source=registered(tmp_path)
    source.unlink();(folder/'proxy.mp4').write_bytes(b'cached movie')
    monkeypatch.setattr(studio,'run',lambda _:pytest.fail('do not rebuild a completed proxy'))
    video.prepare_proxy(pid,mid,dict())
    assert video.status(pid,mid)['preview_path']==str(folder/'proxy.mp4')


def test_import_defers_master_and_analysis_later_creates_only_missing_master(tmp_path,monkeypatch):
    pid,mid,folder,_=registered(tmp_path)
    calls=[];monkeypatch.setattr(studio,'run',output_writer(calls))
    video.prepare_audio(pid,mid,dict(),analysis_only=True)
    analysis=(folder/'analysis.flac').read_bytes()
    timestamp=(folder/'analysis.flac').stat().st_mtime_ns
    assert not (folder/'master.wav').exists() and '44100' not in calls[0]
    video.prepare_audio(pid,mid,dict())
    assert len(calls)==2 and '44100' in calls[1] and '16000' not in calls[1]
    assert (folder/'master.wav').exists()
    assert (folder/'analysis.flac').read_bytes()==analysis
    assert (folder/'analysis.flac').stat().st_mtime_ns==timestamp
    video.prepare_audio(pid,mid,dict())
    assert len(calls)==2


def test_cancelled_extraction_does_not_publish_partial_audio(tmp_path,monkeypatch):
    pid,mid,folder,_=registered(tmp_path)
    job=dict()
    def run(args):
        output_writer([])(args);job['cancel']=True
    monkeypatch.setattr(studio,'run',run)
    with pytest.raises(InterruptedError): video.prepare_audio(pid,mid,job)
    assert not (folder/'analysis.flac').exists() and not (folder/'master.wav').exists()


def test_preparation_reports_phase_costs_and_reuses_complete_work(tmp_path,monkeypatch):
    from voicedock import waveform
    pid,mid,folder,_=registered(tmp_path)
    calls=[];monkeypatch.setattr(studio,'run',output_writer(calls))
    def build(folder,check):
        check();(folder/'waveform').mkdir();(folder/'waveform/index.json').write_text('{}')
    monkeypatch.setattr(waveform,'build',build)
    job=dict(id='job_prepare_test',log=[],series_index=2,series_total=5)
    video.prepare(pid,mid,job)
    assert video.status(pid,mid)['prepared']
    report=json.loads((folder/'preparation.json').read_text())
    assert report['master_deferred'] and report['preview']=='source'
    assert [p['phase'] for p in report['phases']]==['audio','preview','waveform']
    assert all(p['elapsed_s']>=0 for p in report['phases'])
    assert job['progress']==pytest.approx(3/5)
    with store.project_db(pid) as db:
        assert json.loads(db.execute('SELECT data FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])['prepare_phase']=='waveform'
    video.prepare(pid,mid,job)
    assert len(calls)==1


def test_fn_active_cancellation_never_starts_extraction(tmp_path,monkeypatch):
    pid,mid,_,_=registered(tmp_path)
    monkeypatch.setattr(studio,'run',lambda _:pytest.fail('cancelled media work must not run'))
    studio.INTERACTIVE.set()
    try:
        with pytest.raises(InterruptedError): video.prepare(pid,mid,dict(cancel=True))
    finally: studio.INTERACTIVE.clear()
