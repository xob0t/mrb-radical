// Mother Russia Bleeds browser builder: Pyodide setup, base verification/decryption, and build invocation.
// Adapted from xob0t/rubinite-radical's web/pyrun.js (MIT, (c) 2026 xob0t). Nothing here touches the DOM.
'use strict';
import { BaseCryptoError, deriveBaseKey, readBaseFile } from './base_crypto.js';

export const PACKAGES = ['numpy', 'pillow', 'lz4', 'brotli', 'attrs', 'fsspec'];

// Plain open-source / zero-IP base files the Python builder reads (zero encrypted files go into Pyodide).
export const PY_PLAIN_BASE_FILES = [
  'steam-builds.json',
  'livearea.json',
  'trophies.json',
  'trophy_icons.zip',
  'first-use-hints.json',
  'builtin-cg.json',
];

export const PY_BASE_FILES = [...PY_PLAIN_BASE_FILES];
export const PY_ENCRYPTED_BASE_FILES = [];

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

// Writes plain base files (and `store/` images + `cg/` Cg shader sources) from base-manifest.json into /base,
// verifying each file's size and SHA-256.
export async function installBase(py, fetchBytes, pinned, {
  names = PY_PLAIN_BASE_FILES,
  master = null,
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
    const bytes = spec.encrypted
      ? await readBaseFile(fetchBytes, spec, master)
      : await checked(await fetchBytes(rel), spec, rel);
    return [rel, bytes];
  }));
  for (const [rel, bytes] of inputs) writeFsFile(py, `/base/${rel}`, bytes);
}

// Checks the player's mounted install against steam-builds.json and derives/verifies the eboot decryption key
// from its shipped Managed/*.dll files.
export async function checkInstall(py, { fetchBytes, pinned, gameDir, readKeyFile }) {
  await installBase(py, fetchBytes, pinned, { names: PY_PLAIN_BASE_FILES, store: true, cg: true });
  const builder = py.globals.get('builder');
  let verdictPy, verdict;
  try {
    verdictPy = builder.inspect(gameDir, '/base/steam-builds.json', pinned.build);
    verdict = verdictPy.toJs({ dict_converter: Object.fromEntries });
  } finally {
    verdictPy?.destroy();
    builder?.destroy();
  }
  if (!verdict.ok) return verdict;
  try {
    const key = await deriveBaseKey(pinned.encryption, readKeyFile);
    return { ...verdict, key };
  } catch (e) {
    if (e instanceof BaseCryptoError) return { ok: false, error: baseCryptoMessage(e) };
    throw e;
  }
}

// Reads and verifies (plus decrypts if encrypted) one base entry for VPK streaming.
export async function readBaseChecked(fetchBase, entry, key) {
  try {
    return await readBaseFile(fetchBase, entry, key);
  } catch (e) {
    if (e instanceof BaseCryptoError) throw new Error(baseCryptoMessage(e));
    throw e;
  }
}

export function baseCryptoMessage(err) {
  const kind = typeof err === 'string' ? err : err && err.kind;
  if (kind === 'wrong-key') {
    return 'The game files do not match the selected Vita base. Verify your installation and try again.';
  }
  return `The Vita base failed to decrypt (${(err && err.message) || err}). Reload the page and try again.`;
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
