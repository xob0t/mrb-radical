// Mother Russia Bleeds browser builder: Pyodide setup, open-source base verification, and build invocation.
// Zero encrypted files or decryption keys: all base files are SHA-256-verified open-source artifacts.
// Adapted from xob0t/rubinite-radical's web/pyrun.js (MIT, (c) 2026 xob0t). Nothing here touches the DOM.
'use strict';
import { validateDeclaredCg } from './vpk.js?v=6';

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
  return inputs;
}

// Checks the player's mounted install against the pinned Steam & GOG builds in /base/builds.json.
export async function checkInstall(py, { fetchBytes, pinned, gameDir, archivePaths }) {
  const inputs = await installBase(py, fetchBytes, pinned, {
    names: [...PY_PLAIN_BASE_FILES, ...archivePaths], store: true, cg: true,
  });
  const builder = py.globals.get('builder');
  let verdictPy, verdict;
  try {
    verdictPy = builder.inspect(gameDir, '/base/builds.json');
    verdict = verdictPy.toJs({ dict_converter: Object.fromEntries });
  } finally {
    verdictPy?.destroy();
    builder?.destroy();
  }
  // Reuse the verified shader, schema and fixed entries for every save.
  const verified = new Map(inputs);
  const archiveBase = archivePaths.map(rel => [rel, verified.get(rel)]);
  return { ...verdict, archiveBase };
}

function attachCoordinatorWorker(worker, { onLine = () => {}, onStep = () => {}, onHints = () => {} } = {}) {
  const waiting = new Map();
  let lastId = 0;
  let dead = false;

  function failAll(reason) {
    if (dead) return;
    dead = true;
    const err = new Error(reason);
    for (const { reject } of waiting.values()) reject(err);
    waiting.clear();
    try { worker.terminate(); } catch { /* ignore */ }
  }

  worker.addEventListener('message', ({ data }) => {
    if (dead) return;
    if (!data || typeof data !== 'object') {
      failAll('The builder received a malformed worker message. Close other tabs and try again.');
      return;
    }
    if (data.event === 'line') {
      onLine(data.text);
    } else if (data.event === 'step') {
      onStep(data.fraction, data.text);
    } else if (data.event === 'hints') {
      onHints(data.hints);
    } else if (data.event === 'messageerror') {
      failAll(`The builder could not read the request (${data.error || 'messageerror'}). Close other tabs and try again.`);
    } else {
      const entry = waiting.get(data.id);
      if (!entry) return;
      waiting.delete(data.id);
      if ('failure' in data) entry.reject(new Error(data.failure));
      else entry.resolve(data.result);
    }
  });
  worker.addEventListener('messageerror', () => {
    failAll('The builder could not read the worker result. Close other tabs and try again.');
  });
  worker.addEventListener('error', (event) => {
    failAll(`The builder stopped (${(event && event.message) || 'out of memory?'}). Close other tabs and try again.`);
  });

  return {
    call(fn, args, transfer = []) {
      if (dead) return Promise.reject(new Error('The builder worker stopped. Try again.'));
      const id = ++lastId;
      return new Promise((resolve, reject) => {
        waiting.set(id, { resolve, reject });
        try {
          worker.postMessage({ id, fn, args }, transfer);
        } catch (err) {
          waiting.delete(id);
          reject(err instanceof Error ? err : new Error(String(err)));
        }
      });
    },
    terminate() {
      failAll('The builder worker was stopped.');
    },
  };
}

const REQUIRED_MANAGED_DLLS = [
  'Assembly-CSharp.dll',
  'Assembly-CSharp-firstpass.dll',
  'Rewired_Core.dll',
  'Rewired_Windows_Lib.dll',
  'UnityEngine.UI.dll',
];

