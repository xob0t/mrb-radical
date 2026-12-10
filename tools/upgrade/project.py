"""project: the Unity project the 6000.3 editor imports, in work/project.

The export (work/rip/ExportedProject) is mirrored into work/project and the rules' overlay is written over it.
Files that didn't change keep their bytes and dates, so the editor reimports only what changed; the editor's own
Library/, Logs/, UserSettings/ and Temp/ stay. Every change is a rule (tools/upgrade/rules, docs/upgrade.md), so a
rerun regenerates the project from the export.
"""

import time
from pathlib import Path

import paths
import rip
from common import log, sync_tree
from rules import animators, assets, clips, lighting, movies, names, plugins, settings, sprites
from rules.unityyaml import stable_guid

HERE = Path(__file__).resolve().parent
YAML_SUFFIXES = {'.unity', '.prefab', '.asset', '.mat', '.controller', '.anim', '.overrideController', '.mixer',
                 '.physicsMaterial2D', '.guiskin', '.fontsettings', '.mask', '.flare', '.renderTexture'}

# In order: later rules see earlier rules' text (ctx.text).
RULES = [
    ('plugins', plugins.apply),
    ('shaders', assets.shader_sources),
    ('wav headers', assets.wav_headers),
    ('duplicate ids', assets.duplicate_ids),
    ('removed components', assets.removed_components),
    ('movies', movies.apply),
    ('lighting', lighting.apply),
    ('cameras', lighting.cameras),
    ('animators', animators.apply),
    ('clips', clips.apply),
    ('sprites', sprites.apply),
    ('names', names.apply),
    ('project settings', settings.project_settings),
    ('packages', settings.packages),
    ('editor settings', settings.editor_settings),
]


def out_dir() -> Path:
    return paths.work() / 'project'


class Context:
    def __init__(self, exported: Path):
        self.exported = exported
        self.overlay = {}
        self.force = set()
        self._yaml = None

    def text(self, rel):
        if rel in self.overlay and self.overlay[rel] is not None:
            v = self.overlay[rel]
            return v if isinstance(v, str) else v.decode('utf-8')
        return (self.exported / rel).read_text(encoding='utf-8')

    def yaml_files(self):
        if self._yaml is None:
            self._yaml = sorted(p for p in (self.exported / 'Assets').rglob('*') if p.suffix in YAML_SUFFIXES)
        return self._yaml


def editor_scripts(ctx):
    """tools/upgrade/unity/*.cs (the build entry point) go into Assets/Editor/MrbUpgrade with stable GUIDs."""
    for f in sorted((HERE / 'unity').glob('*.cs')):
        rel = f'Assets/Editor/MrbUpgrade/{f.name}'
        ctx.overlay[rel] = f.read_text(encoding='utf-8')
        ctx.overlay[rel + '.meta'] = (f'fileFormatVersion: 2\nguid: {stable_guid("editor", f.name)}\nMonoImporter:\n'
                                      '  externalObjects: {}\n  serializedVersion: 2\n  defaultReferences: []\n'
                                      '  executionOrder: 0\n  icon: {instanceID: 0}\n  userData: \n'
                                      '  assetBundleName: \n  assetBundleVariant: \n')


def run():
    t0 = time.monotonic()
    if not rip.current():
        raise SystemExit('project: the export is missing or stale; run the rip stage')
    ctx = Context(rip.exported())
    for name, rule in RULES:
        rule(ctx)
    editor_scripts(ctx)
    out = out_dir()
    out.mkdir(parents=True, exist_ok=True)
    written, deleted = sync_tree(ctx.exported, out, ctx.overlay, force=ctx.force)
    log(f'project: {out}: {written} files written, {deleted} deleted, {time.monotonic() - t0:.0f} s')
