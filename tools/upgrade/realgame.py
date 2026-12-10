"""The real 5.3 game, prepared for reference captures: a copy under work/real-game that MrbDiag can drive.

The installed game is only read. The copy has:
- the game's files, without Savegame.nekro (the user's save) and output_log.txt;
- no Steam libraries (steam_api64.dll, Plugins/CSteamworks.dll, Plugins/steam_api64.dll): the game's Toolbox then
  takes its own Steam-free path (it adds PlatformManager only when it finds steam_api*.dll in the working directory),
  and nothing can reach the Steam client;
- MrbDiag.dll compiled against the game's own UnityEngine (define UNITY_5_3), and Assembly-CSharp.dll with a call to
  MrbDiag.Boot.Start() at the start of Toolbox.Awake (the 5.3 player only runs [RuntimeInitializeOnLoadMethod]s its
  build listed). Boot.Start does nothing without -mrb-diag on the command line.
"""

import shutil
from pathlib import Path

import code_stage
import csharp
import paths
from common import log, sha256

REPO = Path(__file__).resolve().parents[2]
# globalgamemanagers is copied fresh on every prepare: check.py switches its audio off.
LEFT_OUT = {'Savegame.nekro', 'output_log.txt', 'steam_api64.dll', 'steam_api.dll', 'CSteamworks.dll',
            'steam_api64.lib', 'steam_autocloud.vdf'}


def root() -> Path:
    return paths.work() / 'real-game'


def exe() -> Path:
    return root() / paths.EXE_NAME


def prepare():
    src = paths.game()
    dst = root()
    copied = 0
    for f in src.rglob('*'):
        if not f.is_file() or f.name in LEFT_OUT:
            continue
        target = dst / f.relative_to(src)
        st = f.stat()
        if f.name != 'globalgamemanagers' and target.is_file() and target.stat().st_size == st.st_size and \
                int(target.stat().st_mtime) == int(st.st_mtime):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        copied += 1
    managed = dst / paths.DATA_DIR_NAME / 'Managed'
    game_managed = paths.game_data() / 'Managed'
    # MrbDiag for 5.3.
    diag = managed / 'MrbDiag.dll'
    refs = [game_managed / n for n in ('mscorlib.dll', 'System.dll', 'System.Core.dll', 'UnityEngine.dll')]
    csharp.compile_library(diag, sorted((REPO / 'tools' / 'diag').glob('*.cs')), refs, ['UNITY_5_3'], warn_as_error=True)
    # The hook, into a fresh copy of the game's Assembly-CSharp.
    import subprocess

    out = managed / 'Assembly-CSharp.dll'
    tmp = managed / 'Assembly-CSharp.injected.dll'
    r = subprocess.run([str(paths.dotnet()), str(code_stage.tool()), 'inject', '--in', str(game_managed / 'Assembly-CSharp.dll'),
                        '--out', str(tmp), '--at', 'Toolbox::Awake', '--call', 'MrbDiag.Boot::Start', '--ref', str(diag),
                        '--search', str(game_managed)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f'real game: inject failed\n{r.stdout}{r.stderr}')
    tmp.replace(out)
    log(f'real game: {dst} ({copied} files copied), MrbDiag hooked into Toolbox.Awake')
    return exe()
