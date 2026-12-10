// The serialized layout of every MonoBehaviour and ScriptableObject class in a set of assemblies, as Unity's player
// type trees describe it, for the U2 converter (docs/converter.md, "MonoBehaviours"):
//   MrbUpgrade layouts --unity 5.3|6000 --search <dir>... <assembly>...
// prints JSON {"<assembly>:<namespace>.<class>": [[level, type, name, align], ...]} with the MonoBehaviour header
// (m_GameObject, m_Enabled, m_Script, m_Name) first, then the script's fields in pre-order. A node's align flag is
// Unity's 0x4000: the reader pads to 4 bytes after it. AnimationCurve and Gradient fields are one node typed
// "@AnimationCurve" / "@Gradient", which the converter expands from the engine's layout for the version.
//
// The rules are Unity's: instance fields that are public or [SerializeField], not [NonSerialized], static, const or
// readonly, base classes first; primitives, strings, enums (as their underlying type in 6000, int in 5.3), references
// to UnityEngine.Object (PPtr), Unity's built-in structs, [Serializable] classes and structs (generic ones only in
// 6000), and arrays and List<T> of those, nested up to Unity's depth limit. Every field is 4-aligned, as Radical's
// reader (runtime/assets/managed_fields.cpp) reads them.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Mono.Cecil;

namespace MrbUpgrade
{
    static class Layouts
    {
        const int MaxDepth = 7;

        sealed class Ctx
        {
            public bool Unity6;
            public readonly List<object[]> Nodes = new List<object[]>();
            public void Add(int level, string type, string name, bool align) => Nodes.Add(new object[] { level, type, name, align });
        }

        public static int Run(Options o)
        {
            var unity = o.One("unity", required: false) ?? "6000";
            using var resolver = new Resolver(o.Many("search").Concat(o.Positional.Select(p => Path.GetDirectoryName(Path.GetFullPath(p)))).Distinct());
            var result = new SortedDictionary<string, List<object[]>>(StringComparer.Ordinal);
            foreach (var file in o.Positional)
            {
                var asm = AssemblyDefinition.ReadAssembly(file, resolver.Parameters());
                foreach (var t in Scan.AllTypes(asm.MainModule))
                {
                    if (!t.IsClass || t.IsAbstract && t.IsSealed || t.HasGenericParameters) continue;
                    var kind = ScriptKind(t);
                    if (kind == null) continue;
                    var ctx = new Ctx { Unity6 = unity.StartsWith("6") };
                    ctx.Add(0, kind, "Base", false);
                    if (kind == "MonoBehaviour")
                    {
                        PPtr(ctx, 1, "GameObject", "m_GameObject");
                        ctx.Add(1, "UInt8", "m_Enabled", true);
                    }
                    PPtr(ctx, 1, "MonoScript", "m_Script");
                    Str(ctx, 1, "m_Name");
                    try
                    {
                        Fields(ctx, t, 1, 0);
                    }
                    catch (Exception e)
                    {
                        Console.Error.WriteLine($"warning: {t.FullName}: {e.Message}");
                        continue;
                    }
                    result[$"{asm.Name.Name}:{t.Namespace}.{t.Name}"] = ctx.Nodes;
                }
            }
            Console.WriteLine(JsonSerializer.Serialize(result));
            return 0;
        }

        static string ScriptKind(TypeDefinition t)
        {
            for (var b = t.BaseType; b != null;)
            {
                var n = b.FullName;
                if (n == "UnityEngine.MonoBehaviour") return "MonoBehaviour";
                if (n == "UnityEngine.ScriptableObject") return "MonoBehaviour";
                TypeDefinition d;
                try { d = b.Resolve(); } catch { return null; }
                if (d == null) return null;
                b = d.BaseType;
            }
            return null;
        }

        static void PPtr(Ctx c, int level, string cls, string name)
        {
            c.Add(level, $"PPtr<{cls}>", name, false);
            c.Add(level + 1, "int", "m_FileID", false);
            c.Add(level + 1, "SInt64", "m_PathID", false);
        }

        static void Str(Ctx c, int level, string name)
        {
            c.Add(level, "string", name, false);
            c.Add(level + 1, "Array", "Array", true);
            c.Add(level + 2, "int", "size", false);
            c.Add(level + 2, "char", "data", false);
        }

        static IEnumerable<TypeDefinition> Chain(TypeDefinition t)
        {
            var list = new List<TypeDefinition>();
            for (var d = t; d != null; d = d.BaseType?.Resolve())
            {
                var n = d.FullName;
                if (n == "UnityEngine.MonoBehaviour" || n == "UnityEngine.ScriptableObject" || n == "System.Object" || n == "System.ValueType") break;
                list.Add(d);
            }
            list.Reverse();
            return list;
        }

