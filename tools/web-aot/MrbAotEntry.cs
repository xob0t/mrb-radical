// In-browser .NET 11 WebAssembly managed AOT pipeline for Mother Russia Bleeds:
//   Steam/GOG Unity 5.3 Managed DLLs
//   -> Roslyn MrbCompat.dll
//   -> MrbUpgrade.Rewriter (Unity 5.3 -> 6000.3 Cecil retarget)
//   -> Roslyn MrbDiag.dll
//   -> Roslyn MrbRadical.dll + 6 MRB Cecil passes
//   -> RadicalDn2Cpp (C++17 emission into Emscripten MEMFS)
// Zero proprietary or game-specific binary bytes are embedded here.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Mono.Cecil;
using Dn2Cpp;
using Dn2Cpp.Radical;

return;

namespace MrbUpgrade
{
    sealed class UpgradeException : Exception
    {
        public UpgradeException(string message) : base(message) { }
    }

    sealed class Options
    {
        public readonly Dictionary<string, List<string>> Named = new(StringComparer.Ordinal);
        public readonly List<string> Positional = new();

        public static Options Parse(IEnumerable<string> args)
        {
            var o = new Options();
            var list = args.ToList();
            for (int i = 0; i < list.Count; i++)
            {
                string a = list[i];
                if (!a.StartsWith("--", StringComparison.Ordinal))
                {
                    o.Positional.Add(a);
                    continue;
                }
                string key = a.Substring(2);
                if (!o.Named.TryGetValue(key, out var values))
                    o.Named[key] = values = new List<string>();
                if (i + 1 < list.Count && !list[i + 1].StartsWith("--", StringComparison.Ordinal))
                    values.Add(list[++i]);
            }
            return o;
        }

        public IEnumerable<string> Many(string key) =>
            Named.TryGetValue(key, out var v) ? v : Enumerable.Empty<string>();

        public string One(string key, bool required = true)
        {
            var v = Many(key).LastOrDefault();
            if (v == null && required)
                throw new UpgradeException("missing --" + key);
            return v;
        }

        public bool Flag(string key) => Named.ContainsKey(key);
    }
}

[SupportedOSPlatform("browser")]
public static partial class MrbAotExports
{
    static readonly string[] PlayerDefines = new[]
    {
        "UNITY_6000_3_OR_NEWER", "UNITY_6000_OR_NEWER",
        "UNITY_2017_1_OR_NEWER", "UNITY_2018_1_OR_NEWER", "UNITY_2019_1_OR_NEWER",
        "UNITY_2020_1_OR_NEWER", "UNITY_2021_1_OR_NEWER", "UNITY_2022_1_OR_NEWER",
        "UNITY_2023_1_OR_NEWER",
        "UNITY_5_3_OR_NEWER", "UNITY_5_4_OR_NEWER", "UNITY_5_5_OR_NEWER", "UNITY_5_6_OR_NEWER",
        "UNITY_STANDALONE_WIN", "UNITY_STANDALONE",
        "ENABLE_MONO", "NET_4_6", "NET_UNITY_4_8",
        "ENABLE_LEGACY_INPUT_MANAGER",
        "PLATFORM_STANDALONE_WIN", "PLATFORM_STANDALONE", "UNITY_64",
    };

    static readonly string[] RequiredGame53Dlls = new[]
    {
        "Assembly-CSharp.dll",
        "Assembly-CSharp-firstpass.dll",
        "Rewired_Core.dll",
        "Rewired_Windows_Lib.dll",
        "UnityEngine.UI.dll",
    };

    static int CompileLibrary(
        string assemblyName,
        string outPath,
        IEnumerable<string> csFiles,
        IEnumerable<string> refDlls,
        bool allowUnsafe = false)
    {
        var sources = csFiles.OrderBy(f => f, StringComparer.Ordinal).ToList();
        if (sources.Count == 0)
        {
            Console.Error.WriteLine($"roslyn {assemblyName}: no .cs source files found");
            return 1;
        }
        var parseOpts = new CSharpParseOptions(LanguageVersion.CSharp9, preprocessorSymbols: PlayerDefines);
        var trees = sources
            .Select(f => CSharpSyntaxTree.ParseText(File.ReadAllText(f), parseOpts, path: f))
            .ToList();
        var refs = new List<MetadataReference>();
        foreach (string r in refDlls)
        {
            if (!File.Exists(r))
            {
                Console.Error.WriteLine($"roslyn {assemblyName}: missing reference {r}");
                return 1;
            }
            refs.Add(MetadataReference.CreateFromFile(r));
        }
        var opts = new CSharpCompilationOptions(
            OutputKind.DynamicallyLinkedLibrary,
            optimizationLevel: OptimizationLevel.Release,
            allowUnsafe: allowUnsafe,
            deterministic: true,
            concurrentBuild: false,
            specificDiagnosticOptions: new Dictionary<string, ReportDiagnostic>
            {
                ["CS0618"] = ReportDiagnostic.Suppress,
                ["CS0612"] = ReportDiagnostic.Suppress,
                ["CS0649"] = ReportDiagnostic.Suppress,
                ["CS0414"] = ReportDiagnostic.Suppress,
                ["CS0169"] = ReportDiagnostic.Suppress,
                ["CS0067"] = ReportDiagnostic.Suppress,
                ["CS1701"] = ReportDiagnostic.Suppress,
                ["CS1702"] = ReportDiagnostic.Suppress,
            });
        var comp = CSharpCompilation.Create(assemblyName, trees, refs, opts);
        Directory.CreateDirectory(Path.GetDirectoryName(outPath)!);
        using var fs = File.Create(outPath);
        var res = comp.Emit(fs);
        if (!res.Success)
        {
            foreach (var d in res.Diagnostics.Where(d => d.Severity == DiagnosticSeverity.Error))
                Console.Error.WriteLine($"roslyn {assemblyName}: {d}");
            return 1;
        }
        return 0;
    }

