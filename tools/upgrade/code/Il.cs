// Prints the IL of the methods whose full name contains a substring, for writing and checking rules.
using System;
using System.IO;
using System.Linq;
using Mono.Cecil;

namespace MrbUpgrade
{
    static class Il
    {
        public static int Run(Options o)
        {
            if (o.Positional.Count < 2) throw new UpgradeException("il <assembly> <substring> [--search dir]");
            using var resolver = new Resolver(o.Many("search").Append(Path.GetDirectoryName(Path.GetFullPath(o.Positional[0]))).Distinct());
            var asm = AssemblyDefinition.ReadAssembly(o.Positional[0], resolver.Parameters());
            var needle = o.Positional[1];
            foreach (var t in Scan.AllTypes(asm.MainModule))
            {
                if (t.FullName == needle)
                {
                    Console.WriteLine($"type {t.FullName} : {t.BaseType?.FullName}");
                    foreach (var f in t.Fields) Console.WriteLine($"  field {f.FieldType.FullName} {f.Name}{(f.IsStatic ? " static" : "")}");
                }
                foreach (var m in t.Methods.Where(m => m.FullName.Contains(needle) && m.HasBody))
                {
                    Console.WriteLine($"-- {m.FullName}");
                    foreach (var ins in m.Body.Instructions) Console.WriteLine($"   {ins}");
                }
            }
            return 0;
        }
    }
}
