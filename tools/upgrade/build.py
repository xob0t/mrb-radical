"""build: the 6000.3.23f1 editor imports work/project in batch mode and builds the Windows x64 Mono player.

    Unity.exe -batchmode -nographics -quit -projectPath work/project -buildTarget win64
              -executeMethod MrbBuild.Windows -mrbOut work/build/player -logFile work/logs/editor-build.log

The editor runs at below-normal priority, with -disable-assembly-updater and never -accept-apiupdate (the code stage already wrote 6000.3 code, and
the editor's API updater stays out of the pipeline). Only one editor may have the project open: the stage refuses to
start while the project's lock file is held. The imported project (Library/) stays, so a rerun reimports only what
the project stage changed.
"""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import paths
import project
from common import log

BELOW_NORMAL = 0x4000
CREATE_NO_WINDOW = 0x08000000


def player_dir() -> Path:
    return paths.work() / 'build' / 'player'


def exe() -> Path:
    return player_dir() / f'{paths.PRODUCT}.exe'


def _locked(lock: Path) -> bool:
    if not lock.exists():
        return False
    try:
        with open(lock, 'a'):
            pass
        return False
    except OSError:
        return True


def summarize(log_file: Path):
    """The editor log's errors, warnings by kind, and what the editor changed on import (docs/upgrade.md)."""
    text = log_file.read_text(encoding='utf-8', errors='replace')
    lines = text.splitlines()
    errors = [l for l in lines if re.search(r'\berror\b|Exception|Shader error', l, re.I) and 'error CS' not in l]
    out = {
        'build': next((l for l in lines if l.startswith('MRB_BUILD ') and 'start' not in l), None),
        'compile_errors': [l for l in lines if 'error CS' in l][:50],
        'shader_errors': [l for l in lines if 'Shader error in' in l][:50],
        'errors': errors[:200],
        'error_count': len(errors),
    }
    return out


def run(development=False):
    proj = project.out_dir()
    if not (proj / 'Assets').is_dir():
        raise SystemExit('build: no project; run the project stage')
    lock = proj / 'Temp' / 'UnityLockfile'
    if _locked(lock):
        raise SystemExit(f'build: another editor has {proj} open ({lock})')
    logs = paths.work() / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    log_file = logs / 'editor-build.log'
    out = player_dir().with_name('player.new')
    if out.exists():
        shutil.rmtree(out)
    args = [str(paths.unity()), '-batchmode', '-nographics', '-quit', '-projectPath', str(proj), '-buildTarget', 'win64',
            '-job-worker-count', '5', '-disable-assembly-updater', '-executeMethod', 'MrbBuild.Windows', '-mrbOut', str(out), '-logFile', str(log_file)]
    if development:
        args.append('-mrbDevelopment')
    log('build: ' + ' '.join(args))
    t0 = time.monotonic()
    r = subprocess.run(args, creationflags=BELOW_NORMAL | CREATE_NO_WINDOW)
    seconds = time.monotonic() - t0
    summary = summarize(log_file)
    log(f'build: editor exit {r.returncode} after {seconds / 60:.1f} min; {summary["build"]}')
    for l in summary['compile_errors'][:20] + summary['shader_errors'][:20]:
        log('  ' + l)
    if r.returncode != 0 or not (out / f'{paths.PRODUCT}.exe').is_file():
        for l in summary['errors'][-30:]:
            log('  ' + l)
        raise SystemExit(f'build: failed; see {log_file}')
    if player_dir().exists():
        shutil.rmtree(player_dir())
    out.rename(player_dir())
    (logs / 'editor-build-summary.txt').write_text('\n'.join(summary['errors']) + '\n', encoding='utf-8')
    log(f'build: {exe()}')
