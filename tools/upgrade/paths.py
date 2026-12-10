"""Where things are: the game, the Unity editors, the shared tool kit and this repo's work folder.

Nothing here is a fixed local path. The game is found through Steam's library folders, the editors through Unity
Hub's editor list or the standard install folders, the kit through VITA_PORT_KIT_HOME or %LOCALAPPDATA%. Each can
be overridden with an environment variable (MRB_GAME, MRB_UNITY_<version with dots as underscores>, MRB_WORK).
"""

import json
import os
import re
import subprocess
import sys
from functools import cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
APP_ID = '361300'  # Mother Russia Bleeds on Steam
GAME_DIR_NAME = 'Mother Russia Bleeds'
DATA_DIR_NAME = 'Mother Russia Bleeds_Data'
EXE_NAME = 'Mother Russia Bleeds.exe'
GAME_VERSION = '5.3.6p5'
TARGET_VERSION = '6000.3.23f1'
COMPANY, PRODUCT = 'Le Cartel Studio', 'Mother Russia Bleeds'


def fail(message):
    sys.exit(f'error: {message}')


@cache
def work() -> Path:
    """The main checkout's work/ (worktrees share it), or MRB_WORK."""
    if os.environ.get('MRB_WORK'):
        return Path(os.environ['MRB_WORK']).resolve()
    try:
        common = subprocess.run(
            ['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
            cwd=REPO, capture_output=True, text=True, check=True,
        ).stdout.strip()
        return Path(common).parent / 'work'
    except (OSError, subprocess.CalledProcessError):
        return REPO / 'work'


def _steam_roots():
    roots = []
    try:
        import winreg

        for hive, key in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam'),):
            with winreg.OpenKey(hive, key) as k:
                roots.append(Path(winreg.QueryValueEx(k, 'SteamPath')[0]))
    except OSError:
        pass
    for env in ('ProgramFiles(x86)', 'ProgramFiles'):
        if os.environ.get(env):
            roots.append(Path(os.environ[env]) / 'Steam')
    return roots


def _steam_libraries():
    seen = []
    for root in _steam_roots():
        vdf = root / 'steamapps' / 'libraryfolders.vdf'
        if vdf.is_file():
            for path in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding='utf-8', errors='replace')):
                seen.append(Path(path.replace('\\\\', '\\')))
        seen.append(root)
    out = []
    for p in seen:
        if p not in out:
            out.append(p)
    return out


@cache
def game() -> Path:
    """The installed game's folder (read-only)."""
    if os.environ.get('MRB_GAME'):
        found = Path(os.environ['MRB_GAME'])
    else:
        found = None
        for lib in _steam_libraries():
            manifest = lib / 'steamapps' / f'appmanifest_{APP_ID}.acf'
            if manifest.is_file():
                m = re.search(r'"installdir"\s+"([^"]+)"', manifest.read_text(encoding='utf-8', errors='replace'))
                candidate = lib / 'steamapps' / 'common' / (m.group(1) if m else GAME_DIR_NAME)
                if candidate.is_dir():
                    found = candidate
                    break
        if found is None:
            fail(f'Mother Russia Bleeds not found in any Steam library; set MRB_GAME to its folder')
    if not (found / DATA_DIR_NAME / 'Managed' / 'Assembly-CSharp.dll').is_file():
        fail(f'{found} is not a Mother Russia Bleeds install (no {DATA_DIR_NAME}/Managed/Assembly-CSharp.dll)')
    return found


def game_data() -> Path:
    return game() / DATA_DIR_NAME


def _hub_editors():
    """{version: Editor/Unity.exe} from Unity Hub's editor list."""
    found = {}
    appdata = os.environ.get('APPDATA')
    if not appdata:
        return found
    for name in ('editors-v2.json', 'editors.json'):
        f = Path(appdata) / 'UnityHub' / name
        if not f.is_file():
            continue
        try:
            data = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        entries = data.get('data', data) if isinstance(data, dict) else data
        if isinstance(entries, dict):
            entries = [{'version': k, **v} for k, v in entries.items() if isinstance(v, dict)]
        for e in entries or []:
            locations = e.get('location') or []
            if isinstance(locations, str):
                locations = [locations]
            for loc in locations:
                if Path(loc).is_file():
                    found.setdefault(e.get('version'), Path(loc))
    return found