        static bool Serialized(FieldDefinition f)
        {
            if (f.IsStatic || f.IsLiteral || f.IsInitOnly || f.IsNotSerialized) return false;
            if (f.IsPublic) return true;
            return f.CustomAttributes.Any(a => a.AttributeType.FullName == "UnityEngine.SerializeField");
        }

        static void Fields(Ctx c, TypeDefinition t, int level, int depth, GenericInstanceType inst = null)
        {
            foreach (var d in Chain(t))
                foreach (var f in d.Fields)
                {
                    if (!Serialized(f)) continue;
                    var ft = f.FieldType;
                    if (inst != null && ft.IsGenericParameter && ft is GenericParameter gp && gp.Position < inst.GenericArguments.Count)
                        ft = inst.GenericArguments[gp.Position];
                    Field(c, ft, f.Name, level, depth);
                }
        }

        static readonly Dictionary<string, string> Prims = new Dictionary<string, string>
        {
            ["System.Boolean"] = "bool", ["System.Byte"] = "UInt8", ["System.SByte"] = "SInt8", ["System.Char"] = "char",
            ["System.Int16"] = "SInt16", ["System.UInt16"] = "UInt16", ["System.Int32"] = "int", ["System.UInt32"] = "unsigned int",
            ["System.Int64"] = "SInt64", ["System.UInt64"] = "UInt64", ["System.Single"] = "float", ["System.Double"] = "double",
        };

        // Unity's built-in structs, as their serialized fields.
        static readonly Dictionary<string, (string type, string[] fields, string elem)> Builtins = new Dictionary<string, (string, string[], string)>
        {
            ["UnityEngine.Vector2"] = ("Vector2f", new[] { "x", "y" }, "float"),
            ["UnityEngine.Vector3"] = ("Vector3f", new[] { "x", "y", "z" }, "float"),
            ["UnityEngine.Vector4"] = ("Vector4f", new[] { "x", "y", "z", "w" }, "float"),
            ["UnityEngine.Quaternion"] = ("Quaternionf", new[] { "x", "y", "z", "w" }, "float"),
            ["UnityEngine.Color"] = ("ColorRGBA", new[] { "r", "g", "b", "a" }, "float"),
            ["UnityEngine.Color32"] = ("ColorRGBA", new[] { "rgba" }, "unsigned int"),
            ["UnityEngine.Rect"] = ("Rectf", new[] { "x", "y", "width", "height" }, "float"),
            ["UnityEngine.LayerMask"] = ("BitField", new[] { "m_Bits" }, "unsigned int"),
            ["UnityEngine.Vector2Int"] = ("int2_storage", new[] { "x", "y" }, "int"),
            ["UnityEngine.Vector3Int"] = ("int3_storage", new[] { "x", "y", "z" }, "int"),
            ["UnityEngine.RectOffset"] = ("RectOffset", new[] { "m_Left", "m_Right", "m_Top", "m_Bottom" }, "int"),
            ["UnityEngine.Matrix4x4"] = ("Matrix4x4f", Enumerable.Range(0, 16).Select(i => $"e{i % 4}{i / 4}").ToArray(), "float"),
        };

        static void Field(Ctx c, TypeReference ft, string name, int level, int depth)
        {
            if (ft is ArrayType at)
            {
                if (at.ElementType is ArrayType || IsList(at.ElementType)) return;
                Vector(c, at.ElementType, name, level, depth);
                return;
            }
            if (IsList(ft))
            {
                var e = ((GenericInstanceType)ft).GenericArguments[0];
                if (e is ArrayType || IsList(e)) return;
                Vector(c, e, name, level, depth);
                return;
            }
            var type = Value(c, ft, name, level, depth);
            if (type == null) return;
        }

        static bool IsList(TypeReference t) => t is GenericInstanceType g && g.ElementType.FullName == "System.Collections.Generic.List`1";

        static void Vector(Ctx c, TypeReference elem, string name, int level, int depth)
        {
            var mark = c.Nodes.Count;
            c.Add(level, "vector", name, false);
            c.Add(level + 1, "Array", "Array", true);
            c.Add(level + 2, "int", "size", false);
            if (Value(c, elem, "data", level + 2, depth, inArray: true) == null)
                c.Nodes.RemoveRange(mark, c.Nodes.Count - mark);
        }

