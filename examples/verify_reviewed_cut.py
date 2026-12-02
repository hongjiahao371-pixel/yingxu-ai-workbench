"""Verify an actual full export from recover_reviewed_cut, including the encoded audio."""
import argparse
from collections import Counter
import os
from pathlib import Path
import subprocess

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw

from recover_reviewed_cut import Job,load


def elementary_audio(path):
    result=subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-map','0:a:0',
                                    '-c','copy','-f','hash','-hash','sha256','-'])
    return result.decode().strip()


def check_repaired_pictures(actual, reference, frames):
    """Compare the visible picture and its labels, excluding the reflowed subtitle band."""
    import cv2
    source = cv2.VideoCapture(str(actual))
    baseline = cv2.VideoCapture(str(reference))
    checks = []
    try:
        for frame in sorted(frames):
            pictures = []
            for stream in (source, baseline):
                stream.set(cv2.CAP_PROP_POS_FRAMES, frame)
                ok, bgr = stream.read()
                if not ok:
                    raise ValueError(f'无法读取修订画面的第 {frame} 帧')
                pictures.append(bgr[:round(bgr.shape[0] * .82)])
            if pictures[0].shape != pictures[1].shape:
                raise ValueError('画面尺寸与指定参考版不同')
            difference = cv2.absdiff(*pictures).mean(axis=2)
            # Pool over small regions so that losing a small label is visible.
            blocks = cv2.resize(difference, (120, 55), interpolation=cv2.INTER_AREA)
            peak = float(blocks.max())
            if peak > 12:
                raise ValueError(f'第 {frame} 帧与参考画面存在局部差异，请检查标识和镜头内容（{peak:.2f}/255）')
            checks.append({'frame': frame, 'peak_block_error': round(peak, 3)})
    finally:
        source.release()
        baseline.release()
    return checks


