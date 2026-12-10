"""rip: AssetRipper exports the installed 5.3 game as a Unity project, cached under work/rip.

AssetRipper's free GUI build runs headless and is driven through its local web API: settings, load the game's
folder, export a Unity project. The export is serialized for the game's own version (5.3.6p5); the Unity 6 editor
upgrades it on import (docs/upgrade.md, "Why one hop").
"""

import hashlib
import json
import shutil
import socket
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

import paths
from common import log, step

SETTINGS = {
    'DefaultVersion': '0.0.0a0',
    'BundledAssetsExportMode': 'DirectExport',
    'ScriptContentLevel': 'Level2',
    'AudioExportFormat': 'Default',
    'ImageExportFormat': 'Png',
    'LightmapTextureExportFormat': 'Yaml',
    # Sprite sheets stay in their texture's importer settings, as in a Unity project.
    'SpriteExportMode': 'Native',
    # Shaders are compiled only in the game; rules/shaders.py writes them as source.
    'ShaderExportMode': 'Dummy',
    'TextExportMode': 'Parse',
    'ScriptLanguageVersion': 'AutoSafe',
    # The game's DLLs as they are; the code stage rewrites them.
    'ScriptExportMode': 'DllExportWithoutRenaming',
    'PreferOriginalTextureExtension': '',
}
# Files the game rewrites while it runs; they don't change the export.
VOLATILE = {'output_log.txt'}
STAMP = 'mrb-rip.json'


def out_dir() -> Path:
    return paths.work() / 'rip'


def exported() -> Path:
    return out_dir() / 'ExportedProject'


def stamp() -> str:
    h = hashlib.sha256()
    data = paths.game_data()
    for f in sorted(data.rglob('*')):
        if f.is_file() and f.name not in VOLATILE:
            st = f.stat()
            h.update(f'{f.relative_to(data).as_posix()}|{st.st_size}|{int(st.st_mtime)}\n'.encode())
    exe = paths.assetripper()
    h.update(f'{exe}|{exe.stat().st_size}\n'.encode())
    h.update(json.dumps(SETTINGS, sort_keys=True).encode())
    return h.hexdigest()


def current() -> bool:
    f = out_dir() / STAMP
    return f.is_file() and json.loads(f.read_text())['stamp'] == stamp() and exported().is_dir()


def _post(base, path, fields, timeout=3600):
    data = urllib.parse.urlencode(fields).encode()
    with urllib.request.urlopen(urllib.request.Request(base + path, data=data, method='POST'), timeout=timeout) as r:
        r.read()


def run(force=False):
    if not force and current():
        log(f'rip: export is current ({exported()})')
        return
    out = out_dir()
    logs = paths.work() / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name('rip.new')
    if tmp.exists():
        shutil.rmtree(tmp)
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    t0 = time.monotonic()
    with open(logs / 'assetripper.log', 'w', encoding='utf-8') as lf:
        server = subprocess.Popen(
            [str(paths.assetripper()), '--headless', '--port', str(port), '--log-path', str(logs / 'assetripper-file.log')],
            stdout=lf, stderr=subprocess.STDOUT, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW,
        )
        try:
            for _ in range(240):
                try:
                    urllib.request.urlopen(base + '/', timeout=2)
                    break
                except OSError:
                    time.sleep(0.5)
            else:
                raise RuntimeError('AssetRipper did not start')
            _post(base, '/Settings/Update', SETTINGS)
            with step(f'AssetRipper: loading {paths.game_data()}'):
                _post(base, '/LoadFolder', {'path': str(paths.game_data())})
            with step(f'AssetRipper: exporting to {tmp}'):
                _post(base, '/Export/UnityProject', {'path': str(tmp)})
        finally:
            server.kill()
            server.wait()
    version = tmp / 'ExportedProject' / 'ProjectSettings' / 'ProjectVersion.txt'
    if not version.is_file():
        raise SystemExit(f'AssetRipper produced no project; see {logs / "assetripper.log"}')
    log('rip: ' + version.read_text().strip().splitlines()[0])
    if out.exists():
        shutil.rmtree(out)
    tmp.rename(out)
    (out / STAMP).write_text(json.dumps({'stamp': stamp(), 'seconds': round(time.monotonic() - t0)}) + '\n')
    log(f'rip: done in {time.monotonic() - t0:.0f} s')
