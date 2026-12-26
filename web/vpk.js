// Mother Russia Bleeds browser builder: VPK manifest validation and entry streaming order.
// 100% open-source, zero-encryption format 3 base: eboot.bin, converted data, texture pack,
// cg-jobs.bin, LiveArea art, and TROPHY.TRP are all generated client-side in the browser.
// Adapted from xob0t/rubinite-radical's web/vpk.js (MIT, (c) 2026 xob0t). Nothing here touches the DOM.
'use strict';

// Open-source base files copied into the VPK as-is (eboot.bin is compiled client-side in-browser).
const BASE_FIXED = [
  ['sce_sys/param.sfo', 'param.sfo'],
  ['radical-game.txt', 'radical-game.txt'],
];

const REQUIRED_PLAIN_BASE = [
  'param.sfo',
  'radical-game.txt',
  'version.txt',
  'builds.json',
  'builtin-cg.json',
  'first-use-hints.json',
  'cg/cg-programs.txt',
  'typetrees/6000.3.23f1.bin',
  'livearea.json',
  'trophies.json',
  'trophy_icons.zip',
  'aot/sources.tar.gz',
  'aot/unity-6000.tar.gz',
  'aot/bcl-win-11.tar.gz',
  'aot/headers.tar.gz',
  'aot/sdk.tar.gz',
  'aot/llvm.wasm.gz',
  'aot/vita-elf-create.wasm',
];

const ALLOWED_PLAIN_EXACT = new Set([
  'param.sfo',
  'radical-game.txt',
  'version.txt',
  'builds.json',
  'builtin-cg.json',
  'first-use-hints.json',
  'livearea.json',
  'trophies.json',
  'trophy_icons.zip',
]);

// Game-derived or legacy encrypted files must never be hosted in the open-source base.
const FORBIDDEN_BASE_FILES = new Set([
  'eboot.bin',
  'eboot.bin.enc',
  'plan.json',
  'first-use.txt',
  'layouts-5.3.json',
  'layouts-6000.3.json',
  'runtimeinitializeonloads.json',
  'scriptingassemblies.json',
  'app.info',
  'cg-jobs.bin',
  'shader-cache.bin',
]);

function isAllowedBasePath(path) {
  if (ALLOWED_PLAIN_EXACT.has(path)) return true;
  if (path.startsWith('cg/') || path.startsWith('typetrees/') || path.startsWith('aot/')) return true;
  if (path.startsWith('store/') && !path.slice('store/'.length).includes('/')) return true;
  return false;
}

export function readBaseManifest(manifest) {
  if (!manifest || manifest.format !== 3 || manifest.aot_mode !== 'browser'
    || manifest.aot_backend !== 'dn2cpp' || manifest.layout !== 'app0'
    || !Array.isArray(manifest.files)) {
    throw new Error('base/base-manifest.json is incomplete or not a format 3 open-source browser-AOT base; '
      + 're-stage the site with python -I scripts/vita/stage_web.py.');
  }
  if (manifest.encryption) {
    throw new Error('base/base-manifest.json must not declare encrypted files in format 3 browser-AOT mode.');
  }
  if (manifest.title_id !== 'MRBR00001') {
    throw new Error(`base/base-manifest.json has unexpected title_id ${manifest.title_id}.`);
  }
  const files = {};
  const seenLower = new Set();
  for (const e of manifest.files) {
    if (!e || typeof e.path !== 'string' || !e.path || typeof e.size !== 'number'
      || !Number.isInteger(e.size) || e.size < 0 || typeof e.sha256 !== 'string'
      || !/^[0-9a-f]{64}$/.test(e.sha256)) {
      throw new Error('base/base-manifest.json has a malformed file entry.');
    }
    if (e.encrypted) {
      throw new Error(`base/base-manifest.json must not contain encrypted entry ${e.path}.`);
    }
    const low = e.path.toLowerCase();
    if (seenLower.has(low)) {
      throw new Error(`base/base-manifest.json has a duplicate entry for ${e.path}.`);
    }
    seenLower.add(low);
    if (low.endsWith('.enc') || low.startsWith('il2cpp_data/') || low.startsWith('shader-cache')
      || FORBIDDEN_BASE_FILES.has(low)) {
      throw new Error(`base/base-manifest.json contains forbidden game-derived file ${e.path}.`);
    }
    if (!isAllowedBasePath(e.path)) {
      throw new Error(`base/base-manifest.json serves unlisted path ${e.path}.`);
    }
    files[e.path] = e;
  }

  for (const rel of REQUIRED_PLAIN_BASE) {
    if (!files[rel]) throw new Error(`base/base-manifest.json doesn't list required ${rel}.`);
  }
  if (!Object.keys(files).some((p) => p.startsWith('aot/mrb-aot-wasm/_framework/'))) {
    throw new Error('base/base-manifest.json is missing aot/mrb-aot-wasm/_framework/ runtime files.');
  }

  const extra = Object.keys(files)
    .filter((p) => p.startsWith('cg/') || p.startsWith('typetrees/'))
    .sort()
    .map((p) => [p, p]);
  const vpkEntries = [...BASE_FIXED, ...extra];

  return {
    titleId: manifest.title_id,
    radicalSources: (manifest.provenance && manifest.provenance.radical_sources) || '',
    aotToolchain: manifest.aot_toolchain || null,
    version: (manifest.web && manifest.web.version) || '',
    vpkEntries,
    files,
    raw: manifest,
  };
}

// Streams the self-contained VPK: verified open-source base files, then browser-built
// eboot.bin / data / LiveArea / trophies / cg-jobs, then untouched player audio streams (.resource).
export async function writeVpk(zip, { base, readBase, outputs, gameFiles, onStep = () => {} }) {
  const seenVpkLower = new Set();
  for (const list of [base.vpkEntries, outputs, gameFiles]) {
    for (const [dst] of list) {
      if (typeof dst !== 'string' || !dst) {
        throw new Error('VPK entry has an empty path.');
      }
      const low = dst.toLowerCase();
      if (seenVpkLower.has(low)) {
        throw new Error(`Duplicate VPK entry path (case-insensitive collision): ${dst}`);
      }
      seenVpkLower.add(low);
    }
  }
  if (!seenVpkLower.has('eboot.bin')) {
    throw new Error('VPK is missing browser-compiled eboot.bin.');
  }
  const total = base.vpkEntries.reduce((n, [, rel]) => n + base.files[rel].size, 0)
    + outputs.reduce((n, [, b]) => n + b.byteLength, 0)
    + gameFiles.reduce((n, [, f]) => n + f.size, 0);
  let done = 0;
  const step = (text) => onStep(Math.min(0.99, done / Math.max(1, total)), text);
  for (const [dst, rel] of base.vpkEntries) {
    step(`Adding ${dst}`);
    const bytes = await readBase(rel);
    await zip.addBytes(dst, bytes);
    done += bytes.byteLength;
  }
  for (const [dst, bytes] of outputs) {
    step(`Adding ${dst}`);
    await zip.addBytes(dst, bytes);
    done += bytes.byteLength;
  }
  for (const [dst, file] of gameFiles) {
    let seen = 0;
    await zip.addBlob(dst, file, (_phase, n) => {
      seen += n / 2;
      onStep(Math.min(0.99, (done + seen) / Math.max(1, total)), `Streaming ${dst}`);
    });
    done += file.size;
  }
  step('Finalizing VPK');
  return zip.finish();
}
