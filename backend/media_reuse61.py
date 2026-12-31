"""Workspace media reuse. No shared writable uploads, databases or originals."""
from __future__ import annotations

import hashlib
from collections import Counter
from concurrent.futures import Future
from copy import deepcopy
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
from typing import BinaryIO
import uuid

_UPLOAD_LOCK = threading.Lock()
_CHUNK = 2 * 1024 * 1024
_IMMUTABLE = re.compile(
    r"(?:final\d+/(?:(?:mini-v|ten-v|cam|seek-cam)\d+\.mp4|"
    r"(?:nas-(?:cpu|ram|docker|network|power|shade)|note\d+)\.png)|"
    r"color\d+/(?:(?:subject|neutral|small)-[0-9a-f]{16,64}\.mp4|[0-9a-f]{16,64}\.zip))"
)


def _redirect(path: Path) -> bool:
    info = path.lstat()
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def staging(folder: Path, purpose: str):
    """Recover interrupted jobs when possible and always publish on-volume."""
    from . import core, scratch61
    if folder.stat().st_dev == core.DATA.stat().st_dev:
        return scratch61.temporary(core.DATA / "scratch61", purpose)
    return tempfile.TemporaryDirectory(dir=folder, prefix=".transfer-")


def digest(path: Path) -> str:
    """Do not approve a file whose identity changed while it was read."""
    def stamp(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    with path.open("rb") as handle:
        before = stamp(os.fstat(handle.fileno()))
        value = hashlib.file_digest(handle, "sha256").hexdigest()
        if before != stamp(os.fstat(handle.fileno())) or before != stamp(path.stat()):
            raise ValueError(f"校验期间文件已变化，请重试 {path.name}")
    return value


def seed_layers(source_layers: Path, target_layers: Path) -> dict:
    """Seed a new version from the previous version's internal layer cache.

    Only immutable generated media are linked. Rebuilds use fresh UIDs and the
    proxy/neutral writers atomically replace their output. Non-cache files
    get private copies. Never use this routine for a portable backup.
    """
    src, dst = Path(source_layers), Path(target_layers)
    if _redirect(src) or src.name != "layers" or dst.name != "layers":
        raise ValueError("仅支持工作台内部的分层目录")
    src = src.resolve(strict=True)
    if not src.is_dir() or os.path.lexists(dst) or dst.resolve().is_relative_to(src):
        raise ValueError("目标必须为未使用的独立分层目录")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst = dst.parent.resolve() / dst.name
    report = dict(linked=0, linked_bytes=0, copied=0, copied_bytes=0)
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".seed-") as staging:
        cache = Path(staging) / "layers"
        cache.mkdir()
        for path in src.rglob("*"):
            rel = path.relative_to(src)
            if _redirect(path) or not path.resolve(strict=True).is_relative_to(src):
                raise ValueError(f"拒绝复制重定向路径 {rel}")
            target = cache / rel
            if path.is_dir():
                target.mkdir(exist_ok=True)
                continue
            if not path.is_file():
                raise ValueError(f"分层文件无效 {rel}")
            target.parent.mkdir(exist_ok=True, parents=True)
            if _IMMUTABLE.fullmatch(rel.as_posix()):
                try:
                    os.link(path, target)
                except OSError:
                    # Different volumes and some NAS filesystems require a copy.
                    pass
                else:
                    if not target.samefile(path):
                        raise ValueError(f"媒体链接校验失败 {rel}")
                    report["linked"] += 1
                    report["linked_bytes"] += target.stat().st_size
                    continue
            shutil.copy2(path, target)
            if digest(path) != digest(target):
                raise ValueError(f"分层副本校验失败 {rel}")
            report["copied"] += 1
            report["copied_bytes"] += target.stat().st_size
        if os.path.lexists(dst):
            raise FileExistsError(dst)
        cache.rename(dst)
    return report