@cache
def unity(version=TARGET_VERSION) -> Path:
    """The Unity.exe of an installed editor version."""
    env = os.environ.get('MRB_UNITY_' + version.replace('.', '_'))
    if env:
        return Path(env)
    hub = _hub_editors()
    if version in hub:
        return hub[version]
    candidates = []
    if os.environ.get('LOCALAPPDATA'):
        candidates.append(Path(os.environ['LOCALAPPDATA']) / 'Unity' / 'Editors' / version / 'Editor' / 'Unity.exe')
    for env in ('ProgramFiles', 'ProgramW6432'):
        if os.environ.get(env):
            candidates.append(Path(os.environ[env]) / 'Unity' / 'Hub' / 'Editor' / version / 'Editor' / 'Unity.exe')
    for c in candidates:
        if c.is_file():
            return c
    fail(f'Unity {version} not found; set MRB_UNITY_{version.replace(".", "_")} to its Unity.exe')


def editor_data(version=TARGET_VERSION) -> Path:
    return unity(version).parent / 'Data'


class UnityRuntime:
    """The player-side files the code stage compiles against and the player ships: Unity 6000.3's Windows x64 Mono
    player engine modules (UnityEngine.*.dll), the class libraries to compile against, and, for U0, the com.unity.ugui
    package's source. Files only; nothing of Unity runs.

    MRB_UNITY_RUNTIME names the folder convert/runtime.py writes: Managed/ (the engine modules, from Unity's Windows
    Mono build support package) and netstandard/ (.NET Standard 2.1's reference assemblies, from the .NET SDK). U2 takes uGUI
    from the game itself (docs/converter.md, "Outside the serialized files"), so the folder has no ugui (ugui None).
    Without MRB_UNITY_RUNTIME, an installed 6000.3.23f1 editor's Data folder is read in place (U0)."""

    def __init__(self, managed: Path, bcl: Path, ugui, source: str):
        self.managed, self.bcl, self.ugui, self.source = managed, bcl, ugui, source

    def bcl_dirs(self):
        """The class library folders: the libraries and, where there is one, their Facades/."""
        return [d for d in (self.bcl, self.bcl / 'Facades') if d.is_dir()]

    def bcl_file(self, name):
        for d in self.bcl_dirs():
            if (d / name).is_file():
                return d / name
        return self.bcl / name


@cache
def unity_runtime() -> UnityRuntime:
    env = os.environ.get('MRB_UNITY_RUNTIME')
    if env:
        root = Path(env)
        rt = UnityRuntime(root / 'Managed', root / 'netstandard', None, f'MRB_UNITY_RUNTIME {root}')
    else:
        data = editor_data()
        rt = UnityRuntime(
            data / 'PlaybackEngines' / 'windowsstandalonesupport' / 'Variations' / 'win64_player_nondevelopment_mono'
            / 'Data' / 'Managed',
            data / 'MonoBleedingEdge' / 'lib' / 'mono' / 'unityjit-win32',
            data / 'Resources' / 'PackageManager' / 'BuiltInPackages' / 'com.unity.ugui',
            f'the {TARGET_VERSION} editor\'s Data folder')
    need = [rt.managed / 'UnityEngine.CoreModule.dll', rt.bcl_file('mscorlib.dll'), rt.bcl_file('netstandard.dll')]
    if rt.ugui is not None:
        need.append(rt.ugui / 'package.json')
    for d in need:
        if not d.is_file():
            fail(f'Unity {TARGET_VERSION} runtime files: no {d} ({rt.source})')
    return rt


@cache
def kit() -> Path:
    """The shared tool kit (AssetRipper, .NET, Mono.Cecil)."""
    home = os.environ.get('VITA_PORT_KIT_HOME')
    path = Path(home) if home else Path(os.environ.get('LOCALAPPDATA', '')) / 'vita-port-kit'
    if not path.is_dir():
        fail(f'tool kit not found at {path}; set VITA_PORT_KIT_HOME')
    return path


def kit_tool(prefix: str, inner: str) -> Path:
    """A tool in the kit by folder prefix ('assetripper-', 'dotnet-'), newest first."""
    for d in sorted(kit().glob(prefix + '*'), reverse=True):
        if (d / inner).exists():
            return d / inner
    fail(f'{prefix}* with {inner} not found in {kit()}')


def assetripper() -> Path:
    return kit_tool('assetripper-', 'AssetRipper.GUI.Free.exe')


def dotnet() -> Path:
    return kit_tool('dotnet-', 'dotnet.exe')


def cecil() -> Path:
    return kit_tool('mono.cecil-', 'Mono.Cecil.dll')


@cache
def legacy_port() -> Path | None:
    """The earlier Unity 2018.2 Vita port (GPL), whose shader translator runs as a separate program. Found as a
    sibling checkout or through MRB_LEGACY_PORT."""
    env = os.environ.get('MRB_LEGACY_PORT')
    candidates = [Path(env)] if env else []
    main = work().parent
    candidates.append(main.parent / 'mother-russia-bleeds-vita')
    for c in candidates:
        if (c / 'tools' / 'shaders' / 'translate.py').is_file():
            return c
    return None
