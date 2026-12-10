"""check: runs a player through a route of scenes on a hidden desktop and takes screenshots (MrbDiag).

    python -I tools/upgrade/pipeline.py check [--real] [--scenes "Menu@120,600;Level 1-1@300"] [--frames N]

The Unity 6 player (work/build/player) or, with --real, the real 5.3 game (a copy, realgame.py) runs:
- on its own desktop at below-normal priority, in a kill-on-close job (hidden_launch.py), so nothing appears on the
  user's screen and a timeout ends the whole process tree;
- muted (-mrb-mute), windowed at 1280x720, with game time advancing 1/60 s a frame (-mrb-fps 60), so a shot at
  frame N of a scene is the same game time in both players;
- with its working directory in the run folder, so the game's Savegame.nekro (written to the working directory) and
  the Steam check (steam_api*.dll in the working directory) see only the run folder, and its log in the run folder
  (-logFile).
Unity keeps PlayerPrefs in the registry under the game's company and product, the same key the user's real game
uses: the key is saved before the run, emptied so both players start from the same defaults, and put back exactly
afterwards (also after a crash of this script: a leftover backup is restored first). The user's real
Savegame.nekro and LocalLow folder are hashed before and after; any change is reported and undone.

Output: work/check/<player>-<time>/: the shots, diag.json (exceptions, errors per scene), player.log, and
summary.json. A run never starts while another Mother Russia Bleeds process is running (it waits).
"""

import datetime as dt
import json
import os
import shutil
import subprocess
import time
import winreg
from pathlib import Path

import build
import hidden_launch
import paths
from common import log, sha256

DEFAULT_ROUTE = ('Menu@60,240,600,1200;Level 1-1@120,600;Level 2-1@120,600;Level 4-3@120,600;Level 4-4@120,600;'
                 'Level 5-2@120,600;Level 7-2@120,600;Level 8-4@120,600')
REG_KEY = rf'Software\{paths.COMPANY}\{paths.PRODUCT}'
TIMEOUT_S = 900


def _reg_read(path=REG_KEY):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            values, i = {}, 0
            while True:
                try:
                    name, data, typ = winreg.EnumValue(k, i)
                except OSError:
                    break
                values[name] = (typ, data.hex() if isinstance(data, bytes) else data)
                i += 1
            subs, i = {}, 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                subs[sub] = _reg_read(path + '\\' + sub)
                i += 1
            return {'values': values, 'subkeys': subs}
    except FileNotFoundError:
        return None


def _reg_delete(path):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _reg_delete(path + '\\' + sub)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        pass


def _reg_write(path, snap):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as k:
        for name, (typ, data) in snap['values'].items():
            raw = bytes.fromhex(data) if typ in (winreg.REG_BINARY,) and isinstance(data, str) else data
            winreg.SetValueEx(k, name, 0, typ, raw)
    for sub, s in snap['subkeys'].items():
        _reg_write(path + '\\' + sub, s)


def _backup_file():
    return paths.work() / 'check' / 'prefs-backup.json'


def reg_restore_leftover():
    """A backup left by a run that didn't finish is put back before anything else."""
    f = _backup_file()
    if f.is_file():
        snap = json.loads(f.read_text())
        _reg_delete(REG_KEY)
        if snap is not None:
            _reg_write(REG_KEY, snap)
        f.unlink()
        log('check: restored the PlayerPrefs a previous run left emptied')


def _locallow():
    return Path(os.environ['USERPROFILE']) / 'AppData' / 'LocalLow' / paths.COMPANY


def _tree_hashes(root):
    if not root.exists():
        return None
    return {f.relative_to(root).as_posix(): sha256(f) for f in root.rglob('*') if f.is_file()}


def _mrb_running():
    r = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {paths.EXE_NAME}', '/FO', 'CSV', '/NH'],
                       capture_output=True, text=True)
    return paths.EXE_NAME.lower() in r.stdout.lower()


