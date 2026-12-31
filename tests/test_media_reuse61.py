"""Content equality, publication and rollback isolation on real local files."""
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import shutil
import subprocess

import pytest
from PIL import Image
from backend import core, layer_native, layer_store, media, media_reuse61 as reuse
from backend import project_transfer as transfer, scratch61


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    core.init()
    yield
    assert scratch61.status(tmp_path / "scratch61")["count"] == 0


def test_seeding_creates_private_state_and_only_links_immutable_cache(tmp_path):
    src = tmp_path / "v60/layers"
    dst = tmp_path / "v61/layers"
    (src / "final56").mkdir(parents=True)
    for name in ["mini-v12345.mp4", "user.mp4", "config.json"]:
        (src / "final56" / name).write_bytes(b"before")
    result = reuse.seed_layers(src, dst)
    assert result == dict(linked=1, linked_bytes=6, copied=2, copied_bytes=12)
    for name in ["user.mp4", "config.json"]:
        assert not (src / "final56" / name).samefile(dst / "final56" / name)
    cache = "final56/mini-v12345.mp4"
    assert (src / cache).samefile(dst / cache)
    # Both workbench versions publish new media via rename/replace.
    replacement = tmp_path / "new.mp4"
    replacement.write_bytes(b"after")
    replacement.replace(src / cache)
    assert (dst / cache).read_bytes() == b"before"
    with pytest.raises(ValueError):
        reuse.seed_layers(src, dst)


def test_seed_copy_fallback_and_failed_verification(tmp_path, monkeypatch):
    src = tmp_path / "from/layers"
    (src / "final56").mkdir(parents=True)
    (src / "final56/ten-v0310.mp4").write_bytes(b"abc")
    def unsupported(*a):
        raise OSError("no hardlinks")
    monkeypatch.setattr(os, "link", unsupported)
    assert reuse.seed_layers(src, tmp_path / "copy/layers")["copied_bytes"] == 3
    monkeypatch.setattr(shutil, "copy2", lambda _, target: target.write_bytes(b"bad"))
    with pytest.raises(ValueError):
        reuse.seed_layers(src, tmp_path / "bad/layers")
    assert not (tmp_path / "bad/layers").exists()


def test_duplicate_upload_does_not_stage_or_overwrite(tmp_path):
    root = tmp_path / "uploads"
    def put(n):
        return reuse.store_upload(root, f"{n}.wav", io.BytesIO(b"same"))
    with ThreadPoolExecutor(4) as pool:
        result = list(pool.map(put, range(5)))
    assert sum(not reused for _, reused in result) == 1
    paths = {p for p, _ in result}
    assert len(paths) == 1
    old = paths.pop()
    stamp = old.stat()
    old.write_bytes(b"edit")
    os.utime(old, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    new, reused = put(0)
    assert not reused and new != old and old.read_bytes() == b"edit"
    assert new.read_bytes() == b"same" and len(list(root.iterdir())) == 2


def test_layer_reuses_verified_proxies_and_keeps_paths_editable(tmp_path, monkeypatch):
    monkeypatch.setenv("YINGXU_SEEK", "0")
    pid = core.create_project("时间线", width=320, height=180, fps=30)["id"]
    media_file = tmp_path / "test.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "color=size=1922x180:r=30:duration=0.2", "-threads", "2", "-c:v",
                    "libx264", "-pix_fmt", "yuv420p", media_file], check=True)
    folder = core.project_dir(pid) / "layers/start"
    project = core.get_project(pid)
    info, files, notes = layer_native.first(project, folder, media_file)
    layer_store.install(project, "start", info, files, notes)
    def add(path, ver):
        return layer_store.change(pid, dict(action="import", version=ver, path=str(path)))
    same = add(media_file, 1)
    assert same["reused"] and same["imported_key"] == "take" and same["doc"]["version"] == 1
    alias = tmp_path / "renamed.mp4"
    shutil.copy2(media_file, alias)
    imported = add(alias, 1)
    key = imported["imported_key"]
    assert imported["reused"] and key != "take"
    assert layer_store.media_file(pid, "start", key) == alias
    old = layer_store.media_file(pid, "start", "px-take")
    assert layer_store.media_file(pid, "start", "px-" + key) == old
    old.write_bytes(b"corrupt")
    fresh = add(alias, 2)
    assert not fresh["reused"]
    assert layer_store.media_file(pid, "start", "px-" + fresh["imported_key"]) != old
    assert old.read_bytes() == b"corrupt"


