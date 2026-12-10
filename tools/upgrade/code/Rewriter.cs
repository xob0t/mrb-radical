// The code pass: the game's 5.3 assemblies rewritten for the Unity 6000.3 Mono player (docs/upgrade.md, "Code").
//
//   rewrite --game <5.3 Managed> --out <dir> --table <retarget.json> --compat <MrbCompat.dll> --search <dir>...
//
// In order:
//  1. renames (Assembly-CSharp -> MRB.Game ...), in the assemblies and in every reference to them;
//  2. the table's string, member and type rules (each must match, or the pass fails);
//  3. the table's P/Invoke stubs (Steamworks.NET);
//  4. every type reference is pointed at the assembly that defines it in the target (UnityEngine's facade -> the
//     module, mscorlib 2.0 -> 4.0, System.Core's 3.5 Func/Action -> mscorlib), and unused assembly references go;
//  5. the check: every type and member reference must resolve in the target, none may resolve to an
//     [Obsolete(error: true)] member, and only allowed P/Invokes may remain. Any failure: exit 1, nothing written.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Mono.Cecil;
using Mono.Cecil.Cil;

namespace MrbUpgrade
{
    sealed class Table
    {
        public List<string> Inputs = new List<string>();
        public Dictionary<string, string> Assemblies = new Dictionary<string, string>();
        public List<(string In, string From, string To)> Strings = new List<(string, string, string)>();
        public List<(string From, string To)> Members = new List<(string, string)>();
        public List<(string From, string To)> Types = new List<(string, string)>();
        public HashSet<string> StubModules = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        public HashSet<string> StubTypes = new HashSet<string>();
        public HashSet<string> AllowedModules = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        public static Table Load(string file)
        {
            var t = new Table();
            using var doc = JsonDocument.Parse(File.ReadAllText(file));
            var r = doc.RootElement;
            foreach (var x in r.GetProperty("inputs").EnumerateArray()) t.Inputs.Add(x.GetString());
            foreach (var x in r.GetProperty("assemblies").EnumerateObject()) t.Assemblies[x.Name] = x.Value.GetString();
            foreach (var x in r.GetProperty("strings").EnumerateArray())
                t.Strings.Add((x.GetProperty("in").GetString(), x.GetProperty("from").GetString(), x.GetProperty("to").GetString()));
            foreach (var x in r.GetProperty("members").EnumerateArray())
                t.Members.Add((x.GetProperty("from").GetString(), x.GetProperty("to").GetString()));
            foreach (var x in r.GetProperty("types").EnumerateArray())
                t.Types.Add((x.GetProperty("from").GetString(), x.GetProperty("to").GetString()));
            var stub = r.GetProperty("stub_pinvoke");
            foreach (var x in stub.GetProperty("modules").EnumerateArray()) t.StubModules.Add(x.GetString());
            foreach (var x in stub.GetProperty("types").EnumerateArray()) t.StubTypes.Add(x.GetString());
            foreach (var x in r.GetProperty("allowed_pinvoke").GetProperty("modules").EnumerateArray()) t.AllowedModules.Add(x.GetString());
            return t;
        }
    }

    static class Rewriter
    {
        static readonly Dictionary<string, int> Hits = new Dictionary<string, int>();
        static void Hit(string rule, int n = 1) => Hits[rule] = (Hits.TryGetValue(rule, out var v) ? v : 0) + n;

