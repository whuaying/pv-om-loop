from pathlib import Path
import json,re,sys
import numpy as np,soundfile as sf
from scipy.signal import resample_poly
import sherpa_onnx
OUT=Path(__file__).parent;ROOT=Path(r'D:\AIvideo\.tmp\interlude-voice')
r=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(ROOT/'asr/model.int8.onnx'),tokens=str(ROOT/'asr/tokens.txt'),num_threads=3,use_itn=False,language='zh',debug=False)
def dec(x,sr):
 g=np.gcd(sr,16000);x=resample_poly(x,16000//g,sr//g).astype(np.float32);s=r.create_stream();s.accept_waveform(16000,x);r.decode_stream(s);return re.sub(r'<\|.*?\|>','',s.result.text).strip()
lines=json.loads((OUT/'narration.json').read_text(encoding='utf-8-sig'));audit=[];selected=set(sys.argv[1:])
for item in lines:
 if selected and item['id'] not in selected:continue
 x,sr=sf.read(OUT/'voice'/f"{item['id']}.wav",dtype='float32');actual=dec(x,sr);a=''.join(c for c in item['text'] if '\u3400'<=c<='\u9fff');b=''.join(c for c in actual if '\u3400'<=c<='\u9fff');ratio=sum(1 for _ in [])
 from difflib import SequenceMatcher
 ratio=SequenceMatcher(None,a,b).ratio();audit.append({'id':item['id'],'expected':item['text'],'transcript':actual,'text_similarity':round(ratio,3)});print(item['id'],round(ratio,3),actual,flush=True)
(OUT/'voice'/'asr-review.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')

