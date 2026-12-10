"""Compiling C# for the Unity 6000.3 Mono player without the editor: the kit's .NET SDK's Roslyn, against the
player's UnityEngine modules and its Mono class libraries (unityjit, .NET Framework 4.x API)."""

import os
import subprocess
from pathlib import Path

import paths
from common import write_if_changed

# The player's define set for a Windows x64 Mono build (the subset the sources here and uGUI test).
PLAYER_DEFINES = [
    'UNITY_6000_3_OR_NEWER', 'UNITY_6000_OR_NEWER', 'UNITY_2017_1_OR_NEWER', 'UNITY_2018_1_OR_NEWER', 'UNITY_2019_1_OR_NEWER',
    'UNITY_2020_1_OR_NEWER', 'UNITY_2021_1_OR_NEWER', 'UNITY_2022_1_OR_NEWER', 'UNITY_2023_1_OR_NEWER',
    'UNITY_5_3_OR_NEWER', 'UNITY_5_4_OR_NEWER', 'UNITY_5_5_OR_NEWER', 'UNITY_5_6_OR_NEWER',
    'UNITY_STANDALONE_WIN', 'UNITY_STANDALONE', 'ENABLE_MONO', 'NET_4_6', 'NET_UNITY_4_8', 'ENABLE_LEGACY_INPUT_MANAGER',
    'PLATFORM_STANDALONE_WIN', 'PLATFORM_STANDALONE', 'UNITY_64',
]


def player_managed() -> Path:
    """The Windows x64 Mono player's UnityEngine modules."""
    return (paths.editor_data() / 'PlaybackEngines' / 'windowsstandalonesupport' / 'Variations'
            / 'win64_player_nondevelopment_mono' / 'Data' / 'Managed')


def player_bcl() -> Path:
    """The player's Mono class libraries (Api Compatibility Level .NET Framework)."""
    return paths.editor_data() / 'MonoBleedingEdge' / 'lib' / 'mono' / 'unityjit-win32'


def bcl_refs(extra=()):
    bcl = player_bcl()
    names = ['mscorlib', 'System', 'System.Core', 'System.Xml', *extra]
    return [bcl / f'{n}.dll' for n in names] + [bcl / 'Facades' / 'netstandard.dll']


def engine_refs():
    return sorted(player_managed().glob('UnityEngine*.dll'))


def compile_library(out: Path, sources, refs, defines=(), warn_as_error=False, unsafe=False):
    """csc /target:library, deterministic; the output is replaced only when its bytes change."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / '.build' / out.name  # the file name is the assembly's name
    tmp.parent.mkdir(exist_ok=True)
    sdk = paths.dotnet().parent / 'sdk'
    csc = sorted(sdk.glob('*/Roslyn/bincore/csc.dll'))[-1]
    rsp = out.with_name(out.stem + '.rsp')
    lines = ['/nologo', '/noconfig', '/nostdlib+', '/target:library', '/deterministic+', '/optimize+', '/debug-',
             '/langversion:9.0', f'/out:"{tmp}"', '/nowarn:0618,0612,0649,0414,0169,0067,1701,1702']
    if unsafe:
        lines.append('/unsafe+')
    if warn_as_error:
        lines.append('/warnaserror+')
    lines += [f'/define:{d}' for d in defines]
    lines += [f'/r:"{r}"' for r in refs]
    lines += [f'"{s}"' for s in sources]
    rsp.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_NOLOGO='1')
    r = subprocess.run([str(paths.dotnet()), str(csc), f'@{rsp}'], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise SystemExit(f'C# compile of {out.name} failed:\n{r.stdout}{r.stderr}')
    changed = write_if_changed(out, tmp.read_bytes())
    tmp.unlink()
    return changed
