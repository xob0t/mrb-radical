// Mother Russia Bleeds browser builder: VPK manifest validation and entry streaming order.
// Adapted from xob0t/rubinite-radical's web/vpk.js (MIT, (c) 2026 xob0t). Nothing here touches the DOM.
'use strict';

// Base files exported by Radical's tools/web-builder/export_base.py that go into the VPK as-is.
// LiveArea (including template.xml) and TROPHY.TRP are generated in-browser; cg/, typetrees/, and
// optional shader-cache* are discovered from base-manifest.json.
const BASE_FIXED = [
  ['eboot.bin', 'eboot.bin'],
  ['sce_sys/param.sfo', 'param.sfo'],
  ['radical-game.txt', 'radical-game.txt'],
];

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
  for (const e of manifest.files) {
    const served = e && (e.encrypted || e);
    if (!e || typeof e.path !== 'string' || typeof e.size !== 'number' || typeof e.sha256 !== 'string'
      || typeof served.path !== 'string' || typeof served.size !== 'number' || typeof served.sha256 !== 'string') {
      throw new Error('base/base-manifest.json has a malformed file entry.');
    }
    files[e.path] = e;
  }
  if (Object.keys(files).some((p) => p.startsWith('il2cpp_data/'))) {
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
  if (!files['eboot.bin'].encrypted) {
    throw new Error('the base serves eboot.bin unencrypted; it needs staging again.');
  }
  if (!files['cg/cg-programs.txt']) {
    throw new Error("the base has no cg/cg-programs.txt (MRB's shader programs).");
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

// Streams the self-contained VPK: verified/decrypted base files, then browser-built data/LiveArea/trophies,
// then untouched player audio streams (.resource) read directly from disk in 4 MiB chunks.
export async function writeVpk(zip, { base, readBase, outputs, gameFiles, onStep = () => {} }) {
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
