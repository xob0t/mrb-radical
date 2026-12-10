// Lists an assembly's classes as JSON: namespace, name, base type and instance fields with their types. The project
// rules use it to know what a serialized field may point at (rules/assets.py, duplicate IDs).
//   MrbUpgrade types <assembly>... [--search dir]
using System;
using System.IO;
using System.Linq;
using System.Text.Json;
using Mono.Cecil;

namespace MrbUpgrade
{
    static class Types
    {
        public static int Run(Options o)
        {
            using var resolver = new Resolver(o.Many("search").Concat(o.Positional.Select(p => Path.GetDirectoryName(Path.GetFullPath(p)))).Distinct());
            var result = o.Positional.Select(file =>
            {
                var asm = AssemblyDefinition.ReadAssembly(file, resolver.Parameters());
                return new
                {
                    assembly = asm.Name.Name,
                    types = Scan.AllTypes(asm.MainModule).Where(t => t.IsClass).Select(t => new
                    {
                        ns = t.Namespace,
                        name = t.Name,
                        full = t.FullName,
                        @base = t.BaseType?.FullName,
                        fields = t.Fields.Where(f => !f.IsStatic).ToDictionary(f => f.Name, f => f.FieldType.FullName),
                    }).ToList(),
                };
            }).ToList();
            Console.WriteLine(JsonSerializer.Serialize(result));
            return 0;
        }
    }
}
