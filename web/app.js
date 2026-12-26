// Mother Russia Bleeds PS Vita browser builder (Chrome / Edge / Chromium File System Access API).
// Builder flow adapted from xob0t/t2d-radical's web/app.js and encrypted-base pipeline from
// xob0t/rubinite-radical's web/app.js (MIT, (c) 2026 xob0t).
import { scanFileEntries, selectBase } from './install.js';
import { ZipStreamWriter } from './zip_stream.js';
import { readBaseChecked, sha256Hex } from './pyrun.js?v=5';
import { readBaseManifest, writeVpk } from './vpk.js?v=5';

const el = Object.fromEntries([...document.querySelectorAll('[id]')].map((n) => [n.id, n]));

const VPK_NAME = 'MotherRussiaBleeds.vpk';
const CHROMIUM_SUPPORTED = typeof window.showSaveFilePicker === 'function';
const REQUIRED_MANAGED_DLLS = [
  'Assembly-CSharp.dll',
  'Assembly-CSharp-firstpass.dll',
  'Rewired_Core.dll',
  'Rewired_Windows_Lib.dll',
  'UnityEngine.UI.dll',
];

// state: idle -> scanning -> (rejected | building -> (ready -> saving -> saved | failed))
const ui = {
  state: CHROMIUM_SUPPORTED ? 'idle' : 'unsupported',
  note: CHROMIUM_SUPPORTED
    ? null
    : ['err', 'This builder needs desktop Chrome, Edge, or another Chromium browser to stream the VPK to disk.'],
  step: [0, ''],
  started: 0,
  base: null,
  files: null,  // Map<lowerRelPath, File> of the selected Mother Russia Bleeds folder
  result: null, // { summary, outputs: [[vpkPath, ArrayBuffer]], game: [[vpkPath, relPath]] }
  log: [],
};

const MB = (bytes) => `${(bytes / 1048576).toFixed(bytes >= 100 * 1048576 ? 0 : 1)} MB`;

function clock(ms) {
  const t = Math.max(0, Math.floor(ms / 1000));
  const mm = String(Math.floor(t / 60) % 60).padStart(2, '0');
  const ss = String(t % 60).padStart(2, '0');
  return `${Math.floor(t / 3600)}:${mm}:${ss}`;
}

function accepting() {
  return ['idle', 'rejected', 'failed', 'saved'].includes(ui.state);
}

function setNote(node, value) {
  node.hidden = !value;
  if (value) {
    node.classList.toggle('err', value[0] === 'err');
    if (node.textContent !== value[1]) node.textContent = value[1];
  }
}

function renderProgress() {
  el.meter.value = ui.step[0];
  el.step.textContent = ui.step[1];
  const percent = Math.floor(el.meter.value * 100);
  el.counter.textContent = `${percent}% · ${clock(Date.now() - ui.started)}`;
}

function render() {
  const { state } = ui;
  const working = state === 'building' || state === 'saving';
  const icon = working ? 'favicon-rec.svg?v=2' : 'favicon.svg?v=2';
  if (!el.favicon.href.endsWith(icon)) el.favicon.href = icon;

  el.heading.textContent = {
    unsupported: 'Open in a desktop browser',
    idle: 'Build your VPK',
    scanning: 'Checking game files',
    rejected: 'Check your game folder',
    building: 'Building your VPK',
    ready: 'Ready to save',
    saving: 'Saving your VPK',
    saved: 'VPK saved',
    failed: 'Build failed',
  }[state];
  el.hint.hidden = state !== 'idle';
  setNote(el.status, ui.note);

  el.drop.hidden = !accepting();
  el['drop-label'].textContent = state === 'saved' ? 'Select another folder' : 'Select game folder';
  el['drag-hint'].hidden = !accepting() || state === 'saved';
  el.save.hidden = state !== 'ready' && state !== 'saved';
  el['save-label'].textContent = state === 'saved' ? 'Save another copy' : 'Save VPK';

  el.progress.hidden = !working;
  if (working) renderProgress();

  el['log-box'].hidden = ui.log.length === 0;
  el.log.textContent = ui.log.join('\n');
}

