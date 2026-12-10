// Adds a call to a static method at the start of a method: how the diagnostic harness gets into a copy of the real
// 5.3 game, whose player has no list of [RuntimeInitializeOnLoadMethod]s for a new assembly (tools/upgrade/realgame.py).
//   MrbUpgrade inject --in <dll> --out <dll> --at "Type::Method" --call "Namespace.Type::Method" --ref <dll> [--search dir]
using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

namespace MrbUpgrade
{
    static class Inject
    {
        public static int Run(Options o)
        {
            var input = o.One("in");
            var refFile = o.One("ref");
            using var resolver = new Resolver(o.Many("search").Append(Path.GetDirectoryName(Path.GetFullPath(input))).Append(Path.GetDirectoryName(Path.GetFullPath(refFile))).Distinct());
            var asm = AssemblyDefinition.ReadAssembly(input, resolver.Parameters());
            var lib = AssemblyDefinition.ReadAssembly(refFile, resolver.Parameters());
            var at = o.One("at");
            var call = o.One("call");
            var site = Scan.AllTypes(asm.MainModule).SelectMany(t => t.Methods).SingleOrDefault(m => $"{m.DeclaringType.FullName}::{m.Name}" == at && m.HasBody)
                       ?? throw new UpgradeException($"no method {at}");
            var sep = call.IndexOf("::", StringComparison.Ordinal);
            var target = lib.MainModule.GetType(call.Substring(0, sep))?.Methods.SingleOrDefault(m => m.Name == call.Substring(sep + 2) && m.IsStatic && !m.HasParameters)
                         ?? throw new UpgradeException($"no static method {call}() in {refFile}");
            var il = site.Body.GetILProcessor();
            il.InsertBefore(site.Body.Instructions[0], il.Create(OpCodes.Call, asm.MainModule.ImportReference(target)));
            asm.Write(o.One("out"));
            Console.WriteLine($"injected {call}() at the start of {at}");
            return 0;
        }
    }
}
