// Resolves assemblies by simple name from an ordered list of folders, whatever version a reference asks for: the
// game's 5.3 assemblies ask for mscorlib 2.0.0.0 and UnityEngine 0.0.0.0, and the Unity 6000.3 player has mscorlib
// 4.0.0.0 and UnityEngine split into modules behind a facade.
using System;
using System.Collections.Generic;
using System.IO;
using Mono.Cecil;

namespace MrbUpgrade
{
    sealed class Resolver : IAssemblyResolver
    {
        readonly List<string> dirs = new List<string>();
        readonly Dictionary<string, AssemblyDefinition> cache = new Dictionary<string, AssemblyDefinition>(StringComparer.OrdinalIgnoreCase);
        // Assemblies held in memory (the ones being rewritten): they win over files.
        readonly Dictionary<string, AssemblyDefinition> pinned = new Dictionary<string, AssemblyDefinition>(StringComparer.OrdinalIgnoreCase);

        public Resolver(IEnumerable<string> searchDirs)
        {
            foreach (var d in searchDirs)
                if (Directory.Exists(d)) dirs.Add(d);
                else throw new DirectoryNotFoundException(d);
        }

        public ReaderParameters Parameters(bool write = false) => new ReaderParameters
        {
            AssemblyResolver = this,
            ReadingMode = ReadingMode.Immediate,
            InMemory = true,
            ReadSymbols = false,
        };

        public void Pin(string name, AssemblyDefinition asm) => pinned[name] = asm;

        public string Find(string name)
        {
            foreach (var d in dirs)
            {
                var p = Path.Combine(d, name + ".dll");
                if (File.Exists(p)) return p;
            }
            return null;
        }

        public AssemblyDefinition Resolve(AssemblyNameReference name) => Resolve(name, null);

        public AssemblyDefinition Resolve(AssemblyNameReference name, ReaderParameters parameters)
        {
            if (pinned.TryGetValue(name.Name, out var p)) return p;
            if (cache.TryGetValue(name.Name, out var c)) return c;
            var file = Find(name.Name);
            if (file == null) { cache[name.Name] = null; return null; }
            var asm = AssemblyDefinition.ReadAssembly(file, Parameters());
            cache[name.Name] = asm;
            return asm;
        }

        public void Dispose()
        {
            foreach (var a in cache.Values) a?.Dispose();
            cache.Clear();
        }
    }
}
