// Browser / Node.js ES module loader for Mother Russia Bleeds' .NET 11 WASM managed AOT pipeline.
'use strict';

function removeTree(FS, dir) {
  try {
    for (const name of FS.readdir(dir)) {
      if (name === '.' || name === '..') continue;
      const full = `${dir}/${name}`;
      const st = FS.stat(full);
      if (FS.isDir(st.mode)) removeTree(FS, full);
      else FS.unlink(full);
    }
    FS.rmdir(dir);
  } catch {
    // Best-effort cleanup of temporary Emscripten MEMFS run directory.
  }
}

export async function loadMrbAotWasm(frameworkBaseUrl, {
  verifyResource = null,
  onStdout = null,
  onStderr = null,
} = {}) {
  const base = frameworkBaseUrl.endsWith('/') ? frameworkBaseUrl : `${frameworkBaseUrl}/`;
  if (typeof verifyResource === 'function') {
    await verifyResource('dotnet.js', `${base}dotnet.js`);
  }
  const { dotnet } = await import(`${base}dotnet.js`);
  const stderrLines = [];
  let builder = dotnet.withModuleConfig({
    print: (line) => {
      if (onStdout) onStdout(line);
    },
    printErr: (line) => {
      stderrLines.push(line);
      if (onStderr) onStderr(line);
    },
  });
  if (typeof verifyResource === 'function' && typeof builder.withResourceLoader === 'function') {
    builder = builder.withResourceLoader((_type, name, defaultUri) => {
      const uri = defaultUri || `${base}${name}`;
      const relName = String(name || uri.slice(uri.lastIndexOf('/') + 1)).split('?')[0];
      return verifyResource(relName, uri).then((bytes) => {
        const mime = relName.endsWith('.wasm')
          ? 'application/wasm'
          : relName.endsWith('.js') || relName.endsWith('.mjs')
            ? 'text/javascript'
            : 'application/octet-stream';
        return new Response(bytes, { status: 200, headers: { 'Content-Type': mime } });
      });
    });
  }
  const runtime = await builder.create();

  const exports = await runtime.getAssemblyExports('dn2cpp.dll');
  const FS = runtime.Module.FS;

  function writeTree(vfsDir, entries) {
    FS.mkdirTree(vfsDir);
    for (const [rel, data] of entries) {
      const clean = String(rel).replace(/^\/+/, '');
      const full = `${vfsDir}/${clean}`;
      const slash = full.lastIndexOf('/');
      if (slash > 0) FS.mkdirTree(full.slice(0, slash));
      FS.writeFile(full, data instanceof Uint8Array ? data : new Uint8Array(data));
    }
  }

  return {
    runtime,
    FS,
    runPipeline({
      game53Dlls,
      unity6000Dlls,
      netstandardDlls,
      bclDlls,
      tables,
      upgradeCompatSources,
      diagSources,
      compatSources,
      persistentCallsBytes = null,
      engineClassesBytes = null,
    }) {
      stderrLines.length = 0;
      const runRoot = `/run-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
      const inDir = `${runRoot}/in`;
      const workDir = `${runRoot}/work`;
      const outDir = `${runRoot}/out`;

      try {
        writeTree(`${inDir}/game53`, game53Dlls);
        writeTree(`${inDir}/unity6000`, unity6000Dlls);
        writeTree(`${inDir}/netstandard`, netstandardDlls);
        writeTree(`${inDir}/bcl`, bclDlls);
        writeTree(`${inDir}/tables`, tables);
        writeTree(`${inDir}/upgrade-compat`, upgradeCompatSources);
        writeTree(`${inDir}/diag`, diagSources);
        writeTree(`${inDir}/compat`, compatSources);

        let persistentCallsPath = '';
        if (persistentCallsBytes && persistentCallsBytes.byteLength > 0) {
          persistentCallsPath = `${inDir}/persistent-calls.tsv`;
          FS.writeFile(persistentCallsPath, persistentCallsBytes instanceof Uint8Array
            ? persistentCallsBytes : new Uint8Array(persistentCallsBytes));
        }
        let engineClassesPath = '';
        if (engineClassesBytes && engineClassesBytes.byteLength > 0) {
          engineClassesPath = `${inDir}/engine-classes.txt`;
          FS.writeFile(engineClassesPath, engineClassesBytes instanceof Uint8Array
            ? engineClassesBytes : new Uint8Array(engineClassesBytes));
        }

        FS.mkdirTree(workDir);
        FS.mkdirTree(outDir);

        const rc = exports.MrbAotExports.RunFullMrbManagedPipeline(
          `${inDir}/game53`,
          `${inDir}/unity6000`,
          `${inDir}/netstandard`,
          `${inDir}/bcl`,
          `${inDir}/tables`,
          `${inDir}/upgrade-compat`,
          `${inDir}/diag`,
          `${inDir}/compat`,
          workDir,
          outDir,
          persistentCallsPath,
          engineClassesPath,
        );
        if (rc !== 0) {
          const tail = stderrLines.slice(-25).join('\n');
          throw new Error(`MRB managed AOT pipeline failed (rc=${rc})${tail ? `:\n${tail}` : ''}`);
        }

        let generatedH = null;
        const cppFiles = new Map();
        for (const name of FS.readdir(outDir)) {
          if (name === '.' || name === '..') continue;
          if (name === 'generated.h') {
            generatedH = new Uint8Array(FS.readFile(`${outDir}/${name}`));
          } else if (name.endsWith('.cpp')) {
            cppFiles.set(name, new Uint8Array(FS.readFile(`${outDir}/${name}`)));
          }
        }
        if (!generatedH || cppFiles.size === 0) {
          throw new Error('MRB managed AOT pipeline produced no generated C++ sources');
        }
        return { generatedH, cppFiles, stderr: stderrLines.join('\n') };
      } finally {
        removeTree(FS, runRoot);
      }
    },
  };
}