// --- worker bridge -----------------------------------------------------------------------------------------------

let worker = null;
const waiting = new Map();
let lastId = 0;
let stepRange = [0, 1];

function onWorkerMessage({ data }) {
  if (data.event === 'line') {
    ui.log.push(data.text);
  } else if (data.event === 'step') {
    const [lo, hi] = stepRange;
    ui.step = [lo + (hi - lo) * Math.max(0, Math.min(1, data.fraction)), data.text];
  } else {
    const entry = waiting.get(data.id);
    waiting.delete(data.id);
    if ('failure' in data) entry.reject(new Error(data.failure));
    else entry.resolve(data.result);
    return;
  }
  render();
}

function onWorkerCrash(event) {
  const reason = `The builder worker stopped (${event.message || 'out of memory?'}). `
    + 'Close other tabs and try again.';
  for (const { reject } of waiting.values()) reject(new Error(reason));
  waiting.clear();
  if (worker) worker.terminate();
  worker = null;
}

function call(fn, ...args) {
  if (!worker) {
    worker = new Worker('worker.js?v=5', { type: 'module' });
    worker.addEventListener('message', onWorkerMessage);
    worker.addEventListener('error', onWorkerCrash);
  }
  const id = ++lastId;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    worker.postMessage({ id, fn, args });
  });
}

let aotWorker = null;
const aotWaiting = new Map();
let aotLastId = 0;

function onAotMessage({ data }) {
  if (data.event === 'line') {
    ui.log.push(data.text);
  } else if (data.event === 'step') {
    const [lo, hi] = stepRange;
    ui.step = [lo + (hi - lo) * Math.max(0, Math.min(1, data.fraction)), data.text];
  } else {
    const entry = aotWaiting.get(data.id);
    aotWaiting.delete(data.id);
    if ('failure' in data) entry.reject(new Error(data.failure));
    else entry.resolve(data.result);
    return;
  }
  render();
}

function terminateAotWorker(reason = null) {
  if (aotWorker) {
    aotWorker.terminate();
    aotWorker = null;
  }
  if (reason && aotWaiting.size > 0) {
    for (const { reject } of aotWaiting.values()) reject(new Error(reason));
    aotWaiting.clear();
  }
}

function onAotCrash(event) {
  const reason = `The AOT compiler worker stopped (${event.message || 'out of memory?'}). `
    + 'Close other tabs and try again.';
  terminateAotWorker(reason);
}

function callAot(fn, payload, transfer = []) {
  // Always start a fresh AOT worker per build so .NET static state and Emscripten MEMFS never leak across retries.
  terminateAotWorker('Superseded by a new build.');
  aotWorker = new Worker('aot_mrb_worker.js?v=5', { type: 'module' });
  aotWorker.addEventListener('message', onAotMessage);
  aotWorker.addEventListener('error', onAotCrash);
  aotWorker.addEventListener('messageerror', () => terminateAotWorker('Could not read AOT compiler worker message.'));
  const id = ++aotLastId;
  return new Promise((resolve, reject) => {
    aotWaiting.set(id, { resolve, reject });
    aotWorker.postMessage({ id, fn, args: [payload] }, transfer);
  });
}

// --- folder scanning (webkitdirectory FileList + drag-and-drop FileSystemEntry) ----------------------------------
// Both APIs work on C:\Program Files (x86)\Steam\... without hitting showDirectoryPicker()'s system-files block.

function entriesFromFileList(fileList) {
  const files = [...fileList];
  if (!files.length) return null;
  const firstRel = (files[0].webkitRelativePath || files[0].name).replace(/\\/g, '/');
  const rootName = firstRel.includes('/') ? firstRel.split('/', 1)[0] : 'selected folder';
  const entries = [];
  for (const file of files) {
    const raw = (file.webkitRelativePath || file.name).replace(/\\/g, '/');
    const slash = raw.indexOf('/');
    const relPath = slash >= 0 ? raw.slice(slash + 1) : raw;
    if (relPath) entries.push({ relPath, file });
  }
  return { rootName, entries };
}

