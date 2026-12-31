"""Probe real encoders, and pin one encoding profile for each render job."""
from __future__ import annotations
import contextvars, copy, functools, os, shutil, subprocess, threading
from pathlib import Path

_CACHE = {}
_LOCK = threading.RLock()
_ACTIVE = contextvars.ContextVar('render_engine', default=None)
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


QUALITY_PROFILES = {
    'draft': 21,
    'standard': 17,
    'high': 13,
    'master': 11,
    'cache': 10,
}


def resolve_quality(quality=18):
    if isinstance(quality, str):
        if quality not in QUALITY_PROFILES:
            raise ValueError(f'导出画质档位无效：{quality}（支持 draft / standard / high / master）')
        return QUALITY_PROFILES[quality]
    return int(quality)


def arguments(quality=18, codec=None):
    codec = codec or selected()['codec']
    q = resolve_quality(quality)
    if codec == 'h264_nvenc':
        preset = 'p6' if q <= 13 else 'p5'
        return ['-c:v', codec, '-preset', preset, '-cq', str(q), '-b:v', '0']
    if codec == 'libx264':
        preset = 'medium' if q <= 13 else 'fast'
        return ['-c:v', codec, '-preset', preset, '-crf', str(q), '-threads', '2']
    raise ValueError('不支持的本地视频编码器')


def binary(name):
    path = shutil.which(name)
    if not path:
        return None
    try:s = Path(path).stat()
    except OSError:return None
    return {'path': str(Path(path).resolve()), 'size': s.st_size, 'mtime_ns': s.st_mtime_ns}


def command(args, timeout):
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=timeout, creationflags=FLAGS)
        return result.returncode == 0, (result.stdout if result.returncode == 0 else result.stderr).decode('utf8', errors='replace')
    except subprocess.TimeoutExpired:
        return False, '本地编码检测超时'
    except OSError:
        return False, '本地媒体程序无法启动'


def probe_encoder(path, codec):
    # Listing an encoder or finding nvidia-smi does not prove the driver works.
    ok, detail = command([path, '-nostdin', '-hide_banner', '-v', 'error',
        '-f', 'lavfi', '-i', 'color=c=black:s=1920x1080:r=30', '-frames:v', '2',
        '-an', *arguments(codec=codec), '-pix_fmt', 'yuv420p', '-f', 'null', '-'], 20)
    return {'codec': codec, 'ok': ok, 'detail': '1080p 两帧实际编码通过' if ok else detail[-800:]}


def inspect(refresh=False):
    mode = os.environ.get('AICUT_VIDEO_ENCODER', 'auto')
    if mode not in ('auto', 'cpu', 'nvenc'):
        raise ValueError('AICUT_VIDEO_ENCODER 只能是 auto、cpu 或 nvenc')
    exe, probe = binary('ffmpeg'), binary('ffprobe')
    key = repr((mode, exe, probe))
    with _LOCK:
        if refresh or key not in _CACHE:
            attempts = []
            if exe:
                for codec in (['libx264'] if mode == 'cpu' else ['h264_nvenc'] if mode == 'nvenc' else ['h264_nvenc', 'libx264']):
                    row = probe_encoder(exe['path'], codec); attempts.append(row)
                    if row['ok']:break
            codec = next((r['codec'] for r in attempts if r['ok']), None)
            filters = []
            if exe:
                ok, listing = command([exe['path'], '-hide_banner', '-filters'], 10)
                if ok:filters = [row.split()[1] for row in listing.splitlines() if len(row.split()) >= 3 and '->' in row.split()[2]]
            probe_ok = bool(probe and command([probe['path'], '-v', 'error', '-version'], 5)[0])
            _CACHE[key] = {'mode': mode, 'ready': bool(codec and probe_ok), 'encoding_ready': bool(codec),
                'codec': codec, 'decoder': 'software', 'ffmpeg': exe, 'ffprobe_ready': probe_ok,
                'attempts': attempts, 'filters': filters}
        result = copy.deepcopy(_CACHE[key])
    if result['codec'] == 'libx264':
        result['message'] = '使用 CPU 编码，可正常导出，速度取决于电脑性能。'
    elif result['codec']:
        result['message'] = 'NVIDIA 实际编码检测通过，使用硬件编码。'
    else:
        result['message'] = '没有可用的视频编码器，请检查 FFmpeg；强制 NVIDIA 失败时可改用 auto 或 cpu。'
    if not result['ffprobe_ready']:result['message'] += ' 未找到可用 FFprobe，无法校验导出。'
    return result


def selected():
    current = _ACTIVE.get() or inspect()
    if not current['ready']:raise ValueError(current['message'])
    return current


def profile(quality=18):
    r = selected()
    return {'codec': r['codec'], 'arguments': arguments(quality, r['codec']),
            'decoder': 'software', 'ffmpeg': r['ffmpeg'], 'profile_version': 1}


def render_session(fn):
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        # Refreshing diagnostics in another thread cannot change a running job.
        token = _ACTIVE.set(selected())
        try:return fn(*args, **kwargs)
        finally:_ACTIVE.reset(token)
    return wrapped


def status(args=None):
    result = inspect(bool((args or {}).get('refresh')))
    filters = set(result.pop('filters'))
    result['features'] = {name: required <= filters for name, required in {
        'lut': {'lut3d'}, 'stabilization': {'vidstabdetect', 'vidstabtransform'},
        'denoise': {'hqdn3d'}, 'grading': {'curves', 'eq', 'colorchannelmixer'}}.items()}
    names = ['arial.ttf', 'arialbd.ttf', 'msyh.ttc', 'msyhbd.ttc',
             'HarmonyOS_Sans_SC_Regular.ttf', 'HarmonyOS_Sans_SC_Bold.ttf']
    result['missing_fonts'] = [n for n in names if not (Path('C:/Windows/Fonts') / n).is_file()]
    result['scope'] = '检测只使用本机合成画面，不读取客户素材，不调用模型；编码通过不等于工程或审美验收。'
    return result