def run(scenes=None, real=False, frames=None):
    route = scenes or DEFAULT_ROUTE
    if real:
        import realgame

        exe = realgame.prepare()
        kind = 'real53'
    else:
        exe = build.exe()
        if not exe.is_file():
            raise SystemExit('check: no Unity 6 player; run the build stage')
        # The player's MrbDiag is the plugin built into it; make sure it matches the code stage's.
        kind = 'unity6'
    stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    out = paths.work() / 'check' / f'{kind}-{stamp}'
    out.mkdir(parents=True)
    reg_restore_leftover()
    while _mrb_running():
        log('check: a Mother Russia Bleeds process is running (not ours); waiting')
        time.sleep(30)
    save = paths.game() / 'Savegame.nekro'
    save_before = sha256(save) if save.is_file() else None
    save_copy = out / 'real-Savegame.nekro.bak'
    if save.is_file():
        shutil.copy2(save, save_copy)
    low = _locallow()
    low_before = _tree_hashes(low)
    low_backup = out / 'locallow-backup'
    if low.exists():
        shutil.copytree(low, low_backup)
    reg_before = _reg_read()
    _backup_file().parent.mkdir(parents=True, exist_ok=True)
    _backup_file().write_text(json.dumps(reg_before))
    _reg_delete(REG_KEY)
    cwd = out / 'cwd'
    cwd.mkdir()
    args = [str(exe), '-logFile', str(out / 'player.log'), '-screen-width', '1280', '-screen-height', '720',
            '-screen-fullscreen', '0', '-mrb-diag', '-mrb-route', route, '-mrb-out', str(out), '-mrb-mute',
            '-mrb-fps', '60', '-mrb-res', '1280x720']
    env = dict(os.environ)
    env['SteamAppId'] = env['SteamGameId'] = paths.APP_ID  # never a relaunch through Steam, whatever runs
    t0 = time.monotonic()
    code = None
    try:
        with hidden_launch.HiddenProcess(args, cwd, env=env) as p:
            log(f'check: {kind} pid {p.pid}, route {route}')
            code = p.wait(TIMEOUT_S)
            if code is None:
                log(f'check: timed out after {TIMEOUT_S} s; killing the run')
    finally:
        reg_after = _reg_read()
        _reg_delete(REG_KEY)
        if reg_before is not None:
            _reg_write(REG_KEY, reg_before)
        restored = _reg_read() == reg_before
        _backup_file().unlink()
        (out / 'prefs-during-run.json').write_text(json.dumps(reg_after, indent=1))
    seconds = time.monotonic() - t0
    problems = []
    if not restored:
        problems.append('PlayerPrefs not restored exactly')
    save_after = sha256(save) if save.is_file() else None
    if save_after != save_before:
        problems.append('the real Savegame.nekro changed; restored from the copy')
        shutil.copy2(save, out / 'changed-Savegame.nekro')
        shutil.copy2(save_copy, save)
    low_after = _tree_hashes(low)
    if low_after != low_before:
        problems.append(f'LocalLow changed: {sorted(set(low_after or {}) ^ set(low_before or {}))}')
        changed = out / 'locallow-changed'
        if low.exists():
            shutil.copytree(low, changed)
            shutil.rmtree(low)
        if low_backup.exists():
            shutil.copytree(low_backup, low)
    diag = out / 'diag.json'
    summary = {'player': kind, 'exe': str(exe), 'route': route, 'exit': code, 'seconds': round(seconds),
               'problems': problems, 'diag': json.loads(diag.read_text()) if diag.is_file() else None}
    (out / 'summary.json').write_text(json.dumps(summary, indent=1))
    log(f'check: {kind} exit {code} after {seconds:.0f} s; {out}')
    for p in problems:
        log('  PROBLEM: ' + p)
    if summary['diag']:
        for s in summary['diag']['steps']:
            log(f"  {s['scene']}: loaded_at {s['loaded_at']}, exceptions {s['exceptions']}, errors {s['errors']}, "
                f"shots {len(s['shots'])}")
            for m in s['messages'][:4]:
                log('     ' + m[:200])
    return out
