// Mother Russia Bleeds browser builder: Pyodide setup, base verification/decryption, and build invocation.
// Adapted from xob0t/rubinite-radical's web/pyrun.js (MIT, (c) 2026 xob0t). Nothing here touches the DOM.
'use strict';
import { BaseCryptoError, deriveBaseKey, readBaseFile } from './base_crypto.js';

export const PACKAGES = ['numpy', 'pillow', 'lz4', 'brotli', 'attrs', 'fsspec'];

// All base files the Python builder reads, each verified against base-manifest.json.
// store/ holds the site's copies of Steam store images pinned by radical/livearea.json (plain).
export const PY_BASE_FILES = [
  'plan.json',
  'first-use.txt',
  'livearea.json',
  'steam-builds.json',
  'layouts-5.3.json',
  'layouts-6000.3.json',
  'RuntimeInitializeOnLoads.json',
  'ScriptingAssemblies.json',
  'app.info',
  'trophies.json',
  'trophy_icons.zip',
];

// Plain base files installed before deriving the decryption key from the player's Steam Managed/*.dll files.
// plan.json, first-use.txt, layouts-*.json, and U2 metadata JSONs are served encrypted (docs/web-builder.md).
export const PY_PLAIN_BASE_FILES = [
  'steam-builds.json',
  'livearea.json',
  'trophies.json',
  'trophy_icons.zip',
];

// Game-derived base files that MUST be served encrypted and decrypted with the player's key.
export const PY_ENCRYPTED_BASE_FILES = PY_BASE_FILES.filter((n) => !PY_PLAIN_BASE_FILES.includes(n));
const PY_ENCRYPTED_SET = new Set(PY_ENCRYPTED_BASE_FILES);

export const STORE_DIR = 'store/';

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

// Writes `names` (and optionally all `store/` images) from base-manifest.json into /base, verifying each file's
// size/SHA-256 and decrypting encrypted entries with `master` (derived from the player's Steam Managed DLLs).
export async function installBase(py, fetchBytes, pinned, { names = PY_BASE_FILES, master = null, store = false } = {}) {
  py.FS.mkdirTree('/base');
  const files = Object.fromEntries((pinned.files || []).map((e) => [e.path, e]));
  const storeFiles = store ? Object.keys(files).filter((rel) => rel.startsWith(STORE_DIR)).sort() : [];
  if (store && !storeFiles.length) {
    throw new Error(`base-manifest.json lists no ${STORE_DIR} images; the site is incomplete.`);
  }
  const inputs = await Promise.all([...names, ...storeFiles].map(async (rel) => {
    const spec = files[rel];
    if (!spec) throw new Error(`base-manifest.json doesn't list ${rel}; the site is incomplete.`);
    if (PY_ENCRYPTED_SET.has(rel) && !spec.encrypted) {
      throw new Error(`base-manifest.json serves ${rel} unencrypted; the site needs staging again.`);
    }
    const bytes = spec.encrypted
      ? await readBaseFile((p) => fetchBytes(`base/${p}`), spec, master)
      : await checked(await fetchBytes(`base/${rel}`), spec, `base/${rel}`);
    return [rel, bytes];
  }));
  for (const [rel, bytes] of inputs) writeFsFile(py, `/base/${rel}`, bytes);
}

// Checks the player's mounted Steam install against steam-builds.json, derives the base decryption key from its
// shipped Managed/*.dll files, and decrypts the remaining base files into /base.
export async function checkInstall(py, { fetchBytes, pinned, gameDir, readKeyFile }) {
  await installBase(py, fetchBytes, pinned, { names: PY_PLAIN_BASE_FILES, store: true });
  const verdict = py.globals.get('builder').inspect(gameDir, '/base/steam-builds.json', pinned.build)
    .toJs({ dict_converter: Object.fromEntries });
  if (!verdict.ok) return verdict;
  try {
    const key = await deriveBaseKey(pinned.encryption, readKeyFile);
    await installBase(py, fetchBytes, pinned, {
      names: PY_ENCRYPTED_BASE_FILES,
      master: key,
    });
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
    return 'This site needs the supported Steam build of Mother Russia Bleeds: your copy\'s game code doesn\'t unlock '
      + 'its Vita base (it is built from, and encrypted with, that build). Verify the game files in Steam and try again.';
  }
  return `The site's Vita base didn't decrypt (${(err && err.message) || err}): a file changed or got damaged on the `
    + 'server, or this site needs the supported Steam build of Mother Russia Bleeds. Reload the page and try again.';
}

// Keep the checked Python inputs alive while the helpers convert the files.
export async function runBuild(py, { gameDir, log, progress, prepare }) {
  const builder = py.globals.get('builder');
  let inputs, result;
  try {
    inputs = builder.check_inputs(gameDir, '/base', log, progress);
    const parts = await prepare();
    const finishProgress = parts ? (f, text) => progress(0.90 + 0.10 * f, text) : progress;
    result = builder.finish_build(inputs, '/out', log, finishProgress, parts);
    return result.toJs({ dict_converter: Object.fromEntries });
  } finally {
    result?.destroy();
    inputs?.destroy();
    builder.destroy();
  }
}
