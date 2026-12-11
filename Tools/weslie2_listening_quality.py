"""Content checks of the actual eight streamed audition files; no identity pass."""
import json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'Artifacts/qa/weslie2-finetune-v1/listening-final'
DATA=(Path(__file__).resolve().parents[1]/'Build/TestData')
os.environ.update(VOICEDOCK_DATA=str(OUT/'data'),HF_HOME=str(DATA/'models/huggingface'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
sys.path.insert(0,str(ROOT/'Engine'))
import numpy as np,soundfile as sf
from scipy.signal import resample_poly
from voicedock.models import models
from voicedock.analysis import embedding
from voicedock.reference_window import letters
(OUT/'data/models/auxiliary').symlink_to(DATA/'models/auxiliary',target_is_directory=True)
report=json.loads((OUT/'acceptance.json').read_text());rows=[]
reference,rate=sf.read(OUT/'data/voices/voice_8aac2ca47ee940c0/ref/calm.wav',dtype='float32')
vector=embedding(resample_poly(reference,16000,rate).astype(np.float32))
for case in report['cases']:
    if not case['name'].endswith('-weslie2'):continue
    wave,rate=sf.read(OUT/case['audio'],dtype='float32');audio=resample_poly(wave,16000,rate).astype(np.float32)
    rows.append(dict(number=int(case['name'].split('-')[0]),expected=case['text'],
        transcript=models.transcribe(audio),reference_cosine=float(embedding(audio)@vector)))
    rows[-1]['normalized_content_match']=letters(rows[-1]['expected'])==letters(rows[-1]['transcript'])
    print(json.dumps(rows[-1],ensure_ascii=False),flush=True)
for mid in list(models.loaded):models.unload(mid)
(OUT/'content-check.json').write_text(json.dumps(dict(rows=rows,quality_accepted=False,
    scope='ASR and speaker proxies cannot establish human perceived character identity'),ensure_ascii=False,indent=2))
