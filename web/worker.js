// Mother Russia Bleeds browser builder: Pyodide Web Worker.
// Mounts the player's game folder read-only at /game via WORKERFS (so 2.7 GiB of .resS streams are never copied
// into browser RAM) and runs web/builder.py to extract script layouts, convert 5.3 -> 6000.3 data, build the Vita
// texture pack, generate cg-jobs.bin, expand first-use hints, compose LiveArea art, and pack TROPHY.TRP.
// Adapted from xob0t/rubinite-radical's web/worker.js (MIT, (c) 2026 xob0t).
import { encode } from './dxt.js';
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs';
import { bindWorkerApi, downloadBytes } from './worker_helpers.js';
import { PACKAGES, bufferWorkerReads, checkInstall, installPython, runBuild } from './pyrun.js?v=6';

const HINT = 'Stage the site with: python -I scripts/vita/stage_web.py';
const fetchBytes = (url) => downloadBytes(url, HINT);
let pyPromise = null;
let mounted = false;
let verified = null;
let verifiedMeta = null;

const scripts = new Map();
function python(sources) {
  pyPromise ??= (async () => {
    const py = await loadPyodide();
    bufferWorkerReads(py.FS.filesystems.WORKERFS);
    py.registerJsModule('mrb_dxt', { encode });
    await py.loadPackage(PACKAGES, { messageCallback() {} });
    await installPython(py, async (url) => {
      if (sources) return sources.get(url);
      const bytes = await fetchBytes(url);
      scripts.set(url, bytes);
      return bytes;
    });
    py.FS.mkdirTree('/out');
    return py;
  })().catch((e) => {
    pyPromise = null;
    throw e;
  });
  return pyPromise;
}

// files: [{ relPath, file }] inside the player's Mother Russia Bleeds folder ('/'-separated).
function mountGame(py, files) {
  const seenLower = new Set();
  for (const { relPath } of files) {
    const low = relPath.toLowerCase();
    if (seenLower.has(low)) {
      throw new Error(`Duplicate case-folded game file path: ${relPath}`);
    }
    seenLower.add(low);
  }
  if (mounted) {
    try { py.FS.unmount('/game'); } catch { /* not mounted */ }
  }
  py.FS.mkdirTree('/game');
  py.FS.mount(
    py.FS.filesystems.WORKERFS,
    { blobs: files.map(({ relPath, file }) => ({ name: relPath, data: file })) },
    '/game',
  );
  mounted = true;
}

// Each helper needs its own Python heap. Leave room for the tab, the final pack
// and the rest of the system. Use the original serial build on small machines.
function workerCount() {
  const cores = navigator.hardwareConcurrency || 1;
  const memory = navigator.deviceMemory || 4;
  return Math.max(1, Math.min(4, Math.floor(cores / 2), Math.floor(memory / 2)));
}

function clearOutput(py) {
  py.runPython('import shutil\nshutil.rmtree("/out", ignore_errors=True)');
  py.FS.mkdirTree('/out');
}

function writeOutputs(py, outputs) {
  for (const [path, bytes] of outputs) {
    py.FS.mkdirTree(path.slice(0, path.lastIndexOf('/')));
    py.FS.writeFile(path, bytes);
  }
}

function readHints(py, ec, pc) {
  return { engineClasses: py.FS.readFile(ec).buffer, persistentCalls: py.FS.readFile(pc).buffer };
}

class BuildFailure extends Error {}

