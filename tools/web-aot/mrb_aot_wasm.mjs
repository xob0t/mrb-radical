// The port upgrades the Unity 5.3 assemblies before translating them.
import { loadDotnetAot } from './dotnet_aot.mjs';

export function loadMrbAotWasm(frameworkBaseUrl, options) {
  return loadDotnetAot(frameworkBaseUrl, ({
    exports, writeTree, inDir, workDir, outDir, persistentCallsPath, engineClassesPath,
  }, inputs) => {
    writeTree(`${inDir}/game53`, inputs.game53Dlls);
    writeTree(`${inDir}/unity6000`, inputs.unity6000Dlls);
    writeTree(`${inDir}/netstandard`, inputs.netstandardDlls);
    writeTree(`${inDir}/tables`, inputs.tables);
    writeTree(`${inDir}/upgrade-compat`, inputs.upgradeCompatSources);
    writeTree(`${inDir}/diag`, inputs.diagSources);
    writeTree(`${inDir}/compat`, inputs.compatSources);
    const rc = exports.MrbAotExports.RunFullMrbManagedPipeline(
      `${inDir}/game53`, `${inDir}/unity6000`, `${inDir}/netstandard`, `${inDir}/bcl`,
      `${inDir}/tables`, `${inDir}/upgrade-compat`, `${inDir}/diag`, `${inDir}/compat`,
      workDir, outDir, persistentCallsPath, engineClassesPath,
    );
    return { rc };
  }, options);
}