def store_upload(folder: Path, filename: str, stream: BinaryIO) -> tuple[Path, bool]:
    """Reuse verified project uploads, including pre-0.61 randomly named files.

    FastAPI already spools the input. Hash it before writing to avoid staging
    another copy of an identical large video. Concurrent writers publish by
    a unique name, never by overwriting a previously referenced file.
    """
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    ext = Path(filename).suffix.lower()
    if _redirect(folder) or not re.fullmatch(r"\.[a-z0-9]{1,12}", ext):
        raise ValueError("上传目录或文件名无效")
    stream.seek(0)
    h = hashlib.sha256()
    total = 0
    while block := stream.read(_CHUNK):
        total += len(block)
        if total > 1024 ** 3:
            raise ValueError("上传限 1 GB，大文件请直接填写本地路径")
        h.update(block)
    signature = h.hexdigest()
    with _UPLOAD_LOCK:
        for path in folder.iterdir():
            if path.suffix.lower() != ext or not path.is_file() or _redirect(path):
                continue
            if path.stat().st_size == total and digest(path) == signature:
                return path, True
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(filename).stem)[:80]
        target = folder / f"{uuid.uuid4().hex[:16]}_{stem}{ext}"
        with staging(folder, "导入上传文件") as stage:
            draft = Path(stage) / "payload"
            stream.seek(0)
            with draft.open("xb") as output:
                shutil.copyfileobj(stream, output, _CHUNK)
            if draft.stat().st_size != total or digest(draft) != signature:
                raise ValueError("上传文件校验失败，请重新选择素材")
            if os.path.lexists(target):
                raise FileExistsError(target)
            draft.rename(target)
        return target, False


def layer_signatures(folder: Path, ref: dict, original: str) -> dict:
    """Bind re-usable preview surfaces to the source at registration time."""
    signatures = {"original": original}
    for field in ("proxy", "seek", "ten"):
        if not ref.get(field):
            continue
        path = folder / ref[field]
        if path.parent != folder or _redirect(path):
            raise ValueError("预览代理不在分层目录内")
        signatures[field] = digest(path)
    return signatures


def matching_source(row: dict, folder: Path, path: Path, signature: str) -> str | None:
    """Only share direct imports. Grade recipes may intentionally differ."""
    from . import layer_native
    size = path.stat().st_size
    alternative = None
    for key, ref in row["files"].items():
        if (not isinstance(ref, dict) or not ref.get("original") or ref.get("bytes") != size
                or row.get("origins", {}).get(key, {}).get("mode") != "direct"
                or row["doc"]["media"].get(key, {}).get("kind") not in ("video", "image")):
            continue
        try:
            prior = layer_native.resolve(ref)
            if prior.suffix.lower() != path.suffix.lower():
                continue
            if ref.get("reuse_hashes", {}).get("original", signature) != signature:
                continue
            if prior != path and digest(prior) != signature:
                continue
            signatures = layer_signatures(folder, ref, signature)
            if len(signatures) > 1 and ref.get("reuse_hashes") != signatures:
                continue  # No baseline for a legacy or edited derivative.
        except (ValueError, OSError):
            continue
        if prior == path:
            return key
        alternative = key
    return alternative


class InspectionBatch:
    """One probe/decode per distinct payload, retaining each selected path."""
    def __init__(self, paths):
        self._counts = Counter()
        self._lock = threading.Lock()
        self._work = {}
        self.reused = 0
        for path in paths:
            try:
                self._counts[path.suffix.lower(), path.stat().st_size] += 1
            except OSError:
                pass  # the importer's per-file handler will report the error

    def inspect(self, path, probe):
        from .core import fingerprint
        before = fingerprint(path)
        size = path.stat().st_size
        ext = path.suffix.lower()
        if self._counts[ext, size] < 2:
            result = probe(path)
        else:
            key = (ext, size, digest(path))
            with self._lock:
                owner = key not in self._work
                future = self._work.setdefault(key, Future())
            if owner:
                try:
                    value = probe(path)
                    if before != fingerprint(path):
                        raise ValueError("素材分析期间文件发生变化")
                    future.set_result(value)
                except BaseException as exc:
                    future.set_exception(exc)
                    raise
            result = deepcopy(future.result())
            if not owner:
                with self._lock:
                    self.reused += 1
        if before != fingerprint(path):
            raise ValueError("素材分析期间文件发生变化")
        return before, result