async function prepareParts(py, files, { builder, inputs, layouts53, layouts6, packBuild }, log, progress) {
  const count = workerCount();
  if (count === 1) return 0;
  const batches = JSON.parse(builder.worker_batches(inputs, count));
  const workers = [];
  let converted = 0;
  const fractions = Array(count).fill(0);
  // Share the client-extracted script layouts (never any decryption key). Game files
  // are structured-cloned File handles, not copies of the 2.7 GiB streams.
  log(`Converting game data and packing textures with ${count} workers`);
  const start = performance.now();
  progress(0.06, 'Starting conversion workers');
  function run(index) {
    return new Promise((resolve, reject) => {
      const helper = new Worker(import.meta.url, { type: 'module' });
      workers.push(helper);
      helper.onerror = (event) => {
        event.preventDefault();
        reject(new Error(event.message || 'Worker stopped'));
      };
      helper.onmessageerror = () => reject(new Error('Could not read worker result'));
      helper.onmessage = ({ data }) => {
        if (data.event === 'line') {
          log(`Worker ${index + 1}: ${data.text}`);
        } else if (data.event === 'step') {
          fractions[index] = data.fraction;
          const done = fractions.reduce((a, b) => a + b, 0);
          const label = fractions.every((f) => f >= 0.25) ? 'Packing textures' : 'Converting game data';
          progress(0.06 + 0.82 * done / count, label);
        } else if (data.event === 'converted') {
          try {
            writeOutputs(py, data.outputs);
            if (++converted === count) {
              builder.prepare_converted(inputs, '/out', log, (ec, pc) => {
                const hints = readHints(py, ec, pc);
                self.postMessage({ event: 'hints', hints }, Object.values(hints));
              });
            }
          } catch (error) {
            reject(error);
          }
        } else if (data.result?.unavailable) {
          reject(new Error(data.result.unavailable));
        } else if (data.failure) {
          reject(new BuildFailure(data.failure));
        } else {
          helper.terminate();
          resolve(data.result.outputs);
        }
      };
      helper.postMessage({
        id: 1,
        fn: 'part',
        args: [files, layouts53, layouts6, packBuild, scripts, index, JSON.stringify(batches[index])],
      });
    });
  }
  try {
    const [parts] = await Promise.all([
      Promise.all(fractions.map((_, i) => run(i))),
      Promise.resolve().then(() => builder.prepare_art(inputs, '/out', log)),
    ]);
    while (parts.length) writeOutputs(py, parts.pop());
    log(`Converted and packed in ${((performance.now() - start) / 1000).toFixed(1)} s`);
    return count;
  } catch (error) {
    if (error instanceof BuildFailure || error?.type === 'Refused') throw error;
    log(`Parallel build stopped (${error.message}). Retrying with one worker.`);
    clearOutput(py);
    progress(0.06, 'Restarting conversion with one worker');
    return 0;
  } finally {
    for (const worker of workers) worker.terminate();
  }
}

const log = (text) => self.postMessage({ event: 'line', text });
const progress = (fraction, text) => self.postMessage({ event: 'step', fraction, text });

bindWorkerApi({
  async part(files, layouts53, layouts6, packBuild, sources, index, batchJson) {
    try {
      const py = await python(sources);
      mountGame(py, files);
      const builder = py.globals.get('builder');
      let l53Py, l6Py, l53Bytes, l6Bytes, pathsPy, paths;
      try {
        l53Py = py.toPy(layouts53);
        l6Py = py.toPy(layouts6);
        l53Bytes = l53Py.tobytes();
        l6Bytes = l6Py.tobytes();
        const onConverted = (converted) => {
          const outputs = converted.toJs().map(path => [path, py.FS.readFile(path)]);
          self.postMessage({ event: 'converted', outputs }, outputs.map(([, bytes]) => bytes.buffer));
        };
        pathsPy = builder.prepare_part('/game', l53Bytes, l6Bytes, packBuild, '/out', index, batchJson,
          log, progress, onConverted);
        paths = pathsPy.toJs();
      } finally {
        pathsPy?.destroy();
        l6Bytes?.destroy();
        l53Bytes?.destroy();
        l6Py?.destroy();
        l53Py?.destroy();
        builder?.destroy();
      }
      const outputs = paths.map((path) => [path, py.FS.readFile(path)]);
      return { outputs, transfer: outputs.map(([, bytes]) => bytes.buffer) };
    } catch (error) {
      if (error.type === 'Refused') throw error;
      return { unavailable: error.message || String(error) };
    }
  },

  async ping() {
    await python();
    return { ok: true };
  },

  async check(files, pinned, folder, archivePaths) {
    verified = null;
    verifiedMeta = null;
    const py = await python();
    mountGame(py, files);
    const verdict = await checkInstall(py, {
      fetchBytes: (path) => fetchBytes(`${folder}/${path}`),
      pinned,
      archivePaths,
      gameDir: '/game',
    });
    if (!verdict.ok) return verdict;
    verified = files;
    verifiedMeta = {
      buildName: verdict.build,
      packBuild: `web ${verdict.build}`,
    };
    return verdict;
  },

  async build() {
    if (!verified || !verifiedMeta) throw new Error('Select and verify the game folder first.');
    const py = await python();
    clearOutput(py);
    const res = await runBuild(py, {
      gameDir: '/game',
      buildName: verifiedMeta.buildName,
      packBuild: verifiedMeta.packBuild,
      log,
      progress,
      prepare: (shared) => prepareParts(py, verified, shared, log, progress),
    });
    const outputs = [];
    const game = [];
    const transfer = [];
    for (const [dst, kind, path] of res.entries) {
      if (kind === 'out') {
        const bytes = py.FS.readFile(path);
        outputs.push([dst, bytes.buffer]);
        transfer.push(bytes.buffer);
      } else {
        game.push([dst, path]);
      }
    }
    let aotHints = null;
    if (res.aot_hints) {
      aotHints = readHints(py, res.aot_hints.engine_classes, res.aot_hints.persistent_calls);
      transfer.push(...Object.values(aotHints));
    }
    clearOutput(py);
    return { summary: res.summary, outputs, game, aotHints, transfer };
  },
});