        public static int Run(Options o)
        {
            var table = Table.Load(o.One("table"));
            var gameDir = o.One("game");
            var outDir = o.One("out");
            var compatFile = o.One("compat");
            // The target's folders. The 5.3 game folder is never searched: inputs are pinned.
            using var resolver = new Resolver(o.Many("search").Append(Path.GetDirectoryName(Path.GetFullPath(compatFile))));
            var compat = AssemblyDefinition.ReadAssembly(compatFile, resolver.Parameters());
            resolver.Pin(compat.Name.Name, compat);

            var inputs = new List<AssemblyDefinition>();
            foreach (var name in table.Inputs)
            {
                var asm = AssemblyDefinition.ReadAssembly(Path.Combine(gameDir, name + ".dll"), resolver.Parameters());
                inputs.Add(asm);
            }
            // 1. Renames.
            foreach (var asm in inputs)
            {
                if (table.Assemblies.TryGetValue(asm.Name.Name, out var to))
                {
                    asm.Name.Name = to;
                    asm.MainModule.Name = to + ".dll";
                    Hit("rename " + to);
                }
            }
            foreach (var asm in inputs)
            {
                resolver.Pin(asm.Name.Name, asm);
                foreach (var r in asm.MainModule.AssemblyReferences)
                    if (table.Assemblies.TryGetValue(r.Name, out var to)) r.Name = to;
            }

            var index = new TypeIndex(resolver, compat);
            var log = new List<string>();
            foreach (var asm in inputs)
            {
                var module = asm.MainModule;
                // 2. Strings, members, types.
                foreach (var (inAsm, from, to) in table.Strings.Where(s => s.In == asm.Name.Name || table.Assemblies.GetValueOrDefault(s.In) == asm.Name.Name))
                    foreach (var m in Scan.AllTypes(module).SelectMany(t => t.Methods).Where(m => m.HasBody))
                        foreach (var ins in m.Body.Instructions)
                            if (ins.OpCode == OpCodes.Ldstr && (string)ins.Operand == from) { ins.Operand = to; Hit($"string {from}"); }
                RedirectMembers(module, table, index);
                RetargetTypes(module, table, index);
                // 3. P/Invoke stubs.
                StubPInvokes(module, table);
            }
            // 4. Scopes (after every assembly's renames and type rules, since they point at each other).
            foreach (var asm in inputs) FixScopes(asm.MainModule, index);

            // Each rule must have matched.
            var missing = new List<string>();
            foreach (var (_, from, _) in table.Strings) if (!Hits.ContainsKey($"string {from}")) missing.Add("string " + from);
            foreach (var (from, _) in table.Members) if (!Hits.ContainsKey("member " + from)) missing.Add("member " + from);
            foreach (var (from, _) in table.Types) if (!Hits.ContainsKey("type " + from)) missing.Add("type " + from);
            foreach (var mod in table.StubModules) if (!Hits.ContainsKey("stub " + mod)) missing.Add("stub " + mod);
            foreach (var h in Hits.OrderBy(h => h.Key, StringComparer.Ordinal)) Console.WriteLine($"rule {h.Key}: {h.Value}");
            if (missing.Count > 0) throw new UpgradeException("rules that matched nothing (NO MATCH): " + string.Join(", ", missing));

            // 5. The check.
            int problems = 0;
            foreach (var asm in inputs)
            {
                foreach (var p in Scan.Run(asm.MainModule))
                {
                    if (p.Kind == "pinvoke" && table.AllowedModules.Contains(p.Detail)) continue;
                    Console.WriteLine($"{asm.Name.Name}: {p}");
                    problems++;
                }
            }
            if (problems > 0)
            {
                Console.Error.WriteLine($"error: {problems} unresolved, obsolete or native references left (UNRESOLVED)");
                return 1;
            }
            Directory.CreateDirectory(outDir);
            foreach (var asm in inputs)
            {
                var file = Path.Combine(outDir, asm.Name.Name + ".dll");
                using var ms = new MemoryStream();
                asm.Write(ms);
                var bytes = ms.ToArray();
                if (!File.Exists(file) || !File.ReadAllBytes(file).AsSpan().SequenceEqual(bytes)) File.WriteAllBytes(file, bytes);
                Console.WriteLine($"wrote {file} ({bytes.Length} bytes)");
            }
            return 0;
        }

        // ---------------------------------------------------------------- members

        static string Key(MethodReference m)
        {
            var dt = m.DeclaringType.GetElementType().FullName;
            return $"{dt}::{m.Name}({string.Join(",", m.Parameters.Select(p => p.ParameterType.FullName))})";
        }

