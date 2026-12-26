const EXE_NAME = 'Mother Russia Bleeds.exe';
const DATA_DIR = 'Mother Russia Bleeds_Data';
// Subfolders of Mother Russia Bleeds_Data never read by the Vita builder (Windows Mono runtime & native plugins).
const EXCLUDED_DATA_DIRS = new Set(['mono', 'plugins']);

function canonicalDataInner(inner) {
  const slash = inner.indexOf('/');
  if (slash < 0) {
    const low = inner.toLowerCase();
    if (low === 'globalgamemanagers' || low === 'globalgamemanagers.assets') return low;
    return inner;
  }
  const head = inner.slice(0, slash);
  const rest = inner.slice(slash + 1);
  const low = head.toLowerCase();
  if (low === 'managed') return `Managed/${rest}`;
  if (low === 'resources') return `Resources/${rest}`;
  return inner;
}

export function scanFileEntries(rootName, fileEntries) {
  // GOG ships two complete players. Only mount the x64 one, also accepted on its own.
  const prefix = 'windows_x64/';
  const hasPlayer = (dir) => fileEntries.some((e) => e.relPath.toLowerCase() === dir + EXE_NAME.toLowerCase());
  if (!hasPlayer('') && hasPlayer(prefix)) {
    fileEntries = fileEntries.filter((e) => e.relPath.toLowerCase().startsWith(prefix))
      .map(({ relPath, file }) => ({ relPath: relPath.slice(prefix.length), file }));
  }
  const byLower = new Map();
  for (const entry of fileEntries) {
    const low = entry.relPath.toLowerCase();
    if (byLower.has(low)) {
      throw new Error(`Folder "${rootName}" contains case-colliding files: ${byLower.get(low).relPath} and ${entry.relPath}.`);
    }
    byLower.set(low, entry);
  }

  if (!byLower.has(EXE_NAME.toLowerCase())) {
    if (byLower.has('globalgamemanagers')) {
      throw new Error(`You selected the inner "${DATA_DIR}" folder. Select its parent folder instead.`);
    }
    throw new Error(`${EXE_NAME} not found in "${rootName}". Select the Steam or GOG game folder.`);
  }

  const dataPrefixLower = `${DATA_DIR.toLowerCase()}/`;
  if (!byLower.has(`${dataPrefixLower}globalgamemanagers`)) {
    throw new Error(`Missing ${DATA_DIR}/globalgamemanagers: the install is incomplete.`);
  }
  for (const dll of ['Assembly-CSharp.dll', 'Assembly-CSharp-firstpass.dll', 'Rewired_Core.dll', 'Rewired_Windows_Lib.dll', 'UnityEngine.UI.dll']) {
    if (!byLower.has(`${dataPrefixLower}managed/${dll.toLowerCase()}`)) {
      throw new Error(`Missing ${DATA_DIR}/Managed/${dll}: the install is incomplete.`);
    }
  }

  const picked = [];
  for (const { relPath, file } of fileEntries) {
    const low = relPath.toLowerCase();
    if (low === EXE_NAME.toLowerCase()) {
      picked.push({ relPath: EXE_NAME, file });
      continue;
    }
    if (low.startsWith(dataPrefixLower)) {
      const inner = relPath.slice(dataPrefixLower.length);
      const firstSeg = inner.split('/', 1)[0].toLowerCase();
      if (EXCLUDED_DATA_DIRS.has(firstSeg)) continue;
      picked.push({ relPath: `${DATA_DIR}/${canonicalDataInner(inner)}`, file });
    }
  }
  return { picked, assembly: byLower.get(`${dataPrefixLower}managed/assembly-csharp.dll`).file };
}

// Routing checks that the selected Assembly-CSharp.dll matches a known Steam or GOG release.
// The unified open-source `base/` builds eboot.bin client-side for both stores.
export function selectBase(sha, routes) {
  const folder = routes && Object.hasOwn(routes, sha) ? routes[sha] : null;
  if (folder !== 'base') {
    throw new Error('Unsupported game files. Select an unmodified Steam build 1390163 or GOG 2.4.0.6 (windows_x64).');
  }
  return folder;
}