function readAllDirEntries(dirReader) {
  return new Promise((resolve, reject) => {
    const out = [];
    function next() {
      dirReader.readEntries((batch) => {
        if (!batch.length) resolve(out);
        else {
          out.push(...batch);
          next();
        }
      }, reject);
    }
    next();
  });
}

function entryToFile(fileEntry) {
  return new Promise((resolve, reject) => fileEntry.file(resolve, reject));
}

async function walkDroppedDir(dirEntry, prefix, out) {
  const children = await readAllDirEntries(dirEntry.createReader());
  for (const child of children) {
    const relPath = prefix ? `${prefix}/${child.name}` : child.name;
    if (child.isDirectory) {
      await walkDroppedDir(child, relPath, out);
    } else if (child.isFile) {
      out.push({ relPath, file: await entryToFile(child) });
    }
  }
}

async function loadBase(assembly) {
  const routes = await fetch('builds.json', { cache: 'no-cache' });
  if (!routes.ok) throw new Error('Could not load the supported builds. Reload the page.');
  let builds;
  try {
    builds = await routes.json();
  } catch (e) {
    throw new Error(`Invalid builds.json: ${e.message}`);
  }
  return loadManifest(selectBase(await sha256Hex(await assembly.arrayBuffer()), builds));
}

async function loadManifest(folder) {
  const res = await fetch(`${folder}/base-manifest.json`, { cache: 'no-cache' });
  if (!res.ok) {
    throw new Error(
      `Prebuilt Vita base manifest is missing (${folder}/base-manifest.json HTTP ${res.status}). `
      + 'Stage the site with: python -I scripts/vita/stage_web.py',
    );
  }
  let manifest;
  try {
    manifest = await res.json();
  } catch (e) {
    throw new Error(`Invalid ${folder}/base-manifest.json: ${e.message}`);
  }
  return { ...readBaseManifest(manifest), folder };
}

// --- build & save actions ----------------------------------------------------------------------------------------

