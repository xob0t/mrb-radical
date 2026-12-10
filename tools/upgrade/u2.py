"""u2: the game's 5.3 player data converted to a 6000.3.23f1 Mono player's data, with no Unity editor
(docs/converter.md). Everything goes under work/u2; U0's work/build/player isn't touched.

1. code: the code stage (code_stage.py) into work/u2/code: the game's assemblies retargeted by our Cecil passes,
   uGUI compiled from the package's source, MrbCompat and MrbDiag.
2. layouts: `MrbUpgrade layouts` of the 5.3 assemblies and of the retargeted ones (the MonoBehaviour layouts).
3. convert: every serialized file of the game converted (convert/stage.py); the .resS/.resource streams copied.
4. player: Managed/ (the retargeted assemblies and the closure of what they reference, from the Unity runtime files),
   RuntimeInitializeOnLoads.json, ScriptingAssemblies.json and app.info.

The Unity files it reads are player runtime files (paths.unity_runtime: the engine modules, the Mono class libraries,
the ugui package's source). The editor is never looked up: paths.unity() is replaced by a function that fails.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import code_stage  # noqa: E402
import paths  # noqa: E402
from common import log, write_if_changed  # noqa: E402


def out_dir() -> Path:
    return paths.work() / 'u2'


def player_dir() -> Path:
    return out_dir() / 'player'


def forbid_editor():
    def no_editor(*_a, **_k):
        raise SystemExit('u2: something asked for the Unity editor; the U2 path must not use it')

    paths.unity = no_editor
    paths.editor_data = no_editor


def tool(cmd, *args):
    r = subprocess.run([str(paths.dotnet()), str(code_stage.tool()), cmd, *map(str, args)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f'u2: MrbUpgrade {cmd} failed (exit {r.returncode}):\n{r.stderr[-3000:]}')
    return r.stdout


def search_args(dirs):
    out = []
    for d in dirs:
        out += ['--search', d]
    return out


def run():
    forbid_editor()
    t0 = time.monotonic()
    rt = paths.unity_runtime()
    log(f'u2: Unity runtime files from {rt.source}')
    work = out_dir()
    work.mkdir(parents=True, exist_ok=True)

    code_stage.OUT = work / 'code'
    code_stage.run()
    managed = code_stage.managed()
    ugui = code_stage.ugui()

    game_managed = paths.game_data() / 'Managed'
    old_asms = [game_managed / f'{n}.dll' for n in
                ('Assembly-CSharp', 'Assembly-CSharp-firstpass', 'UnityEngine.UI', 'Rewired_Core')]
    new_asms = [managed / f'{n}.dll' for n in ('MRB.Game', 'MRB.Firstpass', 'Rewired_Core')] + [ugui]
    target_dirs = [managed, ugui.parent, rt.managed, rt.bcl, rt.bcl / 'Facades']
    layouts_old, layouts_new = work / 'layouts-5.3.json', work / 'layouts-6000.3.json'
    write_if_changed(layouts_old, tool('layouts', '--unity', '5.3', *search_args([game_managed]), *old_asms))
    write_if_changed(layouts_new, tool('layouts', '--unity', '6000', *search_args(target_dirs), *new_asms))

    sys.path.insert(0, str(HERE / 'convert'))
    import stage

    data = player_dir() / paths.DATA_DIR_NAME
    stage.run(paths.game_data(), data, layouts_old, layouts_new, log=log)

    roots = sorted(managed.glob('*.dll')) + [ugui]
    files = [Path(p) for p in tool('closure', *search_args(target_dirs), *roots).split()]
    dst = data / 'Managed'
    dst.mkdir(parents=True, exist_ok=True)
    keep = set()
    for f in files:
        keep.add(f.name)
        write_if_changed(dst / f.name, f.read_bytes())
    for f in dst.glob('*.dll'):
        if f.name not in keep:
            f.unlink()
    write_if_changed(data / 'RuntimeInitializeOnLoads.json', tool('rtinit', *search_args(target_dirs), *roots).strip())
    names = sorted(keep, key=lambda n: (not n.startswith('UnityEngine'), n))
    write_if_changed(data / 'ScriptingAssemblies.json',
                     json.dumps({'names': names, 'types': [16 if n.startswith(('UnityEngine', 'System', 'mscorlib',
                                                                               'Mono.', 'netstandard')) else 1
                                                            for n in names]}, separators=(',', ':')))
    write_if_changed(data / 'app.info', f'{paths.COMPANY}\n{paths.PRODUCT}')
    log(f'u2: {player_dir()} in {time.monotonic() - t0:.0f} s ({len(keep)} assemblies)')
