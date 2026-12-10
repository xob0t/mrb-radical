"""Logging, timing and file helpers shared by the stages."""

import contextlib
import hashlib
import os
import shutil
import sys
import time
from pathlib import Path


def log(message):
    print(message, flush=True)


@contextlib.contextmanager
def step(what):
    t0 = time.monotonic()
    log(f'{what} ...')
    yield
    log(f'{what}: {time.monotonic() - t0:.0f} s')


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def write_if_changed(path: Path, data) -> bool:
    """Write text or bytes only when they differ, so Unity's importer sees no change otherwise."""
    raw = data.encode('utf-8') if isinstance(data, str) else data
    if path.is_file() and path.stat().st_size == len(raw) and path.read_bytes() == raw:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(raw)
    os.replace(tmp, path)
    return True


def sync_tree(src: Path, dst: Path, overlay: dict, manifest_name='mrb-sync.json', force=()):
    """Make dst hold src plus overlay ({relative posix path: bytes|str|None}; None leaves the file out).

    A manifest in dst records what was last written for each file (the source file's size and date, or the overlay
    bytes' hash). A file is written only when that changes, so files the editor rewrote on import (upgraded .meta
    files, settings) stay as the editor left them until their source changes, and the editor reimports only what
    changed. Files this function wrote before and no longer wants are deleted; files it never wrote (the editor's)
    are left alone. Files in force are rewritten whenever their bytes differ, whoever changed them. Returns
    (written, deleted)."""
    import json

    manifest_file = dst / manifest_name
    try:
        before = json.loads(manifest_file.read_text())
    except (OSError, ValueError):
        before = {}
    after = {}
    written = deleted = 0
    for f in src.rglob('*'):
        if not f.is_file():
            continue
        rel = f.relative_to(src).as_posix()
        if rel in overlay:
            continue
        st = f.stat()
        sig = f'src:{st.st_size}:{int(st.st_mtime)}'
        after[rel] = sig
        target = dst / rel
        if before.get(rel) == sig and target.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        written += 1
    for rel, data in overlay.items():
        if data is None:
            continue
        raw = data.encode('utf-8') if isinstance(data, str) else data
        sig = 'sha:' + hashlib.sha256(raw).hexdigest()
        after[rel] = sig
        target = dst / rel
        if before.get(rel) == sig and target.is_file() and (rel not in force or target.read_bytes() == raw):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.tmp')
        tmp.write_bytes(raw)
        os.replace(tmp, target)
        written += 1
    for rel in before:
        if rel not in after and (dst / rel).is_file():
            (dst / rel).unlink()
            deleted += 1
    # Folders left empty by deletions go too, with the .meta the editor may have given them.
    for d in sorted({(dst / rel).parent for rel in before if rel not in after}, key=lambda p: -len(p.parts)):
        while d != dst and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            meta = d.with_name(d.name + '.meta')
            if meta.is_file() and meta.relative_to(dst).as_posix() not in after:
                meta.unlink()
            d = d.parent
    manifest_file.write_text(json.dumps(after, sort_keys=True, indent=0))
    return written, deleted


def below_normal():
    """Run this process (and what it starts) at below-normal priority."""
    if sys.platform == 'win32':
        import ctypes

        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