        // Adds the node(s) of one value; returns its type name, or null when Unity doesn't serialize it.
        static string Value(Ctx c, TypeReference ft, string name, int level, int depth, bool inArray = false)
        {
            var full = ft.FullName;
            bool align = !inArray;
            if (Prims.TryGetValue(full, out var prim)) { c.Add(level, prim, name, align); return prim; }
            if (full == "System.String") { Str(c, level, name); return "string"; }
            TypeDefinition def;
            try { def = ft.Resolve(); } catch { return null; }
            if (def == null) return null;
            if (def.IsEnum)
            {
                var under = def.Fields.First(f => f.Name == "value__").FieldType.FullName;
                var p = c.Unity6 ? Prims[under] : "int";
                c.Add(level, p, name, align);
                return p;
            }
            if (Builtins.TryGetValue(full, out var b))
            {
                c.Add(level, b.type, name, align);
                foreach (var f in b.fields) c.Add(level + 1, b.elem, f, false);
                return b.type;
            }
            if (IsUnityObject(def))
            {
                PPtr(c, level, "$" + def.Name, name);
                return "PPtr";
            }
            // Their layouts differ between versions: the converter takes them from the engine's own type trees.
            if (full == "UnityEngine.AnimationCurve" || full == "UnityEngine.Gradient")
            {
                c.Add(level, "@" + def.Name, name, align);
                return def.Name;
            }
            if (full == "UnityEngine.GUIStyle") throw new Exception($"{name}: {full} is not modelled");
            bool serializable = (def.Attributes & TypeAttributes.Serializable) != 0;
            if (!serializable || def.IsAbstract || def.IsInterface) return null;
            if (def.HasGenericParameters && !(c.Unity6 && ft is GenericInstanceType)) return null;
            if (def.Module.Assembly.Name.Name == "mscorlib" || def.Namespace.StartsWith("System")) return null;
            if (!def.IsValueType && depth >= MaxDepth) return null;
            c.Add(level, def.Name, name, align);
            Fields(c, def, level + 1, depth + (def.IsValueType ? 0 : 1), ft as GenericInstanceType);
            return def.Name;
        }

        static bool IsUnityObject(TypeDefinition d)
        {
            for (var t = d; t != null;)
            {
                if (t.FullName == "UnityEngine.Object") return true;
                try { t = t.BaseType?.Resolve(); } catch { return false; }
            }
            return false;
        }
    }
}

namespace MrbUpgrade
{
    // The player's RuntimeInitializeOnLoads.json: every [RuntimeInitializeOnLoadMethod] in the assemblies.
    //   MrbUpgrade rtinit --search <dir>... <assembly>...
    static class RuntimeInit
    {
        public static int Run(Options o)
        {
            using var resolver = new Resolver(o.Many("search").Concat(o.Positional.Select(p => Path.GetDirectoryName(Path.GetFullPath(p)))).Distinct());
            var root = new List<object>();
            foreach (var file in o.Positional)
            {
                var asm = AssemblyDefinition.ReadAssembly(file, resolver.Parameters());
                foreach (var t in Scan.AllTypes(asm.MainModule))
                    foreach (var m in t.Methods)
                    {
                        var a = m.CustomAttributes.FirstOrDefault(x => x.AttributeType.FullName == "UnityEngine.RuntimeInitializeOnLoadMethodAttribute");
                        if (a == null || !m.IsStatic) continue;
                        int load = a.ConstructorArguments.Count > 0 ? Convert.ToInt32(a.ConstructorArguments[0].Value) : 1;
                        root.Add(new { assemblyName = asm.Name.Name, nameSpace = t.Namespace, className = t.Name, methodName = m.Name, loadTypes = load, isUnityClass = false });
                    }
            }
            Console.WriteLine(JsonSerializer.Serialize(new { root }));
            return 0;
        }
    }
}

namespace MrbUpgrade
{
    // The files a player's Managed folder needs: the given assemblies and every assembly they reference, transitively,
    // found in the search folders (first match wins). One path per line. An assembly found in a --framework folder
    // (the class libraries) is listed but not followed.
    //   MrbUpgrade closure --search <dir>... [--framework <dir>...] <assembly>...
    static class Closure
    {
        public static int Run(Options o)
        {
            var dirs = o.Many("search").ToList();
            var framework = new HashSet<string>(o.Many("framework").Select(d => Path.GetFullPath(d).TrimEnd('\\', '/')),
                                                 StringComparer.OrdinalIgnoreCase);
            using var resolver = new Resolver(dirs);
            var found = new SortedDictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            var queue = new Queue<string>(o.Positional.Select(Path.GetFullPath));
            int missing = 0;
            while (queue.Count > 0)
            {
                var file = queue.Dequeue();
                var name = Path.GetFileNameWithoutExtension(file);
                if (found.ContainsKey(name)) continue;
                found[name] = file;
                using var asm = AssemblyDefinition.ReadAssembly(file, new ReaderParameters { InMemory = true });
                foreach (var r in asm.MainModule.AssemblyReferences)
                {
                    if (found.ContainsKey(r.Name)) continue;
                    var p = resolver.Find(r.Name);
                    if (p == null) { Console.Error.WriteLine($"unresolved: {r.Name} (from {name})"); missing++; continue; }
                    if (framework.Contains(Path.GetDirectoryName(Path.GetFullPath(p)))) { found[r.Name] = p; continue; }
                    queue.Enqueue(p);
                }
            }
            foreach (var p in found.Values) Console.WriteLine(p);
            return missing == 0 ? 0 : 1;
        }
    }
}
