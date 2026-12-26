import assert from 'node:assert/strict';
import test from 'node:test';
import { scanFileEntries, selectBase } from '../web/install.js';

const files = [
  'Mother Russia Bleeds.exe',
  'Mother Russia Bleeds_Data/globalgamemanagers',
  'Mother Russia Bleeds_Data/Managed/Assembly-CSharp.dll',
  'Mother Russia Bleeds_Data/Managed/Assembly-CSharp-firstpass.dll',
  'Mother Russia Bleeds_Data/Managed/Rewired_Core.dll',
  'Mother Russia Bleeds_Data/Managed/Rewired_Windows_Lib.dll',
  'Mother Russia Bleeds_Data/Managed/UnityEngine.UI.dll',
  'Mother Russia Bleeds_Data/level0',
];
const player = (prefix) => files.map((name) => ({ relPath: prefix + name, file: { name } }));

test('GOG root mounts only the x64 player and preserves its file handles', () => {
  const x64 = player('windows_x64/');
  const root = [...player('windows_x86/'), { relPath: 'Launcher.exe' }, ...x64];
  const { picked, assembly } = scanFileEntries('Mother Russia Bleeds', root);
  assert.deepEqual(picked.map((e) => e.relPath), files);
  assert.equal(assembly, x64[2].file);
  for (const [i, entry] of picked.entries()) assert.equal(entry.file, x64[i].file);
});

test('direct Steam and GOG player folders work independently of folder name', () => {
  const flat = player('');
  for (const name of ['Mother Russia Bleeds', 'windows_x64', 'renamed']) {
    assert.deepEqual(scanFileEntries(name, flat), { picked: flat, assembly: flat[2].file });
  }
});

test('incomplete x64, missing Rewired_Windows_Lib.dll, x86-only root and case collisions fail closed', () => {
  const x64 = player('windows_x64/');
  assert.throws(() => scanFileEntries('GOG', [x64[0], ...player('windows_x86/')]), /incomplete/);
  assert.throws(
    () => scanFileEntries('Steam', player('').filter((e) => !e.relPath.endsWith('Rewired_Windows_Lib.dll'))),
    /Rewired_Windows_Lib\.dll/,
  );
  assert.throws(() => scanFileEntries('GOG', player('windows_x86/')), /not found/);
  assert.throws(() => scanFileEntries('GOG', [...x64, { relPath: x64[1].relPath.toUpperCase() }]), /colliding/);
});

test('only known assemblies select the unified open-source base', () => {
  const routes = { steam: 'base', gog: 'base' };
  assert.equal(selectBase('steam', routes), 'base');
  assert.equal(selectBase('gog', routes), 'base');
  assert.throws(() => selectBase('gog', null), /Unsupported/);
  assert.throws(() => selectBase('x86', routes), /Unsupported/);
  assert.throws(() => selectBase('gog', { gog: 'base-gog' }), /Unsupported/);
  assert.throws(() => selectBase('gog', { gog: '../other' }), /Unsupported/);
});

test('a nested player does not replace a complete top-level install', () => {
  const flat = player('');
  const nested = player('windows_x64/');
  const { assembly } = scanFileEntries('game', [...flat, ...nested]);
  assert.equal(assembly, flat[2].file);
});
