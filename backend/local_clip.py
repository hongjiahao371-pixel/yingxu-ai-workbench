"""Local CLIP adapter. Only accept the pinned ONNX assets, no remote model code."""
from pathlib import Path
import hashlib, os, threading
import cv2
import numpy as np

FILES={
'text_model_quantized.onnx':'73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a',
'vision_model_quantized.onnx':'583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299',
'tokenizer.json':'f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd'}
REV='6b7c523703ae26e39be4b03774966f8571c7f523'
DEFAULT=Path(__file__).resolve().parents[1]/'models'/'clip'
# English CLIP vocabulary. Projects may supply their own paired alternatives.
BANK={
'猫的姿态':{'低头靠水碗':'a cat drinking water from a water fountain, head down','抬头在碗边':'a cat looking up next to a white water bowl','走动':'a cat walking towards the camera','趴卧':'a grey cat lying on a blanket','怀抱':'a person holding a cat','无人空景':'an empty room without animals'},
'面部线索':{'睁眼正面':'a close up of a cat staring at the camera with open eyes','闭眼休息':'a sleeping cat with its eyes closed','侧脸':'a cat seen in profile from the side','背向或低头':'the back of a cat, face not visible'},
'器材':{'摄像头':'a small white home security camera with a round black lens','水碗':'a white water fountain bowl for pets','空桌面':'an empty desk','电脑硬件':'computer graphics cards with cooling fans','屏幕':'a tablet or smartphone displaying a list of messages','宠物':'a grey cat'},
'动作':{'伸手':'a human hand reaching into the picture holding an object','静物':'a still life of objects on a table','动物':'a pet moving indoors','人物':'a portrait of a man'}}
_lock=threading.Lock()
_instance=None
def unit(x):
    return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-9)
def get():
    global _instance
    with _lock:
        if _instance is None:
            root=Path(os.environ.get('YINGXU_CLIP_DIR') or DEFAULT)
            if not all((root/f).is_file() for f in FILES):return None
            _instance=Model(root)
        return _instance

class Model:
    def __init__(self,root):
        import onnxruntime as rt
        from tokenizers import Tokenizer
        for f,h in FILES.items():
            if hashlib.sha256((root/f).read_bytes()).hexdigest()!=h:raise ValueError('视觉权重校验失败')
        opt=rt.SessionOptions()
        opt.intra_op_num_threads=4
        opt.inter_op_num_threads=1
        def load(name):return rt.InferenceSession(str(root/(name+'_model_quantized.onnx')),opt,providers=['CPUExecutionProvider'])
        self.v=load('vision');self.t=load('text')
        self.tok=Tokenizer.from_file(str(root/'tokenizer.json'))
        self.tok.enable_padding(pad_id=49407,pad_token='<|endoftext|>')
        self.tok.enable_truncation(max_length=77)
        self.options=threading.Lock()
    def images(self,frames):
        # Full frame, pad elongated shots by replicating their edge, preserve proportions.
        def resize(bgr):
            h,w=bgr.shape[:2];s=224/max(h,w)
            a=cv2.resize(bgr,(max(1,round(w*s)),max(1,round(h*s))),interpolation=cv2.INTER_AREA)
            y,x=224-a.shape[0],224-a.shape[1]
            return cv2.copyMakeBorder(a,y//2,y-y//2,x//2,x-x//2,cv2.BORDER_REPLICATE)[:,:,::-1]
        out=[]
        for i in range(0,len(frames),8):
            x=np.stack([resize(f) for f in frames[i:i+8]]).astype('float32')/255
            x-=[.48145466,.4578275,.40821073];x/=[.26862954,.26130258,.27577711]
            out.append(self.v.run(None,{'pixel_values':np.ascontiguousarray(x.transpose(0,3,1,2))})[0])
        return unit(np.vstack(out))
    def text(self,words):
        with self.options:
            ids=np.array([a.ids for a in self.tok.encode_batch(words)],dtype='int64')
        return unit(self.t.run(None,{'input_ids':ids})[0])
    def classify(self,frames,bank=None):
        bank=bank or BANK
        words=[p for choices in bank.values() for p in choices.values()]
        sims=self.images(frames)@self.text(words).T
        rows=[{} for _ in frames];i=0
        for group,choices in bank.items():
            n=len(choices)
            for j,row in enumerate(rows):
                v=sims[j,i:i+n]
                row[group]={k:round(float(s),4) for k,s in zip(choices,v)}
            i+=n
        return rows
