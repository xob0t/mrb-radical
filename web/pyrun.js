// Mother Russia Bleeds browser builder: Pyodide setup, open-source base verification, and build invocation.
// Zero encrypted files or decryption keys: all base files are SHA-256-verified open-source artifacts.
// Adapted from xob0t/rubinite-radical's web/pyrun.js (MIT, (c) 2026 xob0t). Nothing here touches the DOM.
'use strict';
import { validateDeclaredCg } from './vpk.js?v=5';

export const PACKAGES = ['numpy', 'pillow', 'lz4', 'brotli', 'attrs', 'fsspec'];

// Plain open-source / zero-IP base files the Python builder reads.
export const PY_PLAIN_BASE_FILES = [
  'builds.json',
  'livearea.json',
  'trophies.json',
  'trophy_icons.zip',
  'first-use-hints.json',
  'builtin-cg.json',
  'typetrees/6000.3.23f1.bin',
];

export const PY_BASE_FILES = [...PY_PLAIN_BASE_FILES];
export const STORE_DIR = 'store/';
export const CG_DIR = 'cg/';

export async function sha256Hex(bytes) {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function checked(bytes, spec, what) {
  if (bytes.byteLength !== spec.size) {
    throw new Error(`${what} changed on the server (${bytes.byteLength} != ${spec.size} bytes). Reload the page.`);
  }
  const got = await sha256Hex(bytes);
  if (got !== spec.sha256) {
    throw new Error(`${what} SHA-256 ${got.slice(0, 12)}... isn't the pinned ${spec.sha256.slice(0, 12)}.... Reload the page.`);
  }
  return bytes;
}

function writeFsFile(py, fullPath, bytes) {
  const slash = fullPath.lastIndexOf('/');
  if (slash > 0) py.FS.mkdirTree(fullPath.slice(0, slash));
  py.FS.writeFile(fullPath, bytes);
}

// Loads the port's Python scripts (py/files.json) and pure-Python UnityPy/tpk_ar bundle into /py,
// then calls builder.setup() so texture_codecs.py stands in for etcpak and texture2ddecoder.
export async function installPython(py, fetchBytes) {
  const listing = JSON.parse(new TextDecoder().decode(await fetchBytes('py/files.json')));
  py.FS.mkdirTree('/py');
  await Promise.all(listing.files.map(async (f) => {
    const bytes = await checked(await fetchBytes(`py/${f.path}`), f, `py/${f.path}`);
    if (f.path === 'packages.zip') {
      py.unpackArchive(bytes, 'zip', { extractDir: '/py' });
    } else {
      writeFsFile(py, `/py/${f.path}`, bytes);
    }
  }));
  py.runPython('import sys\nsys.path.insert(0, "/py")\nimport builder\nbuilder.setup()');
  return listing.packages;
}

// Writes plain base files (plus `store/` images and `cg/` Cg shader sources) from base-manifest.json into /base,
// verifying each file's size and SHA-256.
export async function installBase(py, fetchBytes, pinned, {
  names = PY_PLAIN_BASE_FILES,
  store = false,
  cg = false,
} = {}) {
  py.FS.mkdirTree('/base');
  const files = Object.fromEntries((pinned.files || []).map((e) => [e.path, e]));
  const storeFiles = store ? Object.keys(files).filter((rel) => rel.startsWith(STORE_DIR)).sort() : [];
  if (store && !storeFiles.length) {
    throw new Error(`base-manifest.json lists no ${STORE_DIR} images; the site is incomplete.`);
  }
  const cgFiles = cg ? Object.keys(files).filter((rel) => rel.startsWith(CG_DIR)).sort() : [];
  if (cg && !cgFiles.length) {
    throw new Error(`base-manifest.json lists no ${CG_DIR} shader sources; the site is incomplete.`);
  }
  const all = [...new Set([...names, ...storeFiles, ...cgFiles])];
  const inputs = await Promise.all(all.map(async (rel) => {
    const spec = files[rel];
    if (!spec) throw new Error(`base-manifest.json doesn't list ${rel}; the site is incomplete.`);
    if (spec.encrypted) throw new Error(`base-manifest.json unexpectedly marks ${rel} encrypted.`);
    const bytes = await checked(await fetchBytes(rel), spec, rel);
    return [rel, bytes];
  }));
  if (cg) {
    const cgManifestEntry = inputs.find(([rel]) => rel === 'cg/cg-programs.txt');
    if (!cgManifestEntry) throw new Error('base-manifest.json is missing cg/cg-programs.txt.');
    validateDeclaredCg({ files }, new TextDecoder().decode(cgManifestEntry[1]));
  }
  for (const [rel, bytes] of inputs) writeFsFile(py, `/base/${rel}`, bytes);
}

// Checks the player's mounted install against the pinned Steam & GOG builds in /base/builds.json.
export async function checkInstall(py, { fetchBytes, pinned, gameDir }) {
  await installBase(py, fetchBytes, pinned, { names: PY_PLAIN_BASE_FILES, store: true, cg: true });
  const builder = py.globals.get('builder');
  let verdictPy, verdict;
  try {
    verdictPy = builder.inspect(gameDir, '/base/builds.json');
    verdict = verdictPy.toJs({ dict_converter: Object.fromEntries });
  } finally {
    verdictPy?.destroy();
    builder?.destroy();
  }
  return verdict;
}

// Reads and SHA-256-verifies one plain open-source base entry for VPK streaming.
export async function readBaseChecked(fetchBase, entry) {
  if (!entry || entry.encrypted) {
    throw new Error(`Unexpected encrypted base entry ${entry && entry.path}.`);
  }
  const bytes = await fetchBase(entry.path);
  return checked(bytes, entry, entry.path);
}

// Keep the checked Python inputs alive while the helpers convert the files.
export async function runBuild(py, { gameDir, buildName, packBuild, log, progress, prepare }) {
  const builder = py.globals.get('builder');
  let inputs, l53Proxy, l6Proxy, result;
  try {
    inputs = builder.check_inputs(gameDir, '/base', log, progress, buildName, packBuild);
    l53Proxy = inputs.get(6);
    l6Proxy = inputs.get(7);
    const layouts53 = l53Proxy.toJs();
    const layouts6 = l6Proxy.toJs();
    const effectivePackBuild = inputs.get(5);
    const parts = await prepare({ layouts53, layouts6, packBuild: effectivePackBuild });
    const finishProgress = parts ? (f, text) => progress(0.88 + 0.12 * f, text) : progress;
    result = builder.finish_build(inputs, '/out', log, finishProgress, parts);
    return result.toJs({ dict_converter: Object.fromEntries });
  } finally {
    result?.destroy();
    l6Proxy?.destroy();
    l53Proxy?.destroy();
    inputs?.destroy();
    builder?.destroy();
  }
}