        static void RedirectMembers(ModuleDefinition module, Table table, TypeIndex index)
        {
            var rules = table.Members.ToDictionary(m => m.From, m => m.To);
            foreach (var method in Scan.AllTypes(module).SelectMany(t => t.Methods).Where(m => m.HasBody))
            {
                foreach (var ins in method.Body.Instructions)
                {
                    if (!(ins.Operand is MethodReference mr) || mr is MethodDefinition) continue;
                    var key = Key(mr);
                    if (!rules.TryGetValue(key, out var to)) continue;
                    var target = index.Method(to);
                    var imported = module.ImportReference(target);
                    // An instance call that becomes a static one keeps its stack: `this` is the first argument.
                    if (mr.HasThis && !target.HasThis)
                    {
                        if (target.Parameters.Count != mr.Parameters.Count + 1) throw new UpgradeException($"{key} -> {to}: parameter count");
                        ins.OpCode = OpCodes.Call;
                    }
                    else if (target.Parameters.Count != mr.Parameters.Count) throw new UpgradeException($"{key} -> {to}: parameter count");
                    ins.Operand = imported;
                    Hit("member " + key);
                }
            }
        }

        // ---------------------------------------------------------------- types

        static void RetargetTypes(ModuleDefinition module, Table table, TypeIndex index)
        {
            var rules = table.Types.ToDictionary(t => t.From, t => t.To);
            foreach (var tr in module.GetTypeReferences().ToList())
            {
                if (tr.DeclaringType != null || !rules.TryGetValue(tr.FullName, out var to)) continue;
                var from = tr.FullName;
                var def = index.Type(to);
                tr.Namespace = def.Namespace;
                tr.Name = def.Name;
                tr.Scope = Scope(module, def.Module.Assembly);
                tr.IsValueType = def.IsValueType;
                Hit("type " + from);
            }
        }

        // ---------------------------------------------------------------- P/Invokes

        static void StubPInvokes(ModuleDefinition module, Table table)
        {
            foreach (var type in Scan.AllTypes(module))
            {
                foreach (var m in type.Methods)
                {
                    if (!m.IsPInvokeImpl || m.PInvokeInfo == null) continue;
                    var mod = m.PInvokeInfo.Module.Name;
                    bool byModule = table.StubModules.Contains(mod);
                    if (!byModule && !table.StubTypes.Contains(type.FullName)) continue;
                    // Cecil's PInvokeInfo setter sets IsPInvokeImpl, so the info goes first. In the other order the
                    // method stayed a P/Invoke, and Cecil wrote it without the new body.
                    m.PInvokeInfo = null;
                    m.IsPInvokeImpl = false;
                    m.IsPreserveSig = false;
                    m.ImplAttributes = MethodImplAttributes.IL | MethodImplAttributes.Managed;
                    var body = new MethodBody(m);
                    var il = body.GetILProcessor();
                    // Out and ref arguments get their type's default, as a call that failed would leave them.
                    foreach (var p in m.Parameters)
                    {
                        if (!(p.ParameterType is ByReferenceType br)) continue;
                        il.Emit(OpCodes.Ldarg, p);
                        il.Emit(OpCodes.Initobj, br.ElementType);
                    }
                    if (m.ReturnType.MetadataType != MetadataType.Void)
                    {
                        var v = new VariableDefinition(m.ReturnType);
                        body.Variables.Add(v);
                        body.InitLocals = true;
                        il.Emit(OpCodes.Ldloca, v);
                        il.Emit(OpCodes.Initobj, m.ReturnType);
                        il.Emit(OpCodes.Ldloc, v);
                    }
                    il.Emit(OpCodes.Ret);
                    m.Body = body;
                    Hit("stub " + (byModule ? mod : type.FullName));
                    if (byModule && table.StubTypes.Contains(type.FullName)) Hit("stub " + type.FullName);
                }
            }
            // The module references nothing uses any more.
            var used = new HashSet<ModuleReference>(Scan.AllTypes(module).SelectMany(t => t.Methods).Where(m => m.PInvokeInfo != null).Select(m => m.PInvokeInfo.Module));
            foreach (var mr in module.ModuleReferences.ToList()) if (!used.Contains(mr)) module.ModuleReferences.Remove(mr);
        }

