"""code: the game's assemblies rewritten for the Unity 6000.3 Mono player, into work/code/managed.

1. uGUI 2.0 (com.unity.ugui, shipped with the 6000.3 editor) is compiled from its source, so the game's uGUI
   references are checked against the version the player will run.
2. MrbCompat (tools/upgrade/compat) and MrbDiag (tools/diag) are compiled against the player's modules.
3. MrbUpgrade (tools/upgrade/code, Mono.Cecil) rewrites Assembly-CSharp, -firstpass, Rewired_Core and
   Rewired_Windows_Lib by retarget.json, and fails on any reference the target can't resolve.
"""

import os
import subprocess
import time
from pathlib import Path

import csharp
import paths
from common import log, write_if_changed

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
UGUI_DEFINES = ['PACKAGE_UITOOLKIT', 'PACKAGE_PHYSICS', 'PACKAGE_PHYSICS2D', 'PACKAGE_TILEMAP', 'PACKAGE_ANIMATION']


OUT = None  # another output folder (U2 builds its own: work/u2/code)
# U2: uGUI is the game's own 5.3 UnityEngine.UI.dll, retargeted with the game's assemblies by these extra rules,
# instead of com.unity.ugui 2.0 compiled from source.
UGUI_FROM_GAME = False
UGUI_TABLE = HERE / 'code' / 'retarget-u2.json'


def out_dir() -> Path:
    return OUT or paths.work() / 'code'


def managed() -> Path:
    """The rewritten assemblies and the port's own, as the project takes them."""
    return out_dir() / 'managed'


def ugui() -> Path:
    if UGUI_FROM_GAME:
        return managed() / 'UnityEngine.UI.dll'
    return out_dir() / 'ugui' / 'UnityEngine.UI.dll'


def build_ugui():
    src = paths.unity_runtime().ugui / 'Runtime' / 'UGUI'
    csharp.compile_library(ugui(), sorted(src.rglob('*.cs')), csharp.bcl_refs() + csharp.engine_refs(),
                           csharp.PLAYER_DEFINES + UGUI_DEFINES)


def build_compat():
    out = managed() / 'MrbCompat.dll'
    csharp.compile_library(out, sorted((HERE / 'compat').glob('*.cs')), csharp.bcl_refs() + csharp.engine_refs(),
                           csharp.PLAYER_DEFINES, warn_as_error=True)
    return out


def build_diag():
    """MrbDiag (tools/diag): command-line scene driving and screenshots, inert unless asked for."""
    out = managed() / 'MrbDiag.dll'
    csharp.compile_library(out, sorted((REPO / 'tools' / 'diag').glob('*.cs')),
                           csharp.bcl_refs() + csharp.engine_refs() + [ugui()], csharp.PLAYER_DEFINES, warn_as_error=True)
    return out


def tool() -> Path:
    """Builds MrbUpgrade with the kit's .NET SDK when its sources changed."""
    out = out_dir() / 'tool'
    dll = out / 'MrbUpgrade.dll'
    sources = sorted((HERE / 'code').glob('*.cs')) + [HERE / 'code' / 'MrbUpgrade.csproj']
    newest = max(f.stat().st_mtime for f in sources)
    if dll.is_file() and dll.stat().st_mtime >= newest:
        return dll
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_NOLOGO='1', DOTNET_SKIP_FIRST_TIME_EXPERIENCE='1')
    r = subprocess.run(
        [str(paths.dotnet()), 'build', str(HERE / 'code'), '-c', 'Release', '-o', str(out), '-nologo', '-maxcpucount:2',
         f'-p:CecilDll={paths.cecil()}', f'-p:BaseIntermediateOutputPath={out_dir() / "obj"}{os.sep}'],
        capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise SystemExit(f'MrbUpgrade build failed:\n{r.stdout[-4000:]}{r.stderr[-2000:]}')
    os.utime(dll)
    return dll


def search_dirs():
    return ([] if UGUI_FROM_GAME else [ugui().parent]) + [csharp.player_managed(), *paths.unity_runtime().bcl_dirs()]


def run():
    t0 = time.monotonic()
    managed().mkdir(parents=True, exist_ok=True)
    if not UGUI_FROM_GAME:
        build_ugui()
    compat = build_compat()
    if not UGUI_FROM_GAME:
        build_diag()
    exe = tool()
    args = [str(paths.dotnet()), str(exe), 'rewrite', '--game', str(paths.game_data() / 'Managed'),
            '--out', str(managed()), '--table', str(HERE / 'code' / 'retarget.json'), '--compat', str(compat)]
    if UGUI_FROM_GAME:
        args += ['--table', str(UGUI_TABLE)]
    for d in search_dirs():
        args += ['--search', str(d)]
    r = subprocess.run(args, capture_output=True, text=True)
    report = out_dir() / 'rewrite.log'
    write_if_changed(report, r.stdout + r.stderr)
    for line in r.stdout.splitlines():
        if line.startswith(('rule ', 'wrote ')) or ': ' in line:
            log('  ' + line)
    if r.returncode != 0:
        raise SystemExit(f'code: the rewrite failed (exit {r.returncode}); see {report}\n{r.stderr}')
    if UGUI_FROM_GAME:
        build_diag()  # against the rewritten uGUI
    log(f'code: done in {time.monotonic() - t0:.0f} s')


def scan(files, extra_search=()):
    """The unresolved references of assemblies against the target (no rewriting)."""
    exe = tool()
    args = [str(paths.dotnet()), str(exe), 'scan']
    for d in [*search_dirs(), *extra_search]:
        args += ['--search', str(d)]
    return subprocess.run(args + [str(f) for f in files], capture_output=True, text=True)
