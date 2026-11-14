"""Install optional local CLAP assets from a pinned upstream revision, with SHA256 checks."""
from pathlib import Path
import hashlib,importlib.util,subprocess,sys

ROOT=Path(__file__).resolve().parent
REV='c28f2883575e590e04d3146ff0713c2448d691ba'
ASSETS={
 'audio_model_quantized.onnx':('onnx/audio_model_quantized.onnx','3fcff2c8824e7bcb83a983f2a49edab3b60cbcf4872ac70efee517355173bd1f'),
 'text_model_quantized.onnx':('onnx/text_model_quantized.onnx','1a3df8b197e249816e08415fd040434c44762b2eea7eb7bf8a48a0f0bf3c14e5'),
 'tokenizer.json':('tokenizer.json','dc239041d98de27ffc3975473a1a23e3db4c937b23c138c38bbc66588bd247e5')}

def main():
    missing=[package for module,package in [('onnxruntime','onnxruntime>=1.20,<2'),('tokenizers','tokenizers>=0.21,<1'),('httpx','httpx>=0.27,<1')] if importlib.util.find_spec(module) is None]
    if missing:subprocess.run([sys.executable,'-m','pip','install',*missing],check=True)
    import httpx
    folder=ROOT/'data/models/clap';folder.mkdir(parents=True,exist_ok=True)
    for name,(remote,expected) in ASSETS.items():
        target=folder/name
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest()==expected:
            print('已准备：'+name,flush=True);continue
        print('下载：'+name,flush=True);pending=folder/(name+'.download');h=hashlib.sha256()
        with httpx.stream('GET',f'https://huggingface.co/Xenova/clap-htsat-unfused/resolve/{REV}/{remote}',follow_redirects=True,timeout=120) as r:
            r.raise_for_status()
            with pending.open('wb') as f:
                for chunk in r.iter_bytes(1024*1024):f.write(chunk);h.update(chunk)
        if h.hexdigest()!=expected:raise RuntimeError('模型完整性校验失败，请重新安装：'+name)
        pending.replace(target)
    print('声音引擎准备完成。返回工作台刷新页面即可。',flush=True)

if __name__=='__main__':main()