    static int RunPasses(string inDll, string outDll, string[] passes)
    {
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(inDll)));
        resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(outDll)));
        var read = new ReaderParameters
        {
            AssemblyResolver = resolver,
            ReadingMode = ReadingMode.Immediate,
            InMemory = true,
        };
        using var module = ModuleDefinition.ReadModule(inDll, read);
        foreach (string name in passes)
        {
            var type = typeof(MrbAotExports).Assembly.GetType(name);
            if (type == null)
            {
                Console.Error.WriteLine($"missing Cecil pass type: {name}");
                return 1;
            }
            var runMethod = type.GetMethod(
                "Run",
                BindingFlags.Public | BindingFlags.Static,
                null,
                new[] { typeof(ModuleDefinition), typeof(List<string>), typeof(List<string>) },
                null);
            if (runMethod == null || runMethod.ReturnType != typeof(int))
            {
                Console.Error.WriteLine($"pass {name} has no public static int Run(ModuleDefinition, List<string>, List<string>)");
                return 1;
            }
            var lines = new List<string>();
            var errors = new List<string>();
            int sites = (int)runMethod.Invoke(null, new object[] { module, lines, errors })!;
            foreach (string line in lines) Console.WriteLine(line);
            foreach (string err in errors) Console.Error.WriteLine($"ERROR {name}: {err}");
            Console.WriteLine($"pass {Path.GetFileNameWithoutExtension(inDll)}.{name}: {sites} sites");
            if (errors.Count > 0)
            {
                Console.Error.WriteLine($"pass {Path.GetFileNameWithoutExtension(inDll)}.{name} reported {errors.Count} error(s)");
                return 1;
            }
        }
        module.Write(outDll);
        return 0;
    }

    static bool RequireDir(string path, string label)
    {
        if (string.IsNullOrWhiteSpace(path) || !Directory.Exists(path))
        {
            Console.Error.WriteLine($"mrb-aot-wasm: missing {label} directory: {path}");
            return false;
        }
        return true;
    }

    [JSExport]
    public static int RunFullMrbManagedPipeline(
        string game53Dir,
        string unity6000Dir,
        string netstandardDir,
        string bclDir,
        string tablesDir,
        string upgradeCompatSrcDir,
        string diagSrcDir,
        string compatSrcDir,
        string workDir,
        string cppOutDir,
        string persistentCallsPath,
        string engineClassesPath)
    {
        try
        {
            return RunFullMrbManagedPipelineCore(
                game53Dir, unity6000Dir, netstandardDir, bclDir, tablesDir,
                upgradeCompatSrcDir, diagSrcDir, compatSrcDir,
                workDir, cppOutDir, persistentCallsPath, engineClassesPath);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"mrb-aot-wasm: fatal error: {ex}");
            return 99;
        }
    }

    static int RunFullMrbManagedPipelineCore(
        string game53Dir,
        string unity6000Dir,
        string netstandardDir,
        string bclDir,
        string tablesDir,
        string upgradeCompatSrcDir,
        string diagSrcDir,
        string compatSrcDir,
        string workDir,
        string cppOutDir,
        string persistentCallsPath,
        string engineClassesPath)
    {
        if (!RequireDir(game53Dir, "game53") ||
            !RequireDir(unity6000Dir, "unity6000") ||
            !RequireDir(netstandardDir, "netstandard") ||
            !RequireDir(bclDir, "bcl") ||
            !RequireDir(tablesDir, "tables") ||
            !RequireDir(upgradeCompatSrcDir, "upgrade-compat") ||
            !RequireDir(diagSrcDir, "diag") ||
            !RequireDir(compatSrcDir, "compat"))
        {
            return 2;
        }

        foreach (string req in RequiredGame53Dlls)
        {
            if (!File.Exists(Path.Combine(game53Dir, req)))
            {
                Console.Error.WriteLine($"mrb-aot-wasm: missing player assembly {req} in {game53Dir}");
                return 3;
            }
        }
        string coreLibPath = Path.Combine(bclDir, "System.Private.CoreLib.dll");
        string runtimeShimPath = Path.Combine(bclDir, "Dn2Cpp.Runtime.dll");
        if (!File.Exists(coreLibPath) || !File.Exists(runtimeShimPath))
        {
            Console.Error.WriteLine($"mrb-aot-wasm: bclDir {bclDir} must contain System.Private.CoreLib.dll and Dn2Cpp.Runtime.dll");
            return 4;
        }

        var sw = Stopwatch.StartNew();
        string managedDir = Path.Combine(workDir, "managed");
        string ilDir = Path.Combine(workDir, "il");
        Directory.CreateDirectory(managedDir);
        Directory.CreateDirectory(ilDir);

        var bclCompileRefs = Directory.GetFiles(netstandardDir, "*.dll").OrderBy(x => x, StringComparer.Ordinal).ToList();
        var engineRefs = Directory.GetFiles(unity6000Dir, "*.dll").OrderBy(x => x, StringComparer.Ordinal).ToList();

        // 1. Compile MrbCompat.dll against Unity 6000.3 engine modules + netstandard 2.1 facades.
        string compatDll = Path.Combine(managedDir, "MrbCompat.dll");
        if (CompileLibrary(
                "MrbCompat",
                compatDll,
                Directory.GetFiles(upgradeCompatSrcDir, "*.cs"),
                bclCompileRefs.Concat(engineRefs)) != 0)
            return 10;
        Console.WriteLine($"[1/5] MrbCompat.dll built ({sw.Elapsed.TotalSeconds:F2}s)");

        // 2. Retarget the player's Unity 5.3 Managed DLLs -> Unity 6000.3 (MrbUpgrade.Rewriter).
        string retargetJson = Path.Combine(tablesDir, "retarget.json");
        string retargetU2Json = Path.Combine(tablesDir, "retarget-u2.json");
        if (!File.Exists(retargetJson) || !File.Exists(retargetU2Json))
        {
            Console.Error.WriteLine($"mrb-aot-wasm: missing retarget.json or retarget-u2.json in {tablesDir}");
            return 15;
        }
        var rewriteOpts = MrbUpgrade.Options.Parse(new[]
        {
            "--game", game53Dir,
            "--out", managedDir,
            "--table", retargetJson,
            "--table", retargetU2Json,
            "--compat", compatDll,
            "--search", unity6000Dir,
            "--search", netstandardDir,
        });
        int rwRc = MrbUpgrade.Rewriter.Run(rewriteOpts);
        if (rwRc != 0)
        {
            Console.Error.WriteLine($"[2/5] MrbUpgrade.Rewriter failed rc={rwRc}");
            return 20 + rwRc;
        }
        Console.WriteLine($"[2/5] MrbUpgrade.Rewriter done ({sw.Elapsed.TotalSeconds:F2}s)");

        // 3. Compile MrbDiag.dll against the retargeted UnityEngine.UI.dll.
        string diagDll = Path.Combine(managedDir, "MrbDiag.dll");
        if (CompileLibrary(
                "MrbDiag",
                diagDll,
                Directory.GetFiles(diagSrcDir, "*.cs"),
                bclCompileRefs.Concat(engineRefs).Append(Path.Combine(managedDir, "UnityEngine.UI.dll"))) != 0)
            return 30;
        Console.WriteLine($"[3/5] MrbDiag.dll built ({sw.Elapsed.TotalSeconds:F2}s)");

        // Stage engine + netstandard + rewritten game DLLs into ilDir for Roslyn + Cecil passes.
        foreach (string f in engineRefs) File.Copy(f, Path.Combine(ilDir, Path.GetFileName(f)), true);
        foreach (string f in bclCompileRefs) File.Copy(f, Path.Combine(ilDir, Path.GetFileName(f)), true);
        foreach (string f in Directory.GetFiles(managedDir, "*.dll")) File.Copy(f, Path.Combine(ilDir, Path.GetFileName(f)), true);

        // 4. Compile MrbRadical.dll + run MRB's 6 Cecil passes.
        var mrbRadRefs = new[]
        {
            "mscorlib.dll", "netstandard.dll", "System.dll", "System.Core.dll",
            "UnityEngine.CoreModule.dll", "MRB.Firstpass.dll", "MRB.Game.dll",
            "UnityEngine.ScreenCaptureModule.dll", "UnityEngine.Physics2DModule.dll",
            "UnityEngine.ParticleSystemModule.dll", "UnityEngine.AudioModule.dll",
            "UnityEngine.AnimationModule.dll", "UnityEngine.InputLegacyModule.dll",
            "UnityEngine.TextRenderingModule.dll", "UnityEngine.UIModule.dll",
            "UnityEngine.UI.dll", "Rewired_Core.dll",
        }.Select(n => Path.Combine(ilDir, n)).ToList();

        string mrbRadicalDll = Path.Combine(ilDir, "MrbRadical.dll");
        if (CompileLibrary("MrbRadical", mrbRadicalDll, Directory.GetFiles(compatSrcDir, "*.cs"), mrbRadRefs) != 0)
            return 40;

        var passPlan = new (string Asm, string[] Passes)[]
        {
            ("MRB.Firstpass", new[] { "Platform" }),
            ("MRB.Game", new[] { "Platform", "Animators", "Play", "Perf", "VitaInput", "VitaUi" }),
            ("Rewired_Core", new[] { "Platform", "VitaInput" }),
            ("UnityEngine.UI", new[] { "Platform", "Perf" }),
        };
        foreach (var (asm, passes) in passPlan)
        {
            string p = Path.Combine(ilDir, asm + ".dll");
            string tmp = p + ".patched";
            if (RunPasses(p, tmp, passes) != 0)
                return 50;
            File.Move(tmp, p, true);
        }
        Console.WriteLine($"[4/5] MrbRadical.dll + 6 passes done ({sw.Elapsed.TotalSeconds:F2}s)");

        // 5. Run RadicalDn2Cpp -> cppOutDir (using .NET 11 win-x64 BCL + Dn2Cpp.Runtime.dll).
        var rootNames = new[]
        {
            "MrbRadical", "MrbCompat", "MRB.Firstpass", "MRB.Game",
            "Rewired_Core", "Rewired_Windows_Lib", "UnityEngine.UI", "MrbDiag",
        };
        var skipNetstandardFacades = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "mscorlib.dll", "netstandard.dll", "System.dll", "System.Core.dll",
            "System.Runtime.dll", "System.Xml.dll", "System.Xml.Linq.dll",
        };

        var refs = new List<string>();
        foreach (string f in Directory.GetFiles(ilDir, "*.dll").OrderBy(x => x, StringComparer.Ordinal))
        {
            string fn = Path.GetFileName(f);
            if (fn.Equals("MrbRadical.dll", StringComparison.OrdinalIgnoreCase)) continue;
            if (skipNetstandardFacades.Contains(fn)) continue;
            refs.Add(f);
        }
        refs.Add(coreLibPath);
        refs.Add(runtimeShimPath);

        Directory.CreateDirectory(cppOutDir);
        var linkXml = new List<string>();
        List<(string Assembly, string Type)>? persistentArgTypes = null;
        if (!string.IsNullOrEmpty(persistentCallsPath) && File.Exists(persistentCallsPath))
        {
            string? lx = PersistentCalls.WriteLinkXml(persistentCallsPath, refs.Prepend(mrbRadicalDll), cppOutDir);
            if (lx != null) linkXml.Add(lx);
            persistentArgTypes = PersistentCalls.ReadArgTypes(persistentCallsPath);
        }

        string[]? engineClassList = (!string.IsNullOrEmpty(engineClassesPath) && File.Exists(engineClassesPath))
            ? File.ReadAllLines(engineClassesPath)
                .Select(l => l.Trim())
                .Where(l => l.Length > 0 && !l.StartsWith("#", StringComparison.Ordinal))
                .ToArray()
            : null;

        var options = new TranspileOptions
        {
            Input = mrbRadicalDll,
            References = refs,
            OutDir = cppOutDir,
            SplitBytes = 1 << 20,
            AutoRef = true,
            DefaultRefDir = bclDir,
            UseILDiet = false,
            StrippingLevel = StrippingLevel.High,
            ReflectionTrimLevel = ReflectionTrimLevel.Conservative,
            FloatSemantics = FloatSemantics.Ieee32,
            LinkXmlFiles = linkXml,
            Backend = new RadicalBackend(
                rootAllAppMethods: true,
                rootAssemblies: rootNames,
                preserveListPaths: Array.Empty<string>(),
                trimEngineMetadata: true,
                invokerUnitDir: cppOutDir,
                stripUiToolkit: true,
                persistentCallArgTypes: persistentArgTypes,
                dataEngineClasses: engineClassList),
        };

        int rc = TranspileDriver.Run(options);
        Console.WriteLine($"[5/5] RadicalDn2Cpp done rc={rc} ({sw.Elapsed.TotalSeconds:F2}s)");
        return rc;
    }
}
