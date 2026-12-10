// MrbUpgrade: retargets Mother Russia Bleeds' Unity 5.3 assemblies to Unity 6000.3 (docs/upgrade.md, "Code").
//
//   MrbUpgrade scan --search <dir>... <assembly>...
//       Lists what each assembly uses that the search folders (the target) don't have.
//   MrbUpgrade rewrite --game <Managed> --out <dir> --search <dir>... --table <retarget.json> [--compat <dll>]
//       Writes the rewritten assemblies; exits non-zero if any reference is left unresolved.
//   MrbUpgrade layouts --unity 5.3|6000 --search <dir>... <assembly>...
//       Prints the serialized layout of every script class (Layouts.cs; the U2 converter reads it).
//   MrbUpgrade rtinit --search <dir>... <assembly>...   /   MrbUpgrade closure --search <dir>... <assembly>...
//       RuntimeInitializeOnLoads.json; the referenced-assembly closure a player's Managed folder needs (Layouts.cs).
//   MrbUpgrade il <assembly> <type or method substring>
//       Prints the IL of matching methods (for writing rules).
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;

namespace MrbUpgrade
{
    static class Program
    {
        static int Main(string[] args)
        {
            try
            {
                if (args.Length == 0) return Usage();
                var opts = Options.Parse(args.Skip(1));
                switch (args[0])
                {
                    case "scan": return ScanCommand(opts);
                    case "rewrite": return Rewriter.Run(opts);
                    case "il": return Il.Run(opts);
                    case "types": return Types.Run(opts);
                    case "inject": return Inject.Run(opts);
                    case "layouts": return Layouts.Run(opts);
                    case "rtinit": return RuntimeInit.Run(opts);
                    case "closure": return Closure.Run(opts);
                    default: return Usage();
                }
            }
            catch (UpgradeException e)
            {
                Console.Error.WriteLine("error: " + e.Message);
                return 2;
            }
        }

        static int Usage()
        {
            Console.Error.WriteLine("usage: MrbUpgrade scan|rewrite|il ... (see Program.cs)");
            return 64;
        }

        static int ScanCommand(Options o)
        {
            // The assemblies given are pinned: references between them resolve to them, never to a folder.
            using var resolver = new Resolver(o.Many("search"));
            var loaded = o.Positional.Select(f => AssemblyDefinition.ReadAssembly(f, resolver.Parameters())).ToList();
            foreach (var a in loaded) resolver.Pin(a.Name.Name, a);
            int bad = 0;
            foreach (var asm in loaded)
            {
                Console.WriteLine($"== {asm.Name.Name}");
                foreach (var r in asm.MainModule.AssemblyReferences) Console.WriteLine($"   ref {r.FullName}");
                foreach (var p in Scan.Run(asm.MainModule))
                {
                    Console.WriteLine("   " + p);
                    if (p.Kind != "pinvoke") bad++;
                }
            }
            return bad == 0 ? 0 : 1;
        }
    }

    sealed class UpgradeException : Exception
    {
        public UpgradeException(string m) : base(m) { }
    }

    sealed class Options
    {
        public readonly Dictionary<string, List<string>> Named = new Dictionary<string, List<string>>();
        public readonly List<string> Positional = new List<string>();

        public static Options Parse(IEnumerable<string> args)
        {
            var o = new Options();
            // --name value (repeatable), --flag (when followed by another option or nothing), positionals.
            var list = args.ToList();
            for (int i = 0; i < list.Count; i++)
            {
                var a = list[i];
                if (!a.StartsWith("--")) { o.Positional.Add(a); continue; }
                var key = a.Substring(2);
                if (!o.Named.TryGetValue(key, out var values)) o.Named[key] = values = new List<string>();
                if (i + 1 < list.Count && !list[i + 1].StartsWith("--")) values.Add(list[++i]);
            }
            return o;
        }

        public IEnumerable<string> Many(string k) => Named.TryGetValue(k, out var v) ? v : Enumerable.Empty<string>();
        public string One(string k, bool required = true)
        {
            var v = Many(k).LastOrDefault();
            if (v == null && required) throw new UpgradeException("missing --" + k);
            return v;
        }
        public bool Flag(string k) => Named.ContainsKey(k);
    }
}
