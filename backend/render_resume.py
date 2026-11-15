"""Verified, atomic final-composition chunks. A cancelled chunk is never reusable."""
from __future__ import annotations
import json
from pathlib import Path
from . import core, production as pr, runtime, render_engine

VERSION=1

def key(plan,scene,lo,hi,base_hash):
    return pr.digest({'v':VERSION,'build':runtime.BUILD_ID,'scene':scene,'range':[lo,hi],
        'base_sha256':base_hash,'scene_count':len(plan['scenes']),
        'captions':plan['captions'],'suppression':plan.get('caption_suppression',[]),
        'style':plan.get('label_style'),'caption_size':plan.get('caption_size',42),
        'dependencies':plan['dependencies'],'encoding':render_engine.profile()})

def chunk(folder,identity,frames,produce,verify,task):
    folder=Path(folder)/identity;folder.mkdir(parents=True,exist_ok=True)
    out=folder/'clip.mp4';receipt=folder/'verified.json'
    try:
        r=json.loads(receipt.read_text('utf8'))
        if r['key']==identity and r['frames']==frames and r['sha256']==pr.sha(out):
            verify(out,frames);task.check();return out,True
    except (OSError,ValueError,KeyError,TypeError):pass
    temp=folder/'clip.pending.mp4'
    produce(temp);verify(temp,frames);task.check()
    digest=pr.sha(temp);temp.replace(out)
    core.write_json(receipt,{'key':identity,'frames':frames,'sha256':digest,'created':core.now()})
    return out,False