async function startFromEntries(rootName, fileEntries) {
  if (!fileEntries || !fileEntries.length || !accepting()) return;
  Object.assign(ui, {
    state: 'scanning',
    note: ['', `Scanning "${rootName}". The first build also loads Pyodide and open-source Vita AOT tools.`],
    step: [0, ''],
    base: null,
    files: null,
    result: null,
    log: [],
  });
  render();

  let base;
  let picked;
  try {
    const install = scanFileEntries(rootName, fileEntries);
    picked = install.picked;
    base = await loadBase(install.assembly);
  } catch (e) {
    Object.assign(ui, { state: 'rejected', note: ['err', e.message] });
    render();
    return;
  }

  ui.log.push(`Vita base: ${base.titleId} · dn2cpp · browser AOT (Radical ${base.radicalSources.slice(0, 12)}...)`);
  ui.log.push(`Folder "${rootName}": ${picked.length} files mounted via WORKERFS`);
  ui.note = ['', 'Verifying your installation…'];
  render();

  let verdict;
  try {
    verdict = await call('check', picked, base.raw, base.folder);
  } catch (e) {
    verdict = { ok: false, error: e.message };
  }
  if (!verdict.ok) {
    Object.assign(ui, { state: 'rejected', note: ['err', verdict.error] });
    render();
    return;
  }

  ui.base = base;
  el.version.textContent = base.version;
  ui.files = new Map(picked.map((e) => [e.relPath.toLowerCase(), e.file]));
  ui.log.push(`Verified ${verdict.build}; building game data and compiling PS Vita eboot.bin locally`);

  Object.assign(ui, {
    state: 'building',
    note: ['ok', `${verdict.build} verified. Keep this tab open while game data and eboot.bin are built locally.`],
    step: [0.01, 'Starting Pyodide'],
    started: Date.now(),
  });
  const tick = setInterval(renderProgress, 250);
  render();

  try {
    // Phase 1: Pyodide converts data, packs textures, builds cg-jobs.bin, LiveArea, trophies & AOT reflection hints.
    stepRange = [0.0, 0.48];
    const pyRes = await call('build');

    // Phase 2: In-browser .NET 11 WASM + llvm.wasm compiles the player's own 5.3 Managed DLLs -> eboot.bin.
    stepRange = [0.48, 0.99];
    ui.step = [0.48, 'Preparing PS Vita AOT compiler'];
    render();

    const managedDlls = [];
    const aotTransfer = [];
    for (const dllName of REQUIRED_MANAGED_DLLS) {
      const rel = `mother russia bleeds_data/managed/${dllName.toLowerCase()}`;
      const file = ui.files.get(rel);
      if (!file) throw new Error(`Missing player assembly Mother Russia Bleeds_Data/Managed/${dllName}`);
      const buf = await file.arrayBuffer();
      managedDlls.push([dllName, buf]);
      aotTransfer.push(buf);
    }
    const persistentCalls = pyRes.aotHints ? pyRes.aotHints.persistentCalls : null;
    const engineClasses = pyRes.aotHints ? pyRes.aotHints.engineClasses : null;
    if (persistentCalls) aotTransfer.push(persistentCalls);
    if (engineClasses) aotTransfer.push(engineClasses);

    const aotRes = await callAot(
      'buildEboot',
      {
        baseFolder: base.folder,
        filesMap: base.files,
        aotSpec: base.aotToolchain,
        managedDlls,
        persistentCalls,
        engineClasses,
      },
      aotTransfer,
    );

    ui.result = {
      summary: pyRes.summary,
      outputs: [['eboot.bin', aotRes.eboot], ...pyRes.outputs],
      game: pyRes.game,
    };

    const baseTotal = base.vpkEntries.reduce((n, [, rel]) => n + base.files[rel].size, 0);
    const outTotal = ui.result.outputs.reduce((n, [, buf]) => n + buf.byteLength, 0);
    const gameTotal = ui.result.game.reduce((n, [, rel]) => {
      const f = ui.files.get(rel.toLowerCase());
      return n + (f ? f.size : 0);
    }, 0);
    const estBytes = baseTotal + outTotal + gameTotal;
    ui.log.push(
      `Build verified (eboot.bin ${MB(aotRes.eboot.byteLength)}, `
      + `${ui.result.summary.texture_pack.textures} textures, LiveArea and 34 trophies)`,
    );
    Object.assign(ui, {
      state: 'ready',
      step: [1, 'VPK ready'],
      note: ['ok', `${VPK_NAME} · About ${MB(estBytes)}`],
    });
  } catch (e) {
    Object.assign(ui, {
      state: 'failed',
      note: ['err', `${e.message} Select the game folder again to retry.`],
    });
  } finally {
    terminateAotWorker();
    stepRange = [0, 1];
    clearInterval(tick);
    render();
  }
}

async function fetchBase(path) {
  const res = await fetch(`${ui.base.folder}/${path}`, { cache: 'no-cache' });
  if (!res.ok) throw new Error(`Could not fetch ${ui.base.folder}/${path} (HTTP ${res.status}).`);
  return new Uint8Array(await res.arrayBuffer());
}

const readBase = (rel) => readBaseChecked(fetchBase, ui.base.files[rel]);

