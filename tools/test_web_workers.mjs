import assert from 'node:assert/strict';
import test from 'node:test';
import { copyFileSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

// Link the same module graph as the staged site, without requiring a game install.
const radical = process.env.RADICAL_ROOT || fileURLToPath(new URL('../../radical/', import.meta.url));
const site = mkdtempSync(join(tmpdir(), 'mrb-workers-'));
test.after(() => rmSync(site, { recursive: true, force: true }));
for (const name of ['vpk.js', 'pyrun.js']) {
  copyFileSync(new URL('../web/' + name, import.meta.url), join(site, name));
}
for (const name of ['py_runtime.js', 'browser_build.js', 'zip_stream.js']) {
  copyFileSync(join(radical, 'tools/web-builder', name), join(site, name));
}
const { PY_PLAIN_BASE_FILES, bufferWorkerReads, checkInstall, createBuildWorkers, sha256Hex } =
  await import(pathToFileURL(join(site, 'pyrun.js')));

test('WORKERFS caches bounded small reads by file and handles EOF, seeks and direct reads', () => {
  const calls = [];
  const fs = { stream_ops: {
    read(stream, buffer, offset, length, position) {
      const bytes = stream.node.contents.bytes.subarray(position, position + length);
      calls.push([position, length]);
      buffer.set(bytes, offset);
      return bytes.length;
    },
  } };
  bufferWorkerReads(fs, 4, 1);
  const file = bytes => ({ node: { contents: { bytes: Uint8Array.from(bytes), size: bytes.length } } });
  const a = file([1, 2, 3, 4, 5, 6, 7]);
  const b = file([9, 8, 7, 6, 5]);
  function read(f, pos, len) {
    const dst = new Uint8Array(len + 1);
    const n = fs.stream_ops.read(f, dst, 1, len, pos);
    assert.equal(dst[0], 0);
    return [...dst.subarray(1, 1 + n)];
  }
  assert.deepEqual(read(a, 0, 2), [1, 2]);
  assert.deepEqual(read(a, 2, 2), [3, 4]);
  assert.deepEqual(read(a, 3, 3), [4, 5, 6]);
  assert.deepEqual(read(a, 6, 3), [7]);
  assert.deepEqual(read(a, 7, 2), []);
  assert.deepEqual(read(b, 0, 1), [9]);
  assert.deepEqual(read(a, 3, 1), [4]);
  assert.deepEqual(read(a, 0, 6), [1, 2, 3, 4, 5, 6]);
  assert.deepEqual(calls, [[0, 4], [3, 4], [0, 4], [3, 4], [0, 6]]);
});

test('save inputs are verified once, including overlapping schema and shader paths', async () => {
  const archivePaths = ['cg/cg-programs.txt', 'typetrees/6000.3.23f1.bin', 'param.sfo', 'radical-game.txt'];
  const paths = new Set([...PY_PLAIN_BASE_FILES, ...archivePaths, 'store/icon.png']);
  const files = [];
  const inputs = new Map();
  for (const path of paths) {
    const bytes = new TextEncoder().encode('# ' + path);
    inputs.set(path, bytes);
    files.push({ path, size: bytes.length, sha256: await sha256Hex(bytes) });
  }
  const requests = [];
  const py = {
    FS: { mkdirTree() {}, writeFile() {} },
    globals: { get: () => ({
      inspect: () => ({ toJs: () => ({ ok: true }), destroy() {} }),
      destroy() {},
    }) },
  };
  const args = {
    archivePaths, pinned: { files }, gameDir: '/game',
    fetchBytes: async path => { requests.push(path); return inputs.get(path); },
  };
  const verdict = await checkInstall(py, args);
  assert.deepEqual(requests.sort(), [...paths].sort());
  assert.deepEqual(verdict.archiveBase, archivePaths.map(path => [path, inputs.get(path)]));
  inputs.get('param.sfo')[0] ^= 1;
  await assert.rejects(checkInstall(py, args), /param.sfo SHA-256/);
});

function fixture(t, memory) {
  const workers = [];
  const progress = [];
  class FakeWorker extends EventTarget {
    constructor() {
      super();
      workers.push(this);
      this.calls = [];
    }
    postMessage(call, transfer) {
      assert.ok(!this.dead);
      this.calls.push(structuredClone(call, { transfer }));
    }
    send(data) {
      this.dispatchEvent(new MessageEvent('message', { data }));
    }
    reply(result) {
      this.send({ id: this.calls.at(-1).id, result });
    }
    terminate() { this.dead = true; }
  }
  for (const [key, value] of Object.entries({
    Worker: FakeWorker, navigator: { hardwareConcurrency: 16, deviceMemory: memory },
  })) {
    const original = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
    t.after(() => {
      if (original) Object.defineProperty(globalThis, key, original);
      else delete globalThis[key];
    });
  }
  const clients = createBuildWorkers({ onStep: f => progress.push(f), onLine() {} });
  t.after(() => clients.terminate());
  const files = { get: () => new Blob(['dll']) };
  return { workers, progress, clients, files };
}

const tick = () => new Promise(resolve => setImmediate(resolve));
const hints = () => ({ engineClasses: new ArrayBuffer(2), persistentCalls: new ArrayBuffer(3) });
const bytes = () => new Uint8Array([1, 2, 3]);

for (const [name, memory, early] of [
  ['overlap', 8, true], ['small device', 4, false], ['serial retry without early hints', 8, false],
]) {
  test(name + ' transfers roots and releases both heaps before ARM compilation', async t => {
    const { workers, clients, progress, files } = fixture(t, memory);
    const build = clients.build({}, files);
    const py = workers[0];
    const roots = hints();
    py.send({ event: 'step', fraction: 0.6 });
    if (memory < 8) {
      assert.equal(workers.length, 1);
      py.reply({ aotHints: roots });
      await tick();
      assert.ok(py.dead);
    }
    const managed = workers[1];
    assert.equal(managed.calls[0].fn, 'prepareManaged');
    managed.send({ event: 'step', fraction: 0.1 });
    managed.reply({});
    await tick();
    if (memory >= 8) {
      assert.equal(managed.calls.length, 1);
      if (early) py.send({ event: 'hints', hints: roots });
      else py.reply({ aotHints: roots });
      await tick();
    }
    assert.equal(managed.calls[1].fn, 'buildManaged');
    assert.equal(managed.calls[1].args[0].persistentCalls.byteLength, 3);
    assert.equal(roots.persistentCalls.byteLength, 0);
    const generatedH = bytes();
    managed.reply({
      generatedH, cppFiles: new Map([['tu.cpp', bytes()]]),
      headersGz: bytes(), sdkGz: bytes(), llvmGz: bytes(), vecWasm: bytes(),
    });
    await tick();
    assert.ok(managed.dead);
    if (early) {
      assert.equal(workers.length, 2);
      py.send({ event: 'step', fraction: 0.1 });
      py.reply({ aotHints: hints() });
      await tick();
    }
    assert.ok(py.dead);
    assert.deepEqual(progress, [...progress].sort((a, b) => a - b));
    const arm = workers[2];
    assert.equal(arm.calls[0].fn, 'buildEboot');
    assert.equal(generatedH.byteLength, 0);
    assert.deepEqual(arm.calls[0].args[0].cppFiles.get('tu.cpp'), bytes());
    arm.reply({ ebootBytes: bytes() });
    assert.deepEqual((await build).aotRes.ebootBytes, bytes());
  });
}

test('a failed data worker cannot launch a stale compile when DLL reads finish', async t => {
  const { clients, workers } = fixture(t, 8);
  let release;
  const read = new Promise(resolve => { release = resolve; });
  const build = clients.build({}, { get: () => ({ arrayBuffer: () => read }) });
  workers[1].reply({});
  workers[0].send({ id: 1, failure: 'missing scene' });
  await assert.rejects(build, /missing scene/);
  clients.terminate();
  release(new ArrayBuffer(1));
  await tick();
  assert.ok(workers.every(w => w.dead));
  assert.equal(workers[1].calls.length, 1);
});

test('failed translator startup leaves no pending data request on cleanup', async t => {
  const { clients, workers, files } = fixture(t, 8);
  globalThis.Worker = class {
    constructor() { throw new Error('worker allocation failed'); }
  };
  await assert.rejects(clients.build({}, files), /worker allocation failed/);
  clients.terminate();
  await tick();
  assert.ok(workers[0].dead);
});
