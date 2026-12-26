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

const FIXED_AOT_ARTIFACTS = new Set([
  'aot/sources.tar.gz',
  'aot/unity-6000.tar.gz',
  'aot/bcl-win-11.tar.gz',
  'aot/headers.tar.gz',
  'aot/sdk.tar.gz',
  'aot/llvm.wasm.gz',
  'aot/vita-elf-create.wasm',
]);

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
  ...FIXED_AOT_ARTIFACTS,
];

const ALLOWED_PLAIN_EXACT = new Set([
  'param.sfo',
  'radical-game.txt',
  'version.txt',
  'builds.json',
  'builtin-cg.json',
  'first-use-hints.json',
  'typetrees/6000.3.23f1.bin',
  'livearea.json',
  'trophies.json',
  'trophy_icons.zip',
  ...FIXED_AOT_ARTIFACTS,
]);

// Game-derived or legacy encrypted filenames must never appear anywhere in the open-source base.
const FORBIDDEN_BASE_NAMES = new Set([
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

const HEX64_RE = /^[0-9a-f]{64}$/;
const FW_PREFIX = 'aot/mrb-aot-wasm/_framework/';

function isAllowedBasePath(path) {
  if (ALLOWED_PLAIN_EXACT.has(path)) return true;
  if (path.startsWith('cg/')) {
    const rest = path.slice('cg/'.length);
    return !rest.includes('/') && (rest === 'cg-programs.txt' || rest.endsWith('.cg'));
  }
  if (path.startsWith('store/')) {
    const rest = path.slice('store/'.length);
    return rest.length > 0 && !rest.includes('/');
  }
  if (path.startsWith(FW_PREFIX)) {
    const rest = path.slice(FW_PREFIX.length);
    return rest.length > 0 && !rest.includes('/') && (rest.endsWith('.js') || rest.endsWith('.wasm'));
  }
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
  const tc = manifest.aot_toolchain;
  const llvmUnc = tc && tc.llvm_uncompressed;
  if (!tc || !llvmUnc || typeof llvmUnc.size !== 'number' || !Number.isSafeInteger(llvmUnc.size)
    || llvmUnc.size <= 0 || typeof llvmUnc.sha256 !== 'string' || !HEX64_RE.test(llvmUnc.sha256)) {
    throw new Error('base/base-manifest.json is missing required aot_toolchain.llvm_uncompressed size/sha256.');
  }

  const files = {};
  const seenLower = new Set();
  for (const e of manifest.files) {
    if (!e || typeof e.path !== 'string' || !e.path || typeof e.size !== 'number'
      || !Number.isSafeInteger(e.size) || e.size < 0 || typeof e.sha256 !== 'string'
      || !HEX64_RE.test(e.sha256)) {
      throw new Error('base/base-manifest.json has a malformed file entry.');
    }
    if (e.encrypted) {
      throw new Error(`base/base-manifest.json must not contain encrypted entry ${e.path}.`);
    }
    const low = e.path.toLowerCase();
    const baseName = low.includes('/') ? low.slice(low.lastIndexOf('/') + 1) : low;
    if (seenLower.has(low)) {
      throw new Error(`base/base-manifest.json has a duplicate entry for ${e.path}.`);
    }
    seenLower.add(low);
    if (low.endsWith('.enc') || low.startsWith('il2cpp_data/') || low.startsWith('shader-cache')
      || FORBIDDEN_BASE_NAMES.has(low) || FORBIDDEN_BASE_NAMES.has(baseName)) {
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
  if (!files[`${FW_PREFIX}dotnet.js`]) {
    throw new Error('base/base-manifest.json is missing aot/mrb-aot-wasm/_framework/dotnet.js.');
  }

  const extra = Object.keys(files)
    .filter((p) => p.startsWith('cg/') || p.startsWith('typetrees/'))
    .sort()
    .map((p) => [p, p]);
  const vpkEntries = [...BASE_FIXED, ...extra];

  return {
    titleId: manifest.title_id,
    radicalSources: (manifest.provenance && manifest.provenance.radical_sources) || '',
    aotToolchain: tc,
    version: (manifest.web && manifest.web.version) || '',
    vpkEntries,
    files,
    raw: manifest,
  };
}

export function parseDeclaredCgFiles(cgProgramsText) {
  const declared = new Set(['cg/cg-programs.txt']);
  for (const rawLine of String(cgProgramsText || '').split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#') || line.startsWith('radical-cg-programs')) continue;
    const cols = rawLine.split('\t');
    if (cols[0] !== 'program' || cols.length < 6) {
      throw new Error(`Malformed cg/cg-programs.txt line: ${line}`);
    }
    for (const fileCol of [cols[4], cols[5]]) {
      const name = String(fileCol || '').trim();
      if (!name || name === '-') continue;
      if (name.includes('/') || name.includes('\\') || name === '.' || name === '..' || !name.endsWith('.cg')) {
        throw new Error(`Unsafe shader filename in cg/cg-programs.txt: ${name}`);
      }
      declared.add(`cg/${name}`);
    }
  }
  return declared;
}

export function validateDeclaredCg(base, cgProgramsText) {
  const declared = parseDeclaredCgFiles(cgProgramsText);
  const actual = new Set(Object.keys((base && base.files) || {}).filter((p) => p.startsWith('cg/')));
  for (const rel of actual) {
    if (!declared.has(rel)) {
      throw new Error(`base-manifest.json contains undeclared shader file ${rel}`);
    }
  }
  for (const rel of declared) {
    if (!actual.has(rel)) {
      throw new Error(`base-manifest.json is missing shader file ${rel} declared in cg/cg-programs.txt`);
    }
  }
  return declared;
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
  // Verify cg/ entries against the SHA-256-verified cg/cg-programs.txt before streaming any cg/*.cg into the VPK.
  const cgManifestBytes = await readBase('cg/cg-programs.txt');
  validateDeclaredCg(base, new TextDecoder().decode(cgManifestBytes));

  const total = base.vpkEntries.reduce((n, [, rel]) => n + base.files[rel].size, 0)
    + outputs.reduce((n, [, b]) => n + b.byteLength, 0)
    + gameFiles.reduce((n, [, f]) => n + f.size, 0);
  let done = 0;
  const step = (text) => onStep(Math.min(0.99, done / Math.max(1, total)), text);
  for (const [dst, rel] of base.vpkEntries) {
    step(`Adding ${dst}`);
    const bytes = rel === 'cg/cg-programs.txt' ? cgManifestBytes : await readBase(rel);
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
