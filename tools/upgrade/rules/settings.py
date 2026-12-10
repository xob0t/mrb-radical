"""Project settings the export loses or that Unity 6 needs, written into the exported YAML."""

import json
import re

import paths
from common import log


def _sub1(text, pattern, repl, what):
    new, n = re.subn(pattern, repl, text, count=1, flags=re.M)
    if n != 1:
        raise SystemExit(f'settings: {what}: pattern not found')
    return new


def project_settings(ctx):
    rel = 'ProjectSettings/ProjectSettings.asset'
    text = ctx.text(rel)
    # Batching: AssetRipper writes an empty per-platform list, which leaves Standalone with dynamic batching off;
    # the game's BuildSettings say enableDynamicBatching 1 (and static batching is the 5.3 default).
    if not re.search(r'^  m_BuildTargetBatching: \[\]', text, re.M):
        raise SystemExit('settings: the export\'s m_BuildTargetBatching is no longer empty; check the rule')
    text = _sub1(text, r'^  m_BuildTargetBatching: \[\]',
                 '  m_BuildTargetBatching:\n  - m_BuildTarget: Standalone\n    m_StaticBatching: 1\n    m_DynamicBatching: 1',
                 'batching')
    # The legacy Input Manager (Rewired reads the keyboard and pads through it, and through its own native code).
    if 'activeInputHandler:' not in text:
        text = _sub1(text, r'^(  m_ActiveColorSpace: \d+\n)', r'\1  activeInputHandler: 0\n', 'input handler')
    ctx.overlay[rel] = text
    log('  settings: Standalone batching static+dynamic, legacy input manager')


def packages(ctx):
    """uGUI is a package since 2019.2; the game's UI needs it. AssetRipper's manifest has the built-in modules only.

    The project also says it is a 6000.3.23f1 project (ProjectVersion.txt). Opened as a 5.3 project, the 6000.3
    package manager migrates it as a pre-package project and adds Analytics, Purchasing, Collaborate, the IDE
    integrations, Timeline, XR legacy input and more, and the Collaborate it picks doesn't compile in 6000.3. The
    assets' own upgrades go by each object's serialized version, not by this file. Both files are kept as written
    (ctx.force)."""
    rel = 'Packages/manifest.json'
    manifest = json.loads((ctx.exported / rel).read_text(encoding='utf-8'))
    deps = manifest.setdefault('dependencies', {})
    deps['com.unity.ugui'] = '2.0.0'
    ctx.overlay[rel] = json.dumps(manifest, indent=2) + '\n'
    ctx.force.add(rel)
    ver = 'ProjectSettings/ProjectVersion.txt'
    ctx.overlay[ver] = f'm_EditorVersion: {paths.TARGET_VERSION}\n'
    ctx.force.add(ver)
    log(f'  packages: com.unity.ugui 2.0.0 added; project version {paths.TARGET_VERSION}')


def editor_settings(ctx):
    """How the editor imports (not what it builds): at most two import worker processes, as the PC is shared."""
    rel = 'ProjectSettings/EditorSettings.asset'
    text = ctx.text(rel).rstrip('\n') + '\n'
    for key, value in (('m_RefreshImportMode', 1), ('m_DesiredImportWorkerCount', 2), ('m_StandbyImportWorkerCount', 1)):
        if f'  {key}:' in text:
            text = re.sub(rf'^  {key}: .*$', f'  {key}: {value}', text, flags=re.M)
        else:
            text += f'  {key}: {value}\n'
    ctx.overlay[rel] = text
    log('  editor settings: 2 import workers')