export function createBuildWorkers({ onLine, onStep }) {
  let data = 0;
  let compile = 0;
  let aot = null;
  let resolveHints;
  const earlyHints = new Promise(resolve => { resolveHints = resolve; });

  function create(script, isAot) {
    return attachCoordinatorWorker(new Worker(script, { type: 'module' }), {
      onLine,
      onHints: resolveHints,
      onStep(fraction, text) {
        const f = Math.max(0, Math.min(1, fraction || 0));
        if (isAot) compile = Math.max(compile, f);
        else data = Math.max(data, f);
        onStep(0.48 * data + 0.51 * compile, text);
      },
    });
  }

  const py = create('worker.js?v=6', false);

  async function translate(base, files, packing) {
    const client = create('aot_mrb_worker.js?v=6', true);
    aot = client;
    try {
      // Helpers send hints as soon as conversion finishes. A serial retry
      // returns them with its final result. Subscribe after worker startup
      // so a failed constructor cannot leave a rejected promise unobserved.
      const hints = Promise.race([earlyHints, packing.then(res => res.aotHints)]);
      const dlls = REQUIRED_MANAGED_DLLS.map(async name => {
        const file = files.get(`mother russia bleeds_data/managed/${name.toLowerCase()}`);
        if (!file) throw new Error(`Missing player assembly Mother Russia Bleeds_Data/Managed/${name}`);
        return [name, await file.arrayBuffer()];
      });
      const [roots, managedDlls] = await Promise.all([
        hints, Promise.all(dlls), client.call('prepareManaged', [{
          baseFolder: base.folder, filesMap: base.files, aotSpec: base.aotToolchain,
        }]),
      ]);
      const transfer = [...managedDlls.map(([, buf]) => buf), ...Object.values(roots)];
      return await client.call('buildManaged', [{ managedDlls, ...roots }], transfer);
    } finally {
      client.terminate();
    }
  }

  return {
    check: (picked, base) => py.call('check', [picked, base.raw, base.folder, base.vpkEntries.map(([, rel]) => rel)]),
    async build(base, files) {
      const packing = py.call('build', []).finally(() => py.terminate());
      let pyRes, sources;
      if (navigator.deviceMemory >= 8 && navigator.hardwareConcurrency >= 8) {
        [pyRes, sources] = await Promise.all([packing, translate(base, files, packing)]);
      } else {
        pyRes = await packing;
        sources = await translate(base, files, packing);
      }
      // Release both large WASM heaps before allocating the Clang pool.
      aot = create('aot_mrb_worker.js?v=6', true);
      const { generatedH, cppFiles, headersGz, sdkGz, llvmGz, vecWasm } = sources;
      const buffers = [generatedH, ...cppFiles.values(), headersGz, sdkGz, llvmGz, vecWasm];
      const aotRes = await aot.call('buildEboot', [sources], buffers.map(bytes => bytes.buffer));
      return { pyRes, aotRes };
    },
    terminate() {
      py.terminate();
      aot?.terminate();
    },
  };
}

// UnityPy seeks between small metadata and object records. WORKERFS normally
// performs a synchronous FileReader request per read, including tiny lookups.
// Cache one window per recently read File, bounded independently in each worker.
export function bufferWorkerReads(fs, pageSize = 512 * 1024, maxFiles = 16) {
  const ops = fs.stream_ops;
  const read = ops.read;
  const windows = new Map();
  ops.read = function (stream, buffer, offset, length, position) {
    const file = stream.node.contents;
    if (!length || position >= file.size) return 0;
    if (length >= pageSize) return read.call(this, stream, buffer, offset, length, position);
    const count = Math.min(length, file.size - position);
    let page = windows.get(file);
    if (!page || position < page.start || position + count > page.start + page.bytes.length) {
      const bytes = new Uint8Array(Math.min(pageSize, file.size - position));
      const n = read.call(this, stream, bytes, 0, bytes.length, position);
      if (n !== bytes.length) throw new Error('Could not read the selected game file.');
      page = { start: position, bytes };
    }
    windows.delete(file);
    windows.set(file, page);
    if (windows.size > maxFiles) windows.delete(windows.keys().next().value);
    const start = position - page.start;
    buffer.set(page.bytes.subarray(start, start + count), offset);
    return count;
  };
}

// Keep the checked Python inputs alive while the helpers convert the files.
export async function runBuild(py, { gameDir, buildName, packBuild, log, progress, prepare }) {
  const builder = py.globals.get('builder');
  let inputs, l53Proxy, l6Proxy, result;
  try {
    inputs = builder.check_inputs(gameDir, '/base', log, progress, buildName, packBuild);
    l53Proxy = inputs.layouts_53;
    l6Proxy = inputs.layouts_6000;
    const layouts53 = l53Proxy.toJs();
    const layouts6 = l6Proxy.toJs();
    const effectivePackBuild = inputs.pack_build;
    const parts = await prepare({ builder, inputs, layouts53, layouts6, packBuild: effectivePackBuild });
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
