// What an assembly uses that the target doesn't have: references that don't resolve, references that resolve to a
// member the target marks [Obsolete(error: true)] (they compile to a throw or vanish at run time), and P/Invokes.
using System;
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

namespace MrbUpgrade
{
    sealed class Problem
    {
        public string Kind;   // unresolved-type, unresolved-member, obsolete-error, pinvoke
        public string What;   // the reference as written
        public string Detail; // the obsolete message, the DLL name
        public string Site;   // first method that uses it
        public int Count;
        public override string ToString() => $"{Kind} {What}{(Detail != null ? "  [" + Detail + "]" : "")}  x{Count}  (first: {Site})";
    }

    static class Scan
    {
        // Every type and member a module refers to, with the first method that uses it.
        public static IEnumerable<(MemberReference r, string site)> References(ModuleDefinition module)
        {
            foreach (var type in AllTypes(module))
            {
                if (type.BaseType != null) yield return (type.BaseType, type.FullName);
                foreach (var i in type.Interfaces) yield return (i.InterfaceType, type.FullName);
                foreach (var f in type.Fields) yield return (f.FieldType, f.FullName);
                foreach (var ca in CustomAttributes(type)) yield return (ca.Constructor, type.FullName);
                foreach (var m in type.Methods)
                {
                    yield return (m.ReturnType, m.FullName);
                    foreach (var p in m.Parameters) yield return (p.ParameterType, m.FullName);
                    foreach (var o in m.Overrides) yield return (o, m.FullName);
                    if (!m.HasBody) continue;
                    foreach (var v in m.Body.Variables) yield return (v.VariableType, m.FullName);
                    foreach (var h in m.Body.ExceptionHandlers)
                        if (h.CatchType != null) yield return (h.CatchType, m.FullName);
                    foreach (var ins in m.Body.Instructions)
                        if (ins.Operand is MemberReference mr) yield return (mr, m.FullName);
                }
            }
        }

        static IEnumerable<CustomAttribute> CustomAttributes(TypeDefinition t)
        {
            foreach (var a in t.CustomAttributes) yield return a;
            foreach (var f in t.Fields) foreach (var a in f.CustomAttributes) yield return a;
            foreach (var m in t.Methods) foreach (var a in m.CustomAttributes) yield return a;
            foreach (var p in t.Properties) foreach (var a in p.CustomAttributes) yield return a;
        }

        public static IEnumerable<TypeDefinition> AllTypes(ModuleDefinition module)
        {
            var stack = new Stack<TypeDefinition>(module.Types);
            while (stack.Count > 0)
            {
                var t = stack.Pop();
                yield return t;
                foreach (var n in t.NestedTypes) stack.Push(n);
            }
        }

        // The type references inside a (possibly generic, array, pointer) type, outermost last.
        public static IEnumerable<TypeReference> Leaves(TypeReference t)
        {
            switch (t)
            {
                case null: yield break;
                case GenericParameter _: yield break;
                case GenericInstanceType g:
                    foreach (var x in Leaves(g.ElementType)) yield return x;
                    foreach (var a in g.GenericArguments) foreach (var x in Leaves(a)) yield return x;
                    yield break;
                case TypeSpecification s:
                    foreach (var x in Leaves(s.ElementType)) yield return x;
                    yield break;
                default:
                    yield return t;
                    yield break;
            }
        }

        public static bool IsLocal(TypeReference t, ModuleDefinition module) => t.Scope == module || t.Scope is ModuleDefinition;

        public static List<Problem> Run(ModuleDefinition module, Func<string, bool> ignoreScope = null)
        {
            var found = new Dictionary<string, Problem>();
            void Add(string kind, string what, string detail, string site)
            {
                var key = kind + "|" + what;
                if (!found.TryGetValue(key, out var p))
                    found[key] = p = new Problem { Kind = kind, What = what, Detail = detail, Site = site };
                p.Count++;
            }
            foreach (var (r, site) in References(module))
            {
                if (r is TypeReference tr)
                {
                    foreach (var leaf in Leaves(tr))
                    {
                        if (IsLocal(leaf, module)) continue;
                        if (ignoreScope != null && ignoreScope(ScopeName(leaf))) continue;
                        TypeDefinition def = null;
                        try { def = leaf.Resolve(); } catch (AssemblyResolutionException) { }
                        if (def == null) Add("unresolved-type", $"[{ScopeName(leaf)}]{leaf.FullName}", null, site);
                        else if (ObsoleteError(def) is string msg) Add("obsolete-error", $"[{ScopeName(leaf)}]{leaf.FullName}", msg, site);
                    }
                    continue;
                }
                if (r is MethodReference || r is FieldReference)
                {
                    var declaring = r.DeclaringType;
                    foreach (var leaf in Leaves(declaring))
                    {
                        if (IsLocal(leaf, module)) goto next;
                        if (ignoreScope != null && ignoreScope(ScopeName(leaf))) goto next;
                    }
                    if (r is MethodReference mref)
                    {
                        foreach (var leaf in Leaves(mref.ReturnType).Concat(mref.Parameters.SelectMany(p => Leaves(p.ParameterType))))
                            if (!IsLocal(leaf, module)) { try { if (leaf.Resolve() == null) Add("unresolved-type", $"[{ScopeName(leaf)}]{leaf.FullName}", null, site); } catch (AssemblyResolutionException) { Add("unresolved-type", $"[{ScopeName(leaf)}]{leaf.FullName}", null, site); } }
                    }
                    IMemberDefinition d = null;
                    try { d = r is MethodReference m ? (IMemberDefinition)m.Resolve() : ((FieldReference)r).Resolve(); }
                    catch (AssemblyResolutionException) { }
                    var name = $"[{ScopeName(Leaves(declaring).First())}]{r.FullName}";
                    if (d == null) Add("unresolved-member", name, null, site);
                    else
                    {
                        string msg = ObsoleteError((ICustomAttributeProvider)d);
                        if (msg == null && d is MethodDefinition md)
                        {
                            var prop = md.DeclaringType.Properties.FirstOrDefault(p => p.GetMethod == md || p.SetMethod == md);
                            if (prop != null) msg = ObsoleteError(prop);
                        }
                        if (msg == null) msg = ObsoleteError(d.DeclaringType);
                        if (msg != null) Add("obsolete-error", name, msg, site);
                    }
                }
            next:;
            }
            foreach (var t in AllTypes(module))
                foreach (var m in t.Methods)
                    if (m.IsPInvokeImpl && m.PInvokeInfo != null)
                        Add("pinvoke", m.FullName, m.PInvokeInfo.Module.Name, t.FullName);
            return found.Values.OrderBy(p => p.Kind).ThenBy(p => p.What, StringComparer.Ordinal).ToList();
        }

        public static string ScopeName(TypeReference t)
        {
            while (t.DeclaringType != null) t = t.DeclaringType;
            return t.Scope switch
            {
                AssemblyNameReference a => a.Name,
                ModuleDefinition m => m.Assembly.Name.Name,
                ModuleReference mr => mr.Name,
                _ => "?",
            };
        }

        // The message of an [Obsolete(..., true)], or null.
        public static string ObsoleteError(ICustomAttributeProvider p)
        {
            if (p == null || !p.HasCustomAttributes) return null;
            foreach (var a in p.CustomAttributes)
            {
                if (a.AttributeType.FullName != "System.ObsoleteAttribute") continue;
                if (a.ConstructorArguments.Count == 2 && a.ConstructorArguments[1].Value is bool b && b)
                    return (string)a.ConstructorArguments[0].Value ?? "";
            }
            return null;
        }
    }
}
