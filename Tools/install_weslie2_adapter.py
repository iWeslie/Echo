"""Install only the requested second voice's newly trained audition adapter."""
import json,sys,shutil,subprocess,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'Engine'))
from voicedock import store
from voicedock.voice_lora import configuration
OUT=ROOT/'Artifacts/qa/weslie2-finetune-v1';checkpoint=OUT/'training'
vid='voice_8aac2ca47ee940c0';old_id='voice_a52c36d55dfd4c54'
folder=store.ROOT/'voices'/vid;voice=store.voice(vid);before=json.loads((OUT/'voice-before.json').read_text())
assert voice==before,'New voice changed during training; do not overwrite user edits'
old_path=store.ROOT/'voices'/old_id/'voice.json';old_digest=hashlib.sha256(old_path.read_bytes()).hexdigest()
assert old_digest==(OUT/'old-voice-before.sha256').read_text()
report=json.loads((checkpoint/'acceptance.json').read_text());listening=json.loads((OUT/'listening-final/acceptance.json').read_text())
assert report['validation_improved'] and not report.get('error')
assert listening['old_voice_codes_restored_exactly'] and listening['base_weights_restored_exactly'] and listening['new_voice_codes_reapplied_exactly']
assert all(r['normalized_content_match'] for r in json.loads((OUT/'listening-final/content-check.json').read_text())['rows'])
app=Path('/Applications/VoiceDock.app');stage=Path('/Applications/.VoiceDock-weslie2-finetune.app');backup=OUT/'previous-installed.app'
assert not stage.exists() and not backup.exists() and not (folder/'adapter').exists()
source=ROOT/'Build/VoiceDock.app'
assert (source/'Contents/Resources/Engine/voicedock/voice_lora.py').read_bytes()==(ROOT/'Engine/voicedock/voice_lora.py').read_bytes()
subprocess.run(['/bin/cp','-cR',str(source),str(stage)],check=True)
subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(stage)],check=True)
adapter=folder/'adapter';adapter.mkdir()
shutil.copyfile(checkpoint/'adapter.safetensors',adapter/'adapter.safetensors')
manifest=dict(report,installed=True,enabled_as_preview_at=store.now(),human_identity_accepted=False)
(adapter/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
preparation=json.loads((OUT/'preparation.json').read_text())
voice=dict(voice,mode='local_lora_preview',fine_tune=dict(enabled=True,status='preview',base_model='tts-quality',
    sha256=report['adapter_sha256'],trained_at=store.now(),training_clips=43,validation_clips=3,
    reviewed_seconds=preparation['retained_seconds'],human_identity_accepted=False))
try:
    temporary=folder/'voice.pending.json';temporary.write_text(json.dumps(voice,ensure_ascii=False,indent=2));temporary.replace(folder/'voice.json')
    store.save_voice(voice)
    ref=voice['references'][0]
    config=configuration(folder/ref['audio'],ref['text'],'tts-quality',report['revision'])
    assert config['sha256']==report['adapter_sha256']
    app.rename(backup);stage.rename(app)
    subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(app)],check=True)
except BaseException:
    store.save_voice(before);(folder/'voice.json').write_text(json.dumps(before,ensure_ascii=False,indent=2))
    adapter.rename(OUT/'adapter-install-failed')
    raise
assert hashlib.sha256(old_path.read_bytes()).hexdigest()==old_digest
assert hashlib.sha256((folder/ref['audio']).read_bytes()).hexdigest()==report['reference_sha256']
result=dict(installed=str(app),voice_id=vid,voice_name=voice['name'],mode=voice['mode'],adapter_sha256=config['sha256'],
    old_voice_unchanged=True,reference_unchanged=True,human_identity_accepted=False,signature_verified=True)
(OUT/'installation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
