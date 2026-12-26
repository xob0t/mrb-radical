// Mother Russia Bleeds browser builder: VPK manifest validation and entry streaming order.
// Adapted from xob0t/rubinite-radical's web/vpk.js (MIT, (c) 2026 xob0t). Nothing here touches the DOM.
'use strict';

// Base files exported by Radical's tools/web-builder/export_base.py that go into the VPK as-is.
// LiveArea (including template.xml), TROPHY.TRP, and cg-jobs.bin are generated in-browser; cg/, typetrees/,
// and optional local shader-cache* are discovered from base-manifest.json.
const BASE_FIXED = [
  ['eboot.bin', 'eboot.bin'],
  ['sce_sys/param.sfo', 'param.sfo'],
  ['radical-game.txt', 'radical-game.txt'],
];

// Only eboot.bin (and local dev shader-cache*, if present) is encrypted; every other base file is plain
// open-source / zero-IP recipe data and all game-derived files are computed locally in the browser.
const REQUIRED_ENCRYPTED_BASE = ['eboot.bin'];
const REQUIRED_PLAIN_BASE = ['builtin-cg.json', 'first-use-hints.json', 'cg/cg-programs.txt'];
// Explicit plaintext allowlist matching scripts/vita/stage_web.py: obsolete or unlisted game-derived files
// (plan.json, layouts-*.json, first-use.txt, cg-jobs.bin, app.info, etc.) are rejected if served unencrypted.
const ALLOWED_PLAIN_EXACT = new Set([
  'param.sfo',
  'radical-game.txt',
  'version.txt',
  'builtin-cg.json',
  'first-use-hints.json',
  'livearea.json',
  'steam-builds.json',
  'trophies.json',
  'trophy_icons.zip',
]);
const FORBIDDEN_LEGACY_BASE = new Set([
  'plan.json',
  'first-use.txt',
  'layouts-5.3.json',
  'layouts-6000.3.json',
  'runtimeinitializeonloads.json',
  'scriptingassemblies.json',
  'app.info',
  'cg-jobs.bin',
]);

const REQUIRED_ENCRYPTED_BASE_LOWER = new Set(REQUIRED_ENCRYPTED_BASE.map((p) => p.toLowerCase()));

function isAllowedPlainPath(path) {
  if (ALLOWED_PLAIN_EXACT.has(path)) return true;
  if (path.startsWith('cg/') || path.startsWith('typetrees/')) return true;
  if (path.startsWith('store/') && !path.slice('store/'.length).includes('/')) return true;
  return false;
}

function mustBeEncrypted(path) {
  const low = path.toLowerCase();
  return REQUIRED_ENCRYPTED_BASE_LOWER.has(low) || low.startsWith('shader-cache');
}

export function readBaseManifest(manifest) {
  const prov = manifest && manifest.provenance;
  if (!manifest || manifest.format !== 2 || !manifest.encryption || !prov || !prov.vpk_sha256
    || !prov.radical_sources || !Array.isArray(manifest.files)) {
    throw new Error('base/base-manifest.json is incomplete or not encrypted; re-stage the site with '
      + 'python -I scripts/vita/stage_web.py.');
  }
  if (manifest.aot_backend !== 'dn2cpp' || manifest.layout !== 'app0') {
    throw new Error('base/base-manifest.json is not a dn2cpp base with app0 data.');
  }
  const files = {};
  const seenLower = new Set();
  const seenServedLower = new Set();
  for (const e of manifest.files) {
    const served = e && (e.encrypted || e);
    if (!e || typeof e.path !== 'string' || !e.path || typeof e.size !== 'number' || typeof e.sha256 !== 'string'
      || typeof served.path !== 'string' || !served.path || typeof served.size !== 'number' || typeof served.sha256 !== 'string') {
      throw new Error('base/base-manifest.json has a malformed file entry.');
    }
    const low = e.path.toLowerCase();
    if (seenLower.has(low)) {
      throw new Error(`base/base-manifest.json has a duplicate entry for ${e.path}.`);
    }
    seenLower.add(low);
    const servedLow = served.path.toLowerCase();
    if (seenServedLower.has(servedLow)) {
      throw new Error(`base/base-manifest.json has a duplicate served path ${served.path}.`);
    }
    seenServedLower.add(servedLow);
    files[e.path] = e;
  }
  if (Object.keys(files).some((p) => p.toLowerCase().startsWith('il2cpp_data/'))) {
    throw new Error('base/base-manifest.json for dn2cpp must not contain Unity il2cpp_data/ files.');
  }
  const extra = Object.keys(files)
    .filter((p) => p.startsWith('cg/') || p.startsWith('typetrees/') || p === 'shader-cache.bin'
      || p.startsWith('shader-cache/'))
    .sort()
    .map((p) => [p, p]);
  const vpkEntries = [...BASE_FIXED, ...extra];
  for (const [, rel] of vpkEntries) {
    if (!files[rel]) throw new Error(`base/base-manifest.json doesn't list ${rel}.`);
  }
  for (const rel of REQUIRED_ENCRYPTED_BASE) {
    if (!files[rel]) throw new Error(`base/base-manifest.json doesn't list required ${rel}.`);
    if (!files[rel].encrypted) {
      throw new Error(`the base serves ${rel} unencrypted; it needs staging again.`);
    }
  }
  for (const rel of REQUIRED_PLAIN_BASE) {
    if (!files[rel]) throw new Error(`base/base-manifest.json doesn't list required ${rel}.`);
  }
  for (const [rel, entry] of Object.entries(files)) {
    const low = rel.toLowerCase();
    if (FORBIDDEN_LEGACY_BASE.has(low)) {
      throw new Error(`the base contains obsolete game-derived ${rel}; it needs staging again.`);
    }
    if (mustBeEncrypted(rel) && !entry.encrypted) {
      throw new Error(`the base serves ${rel} unencrypted; it needs staging again.`);
    }
    if (!entry.encrypted && !isAllowedPlainPath(rel)) {
      throw new Error(`the base serves unlisted plaintext ${rel}; it needs staging again.`);
    }
  }
  if (!Object.keys(files).some((p) => p.startsWith('typetrees/'))) {
    throw new Error('the base has no type-tree schema.');
  }
  return {
    build: manifest.build,
    playerBuild: manifest.player_build || manifest.build,
    titleId: manifest.title_id,
    vpkSha256: prov.vpk_sha256,
    radicalSources: prov.radical_sources,
    version: (manifest.web && manifest.web.version) || '',
    stale: Boolean(manifest.web && manifest.web.stale_radical),
    vpkEntries,
    files,
    encryption: manifest.encryption,
    raw: manifest,
  };
}

// Streams the self-contained VPK: verified/decrypted base files, then browser-built data/LiveArea/trophies/cg-jobs,
// then untouched player audio streams (.resource) read directly from disk in 4 MiB chunks.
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
    // Each file is read twice: once for CRC-32, once for writing.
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
