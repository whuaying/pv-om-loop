from pathlib import Path
import json, math, os, time, re, sys
import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel
from scipy.signal import resample_poly

ROOT=Path(r'D:\AIvideo\.tmp\interlude-voice')
OUT=Path(__file__).parent
REPO=Path(r'C:\Users\LENOVO\Desktop\work\pv-om-loop-main\pv-om-loop-main')
REF=Path(r'D:\tools\project\codex\pro3\public\voice\hello.wav')
CAT=json.loads((OUT/'narration.json').read_text(encoding='utf-8-sig'))
if not REF.exists(): raise FileNotFoundError(REF)

torch.set_num_threads(6)
torch.set_num_interop_threads(1)
device='cuda:0' if torch.cuda.is_available() else 'cpu'
dtype=torch.bfloat16 if device.startswith('cuda') else torch.float32
print(f'Loading local Qwen3 TTS on {device}',flush=True)
model=Qwen3TTSModel.from_pretrained(str(ROOT/'model'),device_map=device,dtype=dtype,attn_implementation='sdpa')
ref,ref_sr=sf.read(REF,dtype='float32')
prompt=model.create_voice_clone_prompt(ref_audio=(ref,ref_sr),ref_text='你来啦。这道题，我刚好也在看。',x_vector_only_mode=False)

auditfile=OUT/'voice'/'voice-audit.json'
audit=json.loads(auditfile.read_text(encoding='utf-8')) if auditfile.exists() else []
selected=set(sys.argv[1:])
for i,item in enumerate(CAT):
    if selected and item['id'] not in selected: continue
    started=time.time(); seed=16019+i*131
    torch.manual_seed(seed)
    with torch.inference_mode():
        waves,sr=model.generate_voice_clone(text=item['text'],language='Chinese',voice_clone_prompt=prompt,max_new_tokens=640,temperature=.66,top_k=50,top_p=.90,repetition_penalty=1.05)
    x=np.asarray(waves[0],dtype=np.float32).flatten()
    if not np.isfinite(x).all() or np.max(np.abs(x))<0.002: raise ValueError('invalid or silent output '+item['id'])
    # Retain breaths and phrasing; only shave the model's digital edge silence.
    active=np.flatnonzero(np.abs(x)>.003)
    if len(active): x=x[max(0,active[0]-int(sr*.09)):min(len(x),active[-1]+int(sr*.14))]
    rms=float(np.sqrt(np.mean(x*x)))
    peak=float(np.max(np.abs(x)))
    gain=min(.115/max(rms,1e-6),.88/max(peak,1e-6))
    x=x*gain
    fade=min(int(sr*.012),len(x)//3)
    if fade:
        x[:fade]*=np.linspace(0,1,fade,dtype=np.float32)
        x[-fade:]*=np.linspace(1,0,fade,dtype=np.float32)
    path=OUT/'voice'/f'{item["id"]}.wav';path.parent.mkdir(parents=True,exist_ok=True)
    sf.write(path,x,sr,subtype='PCM_24')
    duration=len(x)/sr
    audit=[a for a in audit if a['id']!=item['id']] + [{'id':item['id'],'title':item['title'],'duration_seconds':round(duration,3),'sample_rate':sr,'rms':round(float(np.sqrt(np.mean(x*x))),5),'peak':round(float(np.max(np.abs(x))),5),'file':str(path)}]
    print(f'{i+1:02d}/{len(CAT)} {item["id"]} {duration:.2f}s rms={audit[-1]["rms"]:.3f} peak={audit[-1]["peak"]:.3f} elapsed={time.time()-started:.1f}s',flush=True)
auditfile.write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
print('Narration seconds:',round(sum(x['duration_seconds'] for x in audit),1),flush=True)