        // ---------------------------------------------------------------- scopes

        static AssemblyNameReference Scope(ModuleDefinition module, AssemblyDefinition target)
        {
            var name = target.Name;
            var existing = module.AssemblyReferences.FirstOrDefault(r => r.Name == name.Name);
            if (existing != null)
            {
                var token = name.PublicKeyToken;
                existing.Version = name.Version;
                existing.PublicKey = null; // (resets the token: set it after)
                existing.HasPublicKey = false;
                existing.PublicKeyToken = token;
                existing.Culture = name.Culture;
                return existing;
            }
            var r = new AssemblyNameReference(name.Name, name.Version) { PublicKeyToken = name.PublicKeyToken, Culture = name.Culture };
            module.AssemblyReferences.Add(r);
            return r;
        }

        static void FixScopes(ModuleDefinition module, TypeIndex index)
        {
            foreach (var tr in module.GetTypeReferences().ToList())
            {
                if (tr.DeclaringType != null) continue; // nested: follows its declaring type
                TypeDefinition def = null;
                try { def = tr.Resolve(); } catch (AssemblyResolutionException) { }
                if (def == null) continue; // left for the check to report
                var asm = def.Module.Assembly;
                if (asm == module.Assembly) continue;
                tr.Scope = Scope(module, asm);
            }
            // One reference per assembly: an import may have added a second one under the target's full name.
            foreach (var tr in module.GetTypeReferences())
            {
                if (tr.DeclaringType != null || !(tr.Scope is AssemblyNameReference a)) continue;
                var canonical = module.AssemblyReferences.First(r => r.Name == a.Name);
                if (canonical != a) tr.Scope = canonical;
            }
            var used = new HashSet<AssemblyNameReference>(module.GetTypeReferences().Select(t => { while (t.DeclaringType != null) t = t.DeclaringType; return t.Scope as AssemblyNameReference; }).Where(n => n != null));
            foreach (var r in module.AssemblyReferences.ToList())
                if (!used.Contains(r)) module.AssemblyReferences.Remove(r);
        }
    }

    // Types and methods of the target by name ("UnityEngine.Texture", "MrbCompat.Movies::Play(UnityEngine.Texture)").
    sealed class TypeIndex
    {
        readonly Resolver resolver;
        readonly AssemblyDefinition compat;
        readonly Dictionary<string, TypeDefinition> cache = new Dictionary<string, TypeDefinition>();
        static readonly string[] Candidates =
        {
            "UnityEngine.CoreModule", "UnityEngine.AudioModule", "UnityEngine.IMGUIModule", "UnityEngine.TextRenderingModule",
            "UnityEngine.VideoModule", "UnityEngine.ParticleSystemModule", "UnityEngine.Physics2DModule", "UnityEngine.AnimationModule",
            "UnityEngine.UI", "mscorlib", "System", "System.Core",
        };

        public TypeIndex(Resolver resolver, AssemblyDefinition compat) { this.resolver = resolver; this.compat = compat; }

        public TypeDefinition Type(string fullName)
        {
            if (cache.TryGetValue(fullName, out var t)) return t;
            t = compat.MainModule.GetType(fullName);
            foreach (var name in Candidates)
            {
                if (t != null) break;
                var asm = resolver.Resolve(new AssemblyNameReference(name, null));
                t = asm?.MainModule.GetType(fullName);
            }
            if (t == null) throw new UpgradeException($"type {fullName} not found in the target");
            return cache[fullName] = t;
        }

        public MethodDefinition Method(string spec)
        {
            int sep = spec.IndexOf("::", StringComparison.Ordinal);
            var type = Type(spec.Substring(0, sep));
            var rest = spec.Substring(sep + 2);
            var name = rest.Substring(0, rest.IndexOf('('));
            var ps = rest.Substring(name.Length + 1).TrimEnd(')');
            var want = ps.Length == 0 ? new string[0] : ps.Split(',');
            var m = type.Methods.FirstOrDefault(x => x.Name == name && x.Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(want));
            if (m == null) throw new UpgradeException($"method {spec} not found in the target");
            return m;
        }
    }
}
