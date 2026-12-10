"""Code as plugins: the code stage's assemblies replace the export's DLLs in Assets/Plugins.

- Each rewritten game DLL keeps its exported .meta GUID (MRB.Game keeps Assembly-CSharp's): scenes reference a DLL
  script by {file ID hashed from namespace and class, DLL GUID}, never by assembly name.
- MrbCompat and MrbDiag get stable GUIDs of their own.
- The other exported DLLs are left out: Assembly-UnityScript (empty), XInputDotNetPure, SonyNP and SonyPS4CommonDialog
  (no asset or game assembly uses them), UnityEngine.Networking (5.3's UNet; unused), and AssetRipper's
  System.Runtime.* facades. The stage stops on an exported plugin with no rule.
- Script execution orders: the game's MonoScript.m_ExecutionOrder values (read from its globalgamemanagers.assets)
  go into each plugin's .meta executionOrder, as the editor writes them for a DLL.
"""

import code_stage
import paths
from common import log
from rules.unityyaml import stable_guid

KEEP_GUID = {
    'MRB.Game': 'Assembly-CSharp',
    'MRB.Firstpass': 'Assembly-CSharp-firstpass',
    'Rewired_Core': 'Rewired_Core',
    'Rewired_Windows_Lib': 'Rewired_Windows_Lib',
}
OWN = ('MrbCompat', 'MrbDiag')
LEFT_OUT = {
    'Assembly-UnityScript', 'XInputDotNetPure', 'SonyNP', 'SonyPS4CommonDialog', 'UnityEngine.Networking',
    'System.Runtime.CompilerServices.Unsafe', 'System.Runtime.InteropServices',
}
# The 5.3 assembly a MonoScript names -> the plugin it is in now.
ASSEMBLY_OF = {'Assembly-CSharp.dll': 'MRB.Game', 'Assembly-CSharp-firstpass.dll': 'MRB.Firstpass',
               'Rewired_Core.dll': 'Rewired_Core'}


def execution_orders():
    """{plugin name: {full class name: order}} from the game's MonoScripts."""
    import UnityPy

    found = {}
    env = UnityPy.load(str(paths.game_data() / 'globalgamemanagers.assets'))
    for obj in env.objects:
        if obj.type.name != 'MonoScript':
            continue
        t = obj.read_typetree()
        order = t.get('m_ExecutionOrder', 0)
        if not order:
            continue
        plugin = ASSEMBLY_OF.get(t['m_AssemblyName'])
        if plugin is None:
            continue  # uGUI's EventSystem: the package gives it the same order (DefaultExecutionOrder -1000)
        name = f"{t['m_Namespace']}.{t['m_ClassName']}" if t['m_Namespace'] else t['m_ClassName']
        found.setdefault(plugin, {})[name] = order
    return found


def plugin_meta(guid, orders):
    lines = ['fileFormatVersion: 2', f'guid: {guid}', 'PluginImporter:', '  externalObjects: {}', '  serializedVersion: 3',
             '  iconMap: {}']
    if orders:
        lines.append('  executionOrder:')
        lines += [f'    {name}: {order}' for name, order in sorted(orders.items())]
    else:
        lines.append('  executionOrder: {}')
    lines += [
        '  defineConstraints: []', '  isPreloaded: 0', '  isOverridable: 0', '  isExplicitlyReferenced: 0',
        '  validateReferences: 1', '  platformData:', '    Any:', '      enabled: 1', '      settings: {}',
        '    Editor:', '      enabled: 1', '      settings:', '        DefaultValueInitialized: true',
        '  userData: ', '  assetBundleName: ', '  assetBundleVariant: ', '']
    return '\n'.join(lines)


def apply(ctx):
    exported = sorted(p for p in (ctx.exported / 'Assets' / 'Plugins').glob('*.dll'))
    names = {p.stem for p in exported}
    unknown = names - set(KEEP_GUID.values()) - LEFT_OUT
    if unknown:
        raise SystemExit(f'plugins: exported plugins with no rule: {sorted(unknown)}')
    for p in exported:
        ctx.overlay[f'Assets/Plugins/{p.name}'] = None
        ctx.overlay[f'Assets/Plugins/{p.name}.meta'] = None
    orders = execution_orders()
    for name, original in KEEP_GUID.items():
        meta = (ctx.exported / 'Assets' / 'Plugins' / f'{original}.dll.meta').read_text(encoding='utf-8')
        guid = meta.split('guid:')[1].split()[0]
        ctx.overlay[f'Assets/Plugins/{name}.dll'] = (code_stage.managed() / f'{name}.dll').read_bytes()
        ctx.overlay[f'Assets/Plugins/{name}.dll.meta'] = plugin_meta(guid, orders.get(name, {}))
    for name in OWN:
        ctx.overlay[f'Assets/Plugins/{name}.dll'] = (code_stage.managed() / f'{name}.dll').read_bytes()
        ctx.overlay[f'Assets/Plugins/{name}.dll.meta'] = plugin_meta(stable_guid('plugin', name), {})
    n = sum(len(v) for v in orders.values())
    log(f'  plugins: {len(KEEP_GUID) + len(OWN)} DLLs, {len(exported) - len(KEEP_GUID)} left out, {n} execution orders')