def test_local_paths_reference_originals_and_package_is_independent(tmp_path):
    pid = core.create_project("迁移")["id"]
    a, b, c = [tmp_path / name / "同名.bmp" for name in ("a", "b", "c")]
    for n, path in enumerate([a, b, c]):
        path.parent.mkdir()
        Image.new("RGB", (16, 16), "red" if n < 2 else "blue").save(path)
    paths = list(map(str, [a, b, c]))
    out = media.import_media_paths(pid, paths, fast_scan=True)
    assert out["imported"] == 3 and out["revision"] == 1
    assert out["analysis_reused"] == 1
    assert [x["path"] for x in core.get_project(pid)["assets"]] == paths
    assert media.import_media_paths(pid, paths, fast_scan=True)["reused"] == 3
    assert not list(core.project_dir(pid).rglob("*.bmp"))
    task = core.Task(pid, "包")
    first = transfer.package(pid, task, 1)
    assert first["unique_files"] == 2 and first["written_bytes"] == a.stat().st_size * 2
    second = transfer.package(pid, task, 1)
    assert second["folder"] == first["folder"] and second["written_bytes"] == 0
    assert second["reused"] and second["reused_bytes"] == a.stat().st_size * 3
    packed = next((Path(first["folder"]) / "media").glob("*.bmp"))
    assert all(not packed.samefile(source) for source in (a, b, c))
    packed.write_bytes(b"x" * packed.stat().st_size)
    third = transfer.package(pid, task, 1)
    assert third["folder"] != first["folder"] and not third["reused"]
    assert packed.read_bytes().startswith(b"x")
    report = transfer.import_package({"folder":third["folder"], "dry_run":True})
    assert report["can_import"] and len(report["files"]) == 3
    assert transfer.package(pid, task, 1, False)["written_bytes"] == 0


def test_cancelled_package_never_publishes_partial_copy(tmp_path, monkeypatch):
    file = tmp_path / "asset.bmp"
    Image.new("RGB", (16, 16), "red").save(file)
    pid = core.create_project("取消")["id"]
    media.import_media_paths(pid, [str(file)], fast_scan=True)
    task = core.Task(pid, "包")
    def cancel(progress, message):
        if progress > 50:
            task.cancelled.set()
    monkeypatch.setattr(task, "update", cancel)
    with pytest.raises(core.Cancelled):
        transfer.package(pid, task, 1)
    assert not list((core.project_dir(pid) / "packages").iterdir())


def test_repeated_directory_scan_reuses_analysis_without_duplicate_revision(tmp_path):
    src = tmp_path / "clips"
    src.mkdir()
    a, b = [src / name for name in ("first.bmp", "second.bmp")]
    Image.new("RGB", (16, 16), "red").save(a)
    shutil.copy2(a, b)
    pid = core.create_project("源片")["id"]
    assert media.import_media_paths(pid, [str(src)])["analysis_reused"] == 1
    assert media.import_media_paths(pid, [str(src)])["revision"] == 1
    x, y = core.get_project(pid)["assets"]
    assert x["thumbnail"] == y["thumbnail"] and x["path"] != y["path"]
    Image.new("RGB", (18, 16), "blue").save(a)
    assert media.import_media_paths(pid, [str(src)])["updated"] == 1
    new_x, new_y = core.get_project(pid)["assets"]
    assert new_y == y and new_x["thumbnail"] != y["thumbnail"]
    with Image.open(y["thumbnail"]) as im:
        assert im.getpixel((0, 0))[0] > 240
