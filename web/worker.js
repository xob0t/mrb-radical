// Mother Russia Bleeds browser builder: Pyodide Web Worker.
// Mounts the player's Steam folder read-only at /game via WORKERFS (so 2.7 GiB of .resS streams are never copied
// into browser RAM) and runs web/builder.py to convert 5.3 -> 6000.3 data, build the Vita texture pack, compose
// LiveArea art, and pack TROPHY.TRP. Generic RPC comes from Radical's tools/web-builder/worker_helpers.js.
// Adapted from xob0t/rubinite-radical's web/worker.js (MIT, (c) 2026 xob0t).
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs';
import { bindWorkerApi, downloadBytes } from './worker_helpers.js';
import { PACKAGES, checkInstall, installPython, runBuild } from './pyrun.js';

const HINT = 'Stage the site with: python -I scripts/vita/stage_web.py';
const fetchBytes = (url) => downloadBytes(url, HINT);
let pyPromise = null;
let mounted = false;
let verified = null;

function python() {
  pyPromise ??= (async () => {
    const py = await loadPyodide();
    await py.loadPackage(PACKAGES, { messageCallback() {} });
    await installPython(py, fetchBytes);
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

bindWorkerApi({
  async ping() {
    await python();
    return { ok: true };
  },

  async check(files, pinned) {
    verified = null;
    const py = await python();
    mountGame(py, files);
    const byLower = new Map(files.map(({ relPath, file }) => [relPath.toLowerCase(), file]));
    const verdict = await checkInstall(py, {
      fetchBytes,
      pinned,
      gameDir: '/game',
      readKeyFile: async (rel) => {
        const file = byLower.get(rel.toLowerCase());
        return file ? new Uint8Array(await file.arrayBuffer()) : null;
      },
    });
    if (!verdict.ok) return verdict;
    verified = verdict.build;
    const key = verdict.key.slice().buffer;
    return { ...verdict, key, transfer: [key] };
  },

  async build() {
    if (!verified) throw new Error('Select and verify the game folder first.');
    const py = await python();
    const log = (text) => self.postMessage({ event: 'line', text });
    const res = runBuild(py, {
      gameDir: '/game',
      log,
      progress: (fraction, text) => self.postMessage({ event: 'step', fraction, text }),
    });
    const outputs = [];
    const game = [];
    const transfer = [];
    for (const [dst, kind, path] of res.entries) {
      if (kind === 'out') {
        const bytes = py.FS.readFile(path);
        const copy = new Uint8Array(bytes.byteLength);
        copy.set(bytes);
        outputs.push([dst, copy.buffer]);
        transfer.push(copy.buffer);
      } else {
        game.push([dst, path]);
      }
    }
    py.runPython('import shutil\nshutil.rmtree("/out", ignore_errors=True)');
    py.FS.mkdirTree('/out');
    return { summary: res.summary, outputs, game, transfer };
  },
});
