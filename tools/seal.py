"""Build a clean 0.61 release in a directory that may also hold private data."""
from pathlib import Path
from hashlib import sha256
import argparse
import os
import re
import zipfile

ROOT_DIRS = {'backend', 'docs', 'examples', 'frontend', 'licenses', 'presets', 'skills', 'tests', 'web'}
BLOCK = {'data', 'models', 'node_modules', '__pycache__', 'cache', 'logs', 'tmp', 'dist', 'build', 'venv', 'coverage'}
TYPES = {'.md', '.py', '.txt', '.ps1', '.cmd', '.css', '.jsx', '.js', '.html', '.json', '.svg'}
ROOT_TYPES = {'.md', '.py', '.txt', '.ps1', '.cmd'}
MANIFEST = 'Package.sha256'
REQUIRED = {
    'LICENSE.txt', 'README.md', 'BRAND.md', 'CONTRIBUTING.md', 'CLA.md',
    'licenses/frontend-notices.txt', 'licenses/OpenFilm-library.md',
    'frontend/src/main.jsx', 'frontend/package.json', 'frontend/package-lock.json',
    'launch.py', 'wb_port.py', 'requirements.txt', 'backend/runtime.py', 'backend/server.py',
    'Install-workbench.ps1', 'Start-workbench.ps1', 'Workbench-runtime.ps1',
    '打开工作台.cmd', '安装映序.cmd', '安装说明.md', 'web/index.html',
}

def skip(name):
    return name.startswith(('.', '~')) or name.casefold() in BLOCK or name.casefold().startswith(('tmp-', 'tmp_', 'temp_', 'pytest-'))

def files(root):
    for directory, folders, names in os.walk(root, followlinks=False):
        parent = Path(directory)
        folders[:] = sorted(name for name in folders if not skip(name)
                            and (parent != root or name in ROOT_DIRS)
                            and not (parent/name).is_symlink()
                            and not (parent/name).is_junction())
        for name in sorted(names):
            path = parent / name
            if skip(name) or path.is_symlink() or name == MANIFEST:
                continue
            if path.suffix.lower() not in (ROOT_TYPES if parent == root else TYPES) and path.relative_to(root).as_posix() not in {'backend/detectors/face_detection_yunet_2023mar.onnx','backend/detectors/slimsam_encoder.onnx','backend/detectors/slimsam_decoder.onnx'}:
                continue
            key = path.relative_to(root).as_posix()
            if re.search(r'(^|[/_.-])(apikey|credentials?|secrets?|private|passwords?|auth[-_]tokens?|keys|tokens?)([/_.-]|$)', key, re.I):
                raise SystemExit('Review potentially private file before sealing: ' + key)
            b = path.read_bytes()
            if re.search(rb'(?<![a-zA-Z0-9_-])sk-[a-zA-Z0-9_-]{20,}|sk-cp-[a-zA-Z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----', b):
                raise SystemExit('Secret-like material detected in: ' + key)
            yield key, b

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('--zip', type=Path, help='new target path, may not exist')
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    content = dict(files(root))
    # Copy only the graph referenced by the current Vite build.
    web={name for name in content if name.startswith('web/assets/')}
    keep={'web/index.html'}
    while True:
        assets={name for name in web if any(name.split('/')[-1].encode() in content[k] for k in keep)}
        if assets<=keep:break
        keep.update(assets)
    for key in web-keep:del content[key]
    assert any('LayerStudio' in k and k.endswith('.js') for k in keep)
    assert 'backend/detectors/face_detection_yunet_2023mar.onnx' in content
    assert 'backend/detectors/license.txt' in content
    for name in ('slimsam_encoder.onnx','slimsam_decoder.onnx','slimsam.txt'):assert 'backend/detectors/'+name in content
    if missing := REQUIRED - content.keys():
        raise SystemExit('Missing release files: ' + str(sorted(missing)))
    if not any(path.startswith('web/assets/') and path.endswith('.js') for path in content):
        raise SystemExit('Missing web assets')
    if len(set(k.casefold() for k in content)) != len(content):
        raise SystemExit('Duplicate paths')
    lines = [sha256(v).hexdigest() + '  ' + k + '\n' for k, v in sorted(content.items())]
    manifest = ''.join(lines).encode('utf-8')
    if (root / MANIFEST).is_symlink():
        raise SystemExit('Unexpected linked manifest')
    (root / MANIFEST).write_bytes(manifest)
    print(f'{len(content)} files, manifest SHA-256 {sha256(manifest).hexdigest()}')
    if args.zip:
        content[MANIFEST] = manifest
        with zipfile.ZipFile(args.zip, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=8) as out:
            for k, v in sorted(content.items()):
                out.writestr('映序工作台_0.61/' + k, v)
        with zipfile.ZipFile(args.zip) as f:
            if f.testzip() or len(f.namelist()) != len(content):
                raise SystemExit('ZIP integrity failure')
        print('ZIP:', args.zip, args.zip.stat().st_size, 'bytes, SHA-256', sha256(args.zip.read_bytes()).hexdigest())

if __name__ == '__main__':
    main()