async function saveVpk() {
  if (!ui.result || !ui.base || !ui.files || ui.state === 'saving') return;
  let fileHandle;
  try {
    fileHandle = await window.showSaveFilePicker({
      suggestedName: VPK_NAME,
      types: [{ description: 'PS Vita Package (.vpk)', accept: { 'application/octet-stream': ['.vpk'] } }],
    });
  } catch (e) {
    if (e && e.name === 'AbortError') return;
    Object.assign(ui, { note: ['err', `Could not open save dialog: ${e.message}`] });
    render();
    return;
  }

  Object.assign(ui, {
    state: 'saving',
    step: [0, 'Verifying base files'],
    note: ['', `Writing ${fileHandle.name} to disk…`],
    started: Date.now(),
  });
  const tick = setInterval(renderProgress, 250);
  render();

  let writable = null;
  try {
    writable = await fileHandle.createWritable();
    const zip = new ZipStreamWriter(writable);
    const gameFiles = ui.result.game.map(([dst, rel]) => {
      const file = ui.files.get(rel.toLowerCase());
      if (!file) throw new Error(`Missing mounted game file: ${rel}`);
      return [dst, file];
    });
    const totalSize = await writeVpk(zip, {
      base: ui.base,
      readBase,
      outputs: ui.result.outputs.map(([dst, buf]) => [dst, new Uint8Array(buf)]),
      gameFiles,
      onStep: (fraction, text) => { ui.step = [fraction, text]; },
    });
    writable = null;

    ui.log.push(`Wrote ${fileHandle.name}: ${MB(totalSize)} (${zip.entries.length} entries)`);
    const hasCgJobs = Boolean(ui.base.files['cg-jobs.bin'])
      || ui.result.outputs.some(([dst]) => dst.toLowerCase() === 'cg-jobs.bin');
    Object.assign(ui, {
      state: 'saved',
      step: [1, 'Done'],
      note: ['ok', `${fileHandle.name} saved (${MB(totalSize)}). Copy it to ux0:VPK/ and install in VitaShell. ${
        hasCgJobs ? 'Install libshacccg.suprx before playing. The first launch prepares shaders.'
          : ui.base.files['shader-cache.bin'] ? 'Shaders are already compiled.' : 'This build needs libshacccg.suprx.'}`],
    });
  } catch (e) {
    if (writable) {
      try { await writable.abort(); } catch { /* ignore */ }
    }
    Object.assign(ui, {
      state: 'ready',
      note: ['err', `Failed to write VPK: ${e.message}. Click Save again to retry.`],
    });
  } finally {
    clearInterval(tick);
    render();
  }
}

// --- event wiring ------------------------------------------------------------------------------------------------

el.drop.addEventListener('click', () => {
  if (!accepting()) return;
  el['dir-input'].click();
});

el['dir-input'].addEventListener('change', async () => {
  const picked = entriesFromFileList(el['dir-input'].files);
  el['dir-input'].value = '';
  if (picked) await startFromEntries(picked.rootName, picked.entries);
});

el.save.addEventListener('click', () => { saveVpk(); });

let dragDepth = 0;
function setDragging(on) {
  document.body.classList.toggle('dragging', on);
}

document.addEventListener('dragenter', (e) => {
  if (!accepting() || ![...e.dataTransfer.types].includes('Files')) return;
  dragDepth += 1;
  setDragging(true);
});

document.addEventListener('dragleave', () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) setDragging(false);
});

document.addEventListener('dragover', (e) => e.preventDefault());

document.addEventListener('drop', async (e) => {
  e.preventDefault();
  dragDepth = 0;
  setDragging(false);
  if (!accepting()) return;
  const item = [...(e.dataTransfer.items || [])].find((it) => it.kind === 'file');
  const entry = item && typeof item.webkitGetAsEntry === 'function' ? item.webkitGetAsEntry() : null;
  if (!entry || !entry.isDirectory) {
    Object.assign(ui, { state: 'rejected', note: ['err', 'Drop the "Mother Russia Bleeds" folder itself, or click Select game folder.'] });
    render();
    return;
  }
  try {
    const collected = [];
    await walkDroppedDir(entry, '', collected);
    await startFromEntries(entry.name, collected);
  } catch (err) {
    Object.assign(ui, { state: 'rejected', note: ['err', err.message] });
    render();
  }
});

render();

loadManifest('base')
  .then((b) => { if (!ui.base) el.version.textContent = b.version; })
  .catch(() => {});
