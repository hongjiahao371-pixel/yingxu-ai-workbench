"""Check local CLIP files, or install the pinned files on explicit request."""
import argparse
import hashlib
import importlib
import os
from pathlib import Path
import sys
import tempfile
from urllib.error import URLError
from urllib.request import urlopen

sys.dont_write_bytecode = True


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def inspect_files(root, files):
    missing, conflicts = [], []
    for name, expected in files.items():
        target = root / name
        if target.is_symlink() or (target.exists() and not target.is_file()):
            conflicts.append(name)
            print("路径冲突，保留原状  ", name)
        elif not target.exists():
            missing.append(name)
            print("缺少  ", name)
        elif digest(target) != expected:
            conflicts.append(name)
            print("SHA-256 不符，保留原件  ", name)
        else:
            print("SHA-256 一致  ", name)
    return missing, conflicts


def install_missing(root, files, revision, missing, offline_dir, download):
    if not download and offline_dir is None:
        raise ValueError("请明确指定来源。")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".clip-", dir=root) as temp:
        staging = Path(temp)
        for name in missing:
            relative = name if name == "tokenizer.json" else "onnx/" + name
            if download:
                url = f"https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/{revision}/{relative}"
                print("正在下载  ", name, flush=True)
                source = urlopen(url, timeout=120)
            else:
                path = offline_dir / name
                if not path.is_file():
                    path = offline_dir / relative
                if not path.is_file():
                    raise ValueError(f"离线目录缺少 {name}。")
                source = path.open("rb")
            staged = staging / name
            with source, staged.open("xb") as dest:
                if download and not source.geturl().startswith("https://"):
                    raise ValueError("下载地址未使用 HTTPS。")
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    dest.write(block)
            if digest(staged) != files[name]:
                raise ValueError(f"{name} 校验失败，本次文件未导入。")
        # Publish only after every new file has passed, without replacing an
        # existing destination even if another installer ran during download.
        for name in missing:
            if os.name == "nt":
                (staging / name).rename(root / name)
            else:
                os.link(staging / name, root / name)
            print("已添加  ", name)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False, description="检查映序本地视觉引擎。默认只读，已有文件不会被覆盖。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="检查本地文件及依赖（默认）")
    mode.add_argument("--offline-dir", type=Path, help="从指定目录导入缺少的文件")
    mode.add_argument("--download", action="store_true", help="从 Hugging Face 下载指定版本缺少的文件")
    args = parser.parse_args()
    try:
        from backend.local_clip import DEFAULT, FILES, REV
    except ImportError as err:
        print("请先在工作台环境安装 requirements.txt 的基础依赖。", err, file=sys.stderr)
        return 1
    root = Path(os.environ.get("YINGXU_CLIP_DIR") or DEFAULT)
    print("模型目录  ", root.resolve())
    print("固定版本  ", REV)
    dependencies = True
    for package in ("onnxruntime", "tokenizers"):
        try:
            module = importlib.import_module(package)
            print(package, module.__version__)
        except (ImportError, OSError):
            print("无法载入  ", package, "。请参阅《视觉引擎说明》。")
            dependencies = False
    missing, conflicts = inspect_files(root, FILES)
    if conflicts:
        print("请检查冲突文件，或用 YINGXU_CLIP_DIR 指向另一目录。")
        return 1
    if missing and (args.download or args.offline_dir is not None):
        install_missing(root, FILES, REV, missing, args.offline_dir, args.download)
        missing, conflicts = inspect_files(root, FILES)
    if missing or conflicts or not dependencies:
        return 1
    print("三份文件校验通过，运行依赖可载入。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except URLError:
        sys.exit("下载失败，请检查网络，或用 --offline-dir 指定本地目录。")
    except (ValueError, OSError) as err:
        sys.exit(str(err))
