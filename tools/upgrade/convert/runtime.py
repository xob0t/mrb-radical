"""Collect the Unity 6000.3 player runtime files U2 needs into one folder, for MRB_UNITY_RUNTIME.

    python -I tools/upgrade/convert/runtime.py <Unity Editor/Data folder, installed or extracted> <out folder>

The source can be an installed editor's Editor/Data or the same tree extracted (7-Zip) from Unity's Windows editor
installer and its Windows Mono build support installer, without running them. Copied: the Windows x64 Mono player's
Managed/ (UnityEngine modules), MonoBleedingEdge/lib/mono/unityjit-win32/ (the Mono class libraries, with Facades/) and
the built-in com.unity.ugui package's runtime source and package.json. About 70 MB. Nothing in the folder runs.
"""

import shutil
import sys
from pathlib import Path

PARTS = {
    'Managed': Path('PlaybackEngines/windowsstandalonesupport/Variations/win64_player_nondevelopment_mono/Data/Managed'),
    'unityjit-win32': Path('MonoBleedingEdge/lib/mono/unityjit-win32'),
    'com.unity.ugui': Path('Resources/PackageManager/BuiltInPackages/com.unity.ugui'),
}


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    for name, rel in PARTS.items():
        s = src / rel
        if not s.is_dir():
            sys.exit(f'no {s}')
        d = out / name
        if d.exists():
            shutil.rmtree(d)
        if name == 'com.unity.ugui':
            d.mkdir(parents=True)
            shutil.copy2(s / 'package.json', d / 'package.json')
            shutil.copytree(s / 'Runtime', d / 'Runtime', ignore=shutil.ignore_patterns('*.meta'))
        elif name == 'unityjit-win32':
            shutil.copytree(s, d, ignore=lambda dirpath, names: [n for n in names if not (n.endswith('.dll') or
                                                                                         n == 'Facades')])
        else:
            shutil.copytree(s, d)
    size = sum(f.stat().st_size for f in out.rglob('*') if f.is_file())
    print(f'{out}: {size / 2**20:.0f} MiB')


if __name__ == '__main__':
    main()
