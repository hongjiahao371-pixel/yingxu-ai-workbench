"""Verified, atomic final-composition chunks. A cancelled chunk is never reusable."""
from __future__ import annotations
import json
from pathlib import Path
from . import core, production as pr, render_identity, render_engine

VERSION=2

def key(plan,scene,lo,hi,base_hash):
    # Only captions intersecting this scene can change its rendered pixels.
    # Keep the original half-open frame rounding used by the compositor.
    start,end=scene.get('start_frame'),scene.get('end_frame')
    captions=plan['captions']
    suppression=plan.get('caption_suppression',[])
    if start is not None and end is not None:
        captions=[c for c in captions if pr.caption_span(c)[0]<end and pr.caption_span(c)[1]>start]
        suppression=[r for r in suppression if pr.caption_span({'start':r[0],'end':r[1]})[0]<end and pr.caption_span({'start':r[0],'end':r[1]})[1]>start]
    return pr.digest({'v':VERSION,'visual_renderer':render_identity.signature(),'scene':scene,'range':[lo,hi],
        'base_sha256':base_hash,'scene_count':len(plan['scenes']),
        'captions':captions,'suppression':suppression,
        'style':plan.get('label_style'),'caption_size':plan.get('caption_size',42),
        'caption_style':plan.get('caption_style') if captions else None,
        'dependencies':[d for d in plan['dependencies'] if d['path']!=plan.get('audio')],
        'encoding':render_engine.profile()})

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
