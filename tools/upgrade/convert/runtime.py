"""The files U2 needs beyond the game, fetched into one folder for MRB_UNITY_RUNTIME. No Unity editor, Hub or
installer runs (docs/converter.md, "Outside the serialized files").

    python -I tools/upgrade/convert/runtime.py <out folder>

1. Managed/: Unity 6000.3.23f1's Windows x64 Mono player engine modules (UnityEngine.*.dll), the IL that Radical's
   dn2cpp build transpiles. They come from Unity's "Windows Build Support (Mono)" package for the macOS editor, a
   .pkg (xar, a gzip'd cpio payload) that is read here as data. It is 384 MB, against 3.9 GB for the Windows editor
   installer, which is the only Windows installer that holds these files. Its 82 DLLs are byte-identical to an
   installed editor's.
2. netstandard/: .NET Standard 2.1's reference assemblies (netstandard.dll and its mscorlib, System, System.Core...
   facades, MIT), the class libraries the code stage compiles and checks against. They are copied from the .NET SDK
   the pipeline already uses (the kit's, packs/NETStandard.Library.Ref/2.1.0): no download. The engine modules
   reference .NET Standard 2.1 (ReadOnlySpan...), which .NET Framework 4.x's reference assemblies don't have. dn2cpp
   doesn't use these at all: it brings .NET's own CoreLib.

The download is pinned by hash and kept in <out>/downloads, so a second run downloads nothing. <out>/manifest.json
records what was taken from where.
"""

import gzip
import hashlib
import io
import json
import struct
import sys
import urllib.request
import zlib
from pathlib import Path
from xml.etree import ElementTree

UNITY_VERSION, UNITY_CHANGESET = '6000.3.23f1', '09d2ecc7fb28'
SOURCES = {
    'unity-windows-mono': {
        'url': f'https://download.unity3d.com/download_unity/{UNITY_CHANGESET}/MacEditorTargetInstaller/'
               f'UnitySetup-Windows-Mono-Support-for-Editor-{UNITY_VERSION}.pkg',
        'size': 384206888,
        'md5': 'd9d60b3146c13336994c14972665253a',  # as Unity's unity-6000.3.23f1-linux.ini lists it
        'sha256': '3c67b79153fbc86b424ce88c0ca9ba378fcc1f007f77ede7c918e5afcd513a92',
    },
}
MODULES_DIR = './Variations/win64_player_nondevelopment_mono/Data/Managed/'
NETSTANDARD_REF = Path('packs') / 'NETStandard.Library.Ref' / '2.1.0' / 'ref' / 'netstandard2.1'


def digest(path, algo):
    h = hashlib.new(algo)
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fetch(name, downloads: Path) -> Path:
    src = SOURCES[name]
    target = downloads / src['url'].rsplit('/', 1)[1]
    if not (target.is_file() and digest(target, 'sha256') == src['sha256']):
        downloads.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.part')
        print(f'downloading {src["url"]}', flush=True)
        req = urllib.request.Request(src['url'], headers={'User-Agent': 'mrb-radical-runtime-fetch'})
        with urllib.request.urlopen(req) as r, open(tmp, 'wb') as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        got = digest(tmp, 'sha256')
        if got != src['sha256'] or (src['md5'] and digest(tmp, 'md5') != src['md5']):
            tmp.unlink()
            sys.exit(f'{name}: hash mismatch ({got}); not using it')
        tmp.replace(target)
    return target


class _Window(io.RawIOBase):
    """A read-only view of [offset, offset + length) of a file."""

    def __init__(self, f, offset, length):
        self.f, self.start, self.end, self.pos = f, offset, offset + length, offset

    def readable(self):
        return True

    def readinto(self, b):
        n = min(len(b), self.end - self.pos)
        if n <= 0:
            return 0
        self.f.seek(self.pos)
        data = self.f.read(n)
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def xar_member(pkg: Path, member: str, f):
    """A file of a xar archive (a .pkg) as a stream: the header, the zlib TOC (XML), then the heap."""
    magic, header_size, _, toc_len, _ = struct.unpack('>4sHHQQ', f.read(24))
    if magic != b'xar!':
        sys.exit(f'{pkg}: not a xar archive')
    f.seek(header_size)
    toc = ElementTree.fromstring(zlib.decompress(f.read(toc_len)))
    heap = header_size + toc_len

    def find(node, parts):
        for child in node.findall('file'):
            if child.findtext('name') == parts[0]:
                return child if len(parts) == 1 else find(child, parts[1:])
        return None

    node = find(toc.find('toc'), member.split('/'))
    if node is None:
        sys.exit(f'{pkg}: no {member}')
    data = node.find('data')
    if 'octet-stream' not in data.find('encoding').get('style'):
        sys.exit(f'{pkg}: {member} is compressed in the archive; expected it stored')
    return _Window(f, heap + int(data.findtext('offset')), int(data.findtext('length')))


def cpio_files(stream):
    """(name, bytes) of a cpio archive, odc ("070707") as macOS pkgs write it, or newc."""
    def read(n):
        b = stream.read(n)
        if len(b) != n:
            raise EOFError('truncated cpio')
        return b

    while True:
        m = read(6)
        if m == b'070707':
            h = read(70)
            namesize, filesize = int(h[53:59], 8), int(h[59:70], 8)
            name = read(namesize)[:-1].decode()
            pad_name = pad_data = 0
        elif m in (b'070701', b'070702'):
            h = read(104)
            namesize, filesize = int(h[88:96], 16), int(h[48:56], 16)
            name = read(namesize)[:-1].decode()
            pad_name, pad_data = (-(110 + namesize)) % 4, (-filesize) % 4
        else:
            sys.exit(f'unknown cpio header {m!r}')
        read(pad_name)
        if name == 'TRAILER!!!':
            return
        data = read(filesize)
        read(pad_data)
        yield name, data


def write_if_changed(path: Path, data: bytes):
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    downloads = out / 'downloads'
    manifest = {'unity_version': UNITY_VERSION, 'sources': SOURCES, 'files': {}}

    pkg = fetch('unity-windows-mono', downloads)
    with open(pkg, 'rb') as f:
        payload = gzip.GzipFile(fileobj=io.BufferedReader(xar_member(pkg, 'TargetSupport.pkg.tmp/Payload', f)))
        n = 0
        for name, data in cpio_files(payload):
            if name.startswith(MODULES_DIR) and name.endswith('.dll') and '/' not in name[len(MODULES_DIR):]:
                write_if_changed(out / 'Managed' / name[len(MODULES_DIR):], data)
                manifest['files'][f'Managed/{name[len(MODULES_DIR):]}'] = hashlib.sha256(data).hexdigest()
                n += 1
    if n == 0:
        sys.exit(f'{pkg}: no engine modules under {MODULES_DIR}')

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import paths

    ref = paths.dotnet().parent / NETSTANDARD_REF
    if not (ref / 'netstandard.dll').is_file():
        sys.exit(f'no {ref}: the .NET SDK has no NETStandard.Library.Ref 2.1.0 pack')
    manifest['netstandard_from'] = 'the .NET SDK: ' + NETSTANDARD_REF.as_posix()
    for f in sorted(ref.glob('*.dll')):
        data = f.read_bytes()
        write_if_changed(out / 'netstandard' / f.name, data)
        manifest['files'][f'netstandard/{f.name}'] = hashlib.sha256(data).hexdigest()
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    print(f'{out}: {n} engine modules, {sum(1 for k in manifest["files"] if k.startswith("netstandard/"))} '
          f'reference assemblies')


if __name__ == '__main__':
    main()