def inspect_export(result_file,reference_file):
    folder=result_file.resolve().parent
    os.environ['AICUT_DATA_DIR']=str(folder/'data')
    from backend import (core, editorial_screening, export_scan, mix_verification,
                         narration_verification, production, reviewed_picture, reviewed_repairs)
    import cv2
    ref=load(reference_file)
    p=core.get_project(ref['id'])
    results=load(result_file)
    e=results['export']
    verified_ref=next(x for x in reversed(ref['exports']) if x['revision']==ref['revision'] and x['kind']=='完整成片')
    data=load(e['quality'])
    if (p['revision']!=e['revision'] or p['production']['plan_digest']!=data['plan_digest'] or
            production.sha(e['path'])!=data['sha256'] or not data['full_decode']):
        raise ValueError('完整成片与工程或既有渲染凭据不符')
    if reviewed_picture.clock(p)!=reviewed_picture.clock(ref):
        raise ValueError('原音或试听时钟与指定参考不同')
    with sf.SoundFile(p['voice_compilation']['path']) as actual,sf.SoundFile(ref['voice_compilation']['path']) as baseline:
        if (actual.frames,actual.channels,actual.samplerate)!=(baseline.frames,baseline.channels,baseline.samplerate):
            raise ValueError('编译后的音轨长度或格式不同')
        samples=actual.frames
        for block in actual.blocks(blocksize=48000,dtype='float32'):
            if not np.array_equal(block,baseline.read(len(block),dtype='float32')):
                raise ValueError('编译后的原音采样与核对版不同')
    audio=elementary_audio(e['path'])
    if audio!=elementary_audio(verified_ref['path']):
        raise ValueError('导出音轨与核对版不同')
    fps=p['fps']
    total=p['voice_compilation']['total_frames']
    targets={}
    def add(frame,category):
        targets.setdefault(min(total-1,max(0,frame)),set()).add(category)
    checked=set(results['reference_captions'])|{r['take_id'] for r in results['independent_captions']}
    checked.update(tid for group in results['speech_groups'] for tid in group['new_take_ids'])
    decisions={r['take_id'] for r in results['independent_captions']}
    exceptions=[]
    for t in p['voice_compilation']['mapping']:
        if t['take_id'] not in checked:
            continue
        current=reviewed_repairs.captions_for(t,p['captions'])
        earlier=reviewed_repairs.captions_for(t,ref['captions'])
        if ''.join(c['text'] for c in current)!=''.join(c['text'] for c in earlier):
            raise ValueError('字幕全文与已核对的原音内容不符：'+t['take_id'])
        if current!=earlier:
            if t['take_id'] not in decisions:
                raise ValueError('从参考恢复的字幕内容或时间发生变化')
            exceptions.append(t['take_id'])
        for c in current:
            add(round((c['start']+c['end'])*fps/2),'caption')
    for lo,hi,s in reviewed_picture.ranges(p):
        add((lo+hi)//2,'shot')
        if any(s['id']==sid or s['id'].startswith(sid+'_') for sid in results['reference_picture_changes']):
            for f in (lo,(lo+hi)//2,hi-1):
                add(f,'repair')
    dest=folder/'frame-review';dest.mkdir(exist_ok=True)
    counts=Counter()
    sheets={}
    cv2.setNumThreads(2)
    cap=cv2.VideoCapture(e['path'])
    try:
        for i in range(total):
            if not cap.grab():
                raise ValueError(f'视频解码在第 {i} 帧中断')
            if i not in targets:
                continue
            ok,bgr=cap.retrieve()
            if not ok:
                raise ValueError('目标帧解码失败')
            for tag in sorted(targets[i]):
                height=bgr.shape[0]
                frame=bgr[round(height*.824):round(height*.995)] if tag=='caption' else bgr
                cols=1 if tag=='caption' else 3
                w,h=(1280,123) if tag=='caption' else (480,270)
                count=counts[tag];page,index=divmod(count,cols*4)
                if index==0:
                    sheets[tag]=Image.new('RGB',(w*cols,(h+26)*4),'#12161c')
                img=Image.fromarray(cv2.cvtColor(cv2.resize(frame,(w,h),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2RGB))
                x,y=(index%cols)*w,(index//cols)*(h+26)
                sheets[tag].paste(img,(x,y))
                ImageDraw.Draw(sheets[tag]).text((x+8,y+h+4),f'{i/fps:.3f} s    frame {i}',fill='white')
                counts[tag]+=1
                if index==cols*4-1:
                    sheets[tag].save(dest/f'{tag}-{page:02}.jpg',quality=92)
        if cap.grab():
            raise ValueError('输出多出未登记的帧')
    finally:
        cap.release()
    for tag,sheet in sheets.items():
        size=4 if tag=='caption' else 12
        if counts[tag]%size:
            sheet.save(dest/f'{tag}-{counts[tag]//size:02}.jpg',quality=92)
    pictures=check_repaired_pictures(e['path'],verified_ref['path'],
                                     [n for n,kinds in targets.items() if 'repair' in kinds])
    task=Job()
    scan=export_scan.scan(p['id'],e['id'],task)
    mix=mix_verification.verify(p['id'],task)
    verification=narration_verification.verify(p['id'],task)
    fresh=editorial_screening.read({'project_id':p['id'],'limit':10000})
    report={'sha256':data['sha256'],'revision':e['revision'],'duration':e['duration'],'frames':total,
            'shots':len(p['scenes']),'captions':len(p['captions']),'listening':len(p['listening']),
            'reference_audio_packet_hash':audio,'identical_voice_pcm_frames':samples,
            'independent_segmentation_differs_from_reference':exceptions,
            'representative_frames':len(targets),'frame_counts':dict(counts),'repaired_picture_check':pictures,
            'final_screening':fresh,'scan':scan,'mix':mix,'speech_verification':verification}
    core.write_json(folder/'acceptance.json',report)
    print('VERIFIED',folder/'acceptance.json',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result',type=Path,required=True)
    parser.add_argument('--reference',type=Path,required=True)
    args=parser.parse_args()
    inspect_export(args.result,args.reference)
