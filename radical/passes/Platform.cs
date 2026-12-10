// MRB's platform pass for Radical (C# 5, Mono.Cecil 0.10.0-beta6; run by Radical's repair driver).
//
// U0 already turned Steamworks.NET's P/Invokes into methods that return defaults (tools/upgrade/code). What is left of
// Steamworks is managed code the game never reaches without a Steam library, but which dn2cpp would still compile:
//   - Steamworks.DllCheck reads steam_api's file version through System.Diagnostics.FileVersionInfo (a Win32 version
//     resource query that has no dn2cpp mapping). Stubbed: Test() answers false, as with no Steam library.
//   - Steamworks.NET's callback structs mirror Steam's packed (Pack = 4) C structs with [FieldOffset]s, a ulong at
//     offset 12, which dn2cpp's C++ layout can't represent. Nothing marshals them to Steam any more (every native call
//     is a stub), so their layout goes back to the runtime's own: the explicit offsets, packing and size are dropped.
// In MRB.Game:
//   - SaveData.Save and SaveData.Load call BinaryFormatter.Serialize and Deserialize, which Radical's frozen
//     BinaryFormatter can't do for SaveData (ISerializable, Dictionary). Those two calls go to MrbRadical.MrbSaves
//     (radical/compat/MrbSaves.cs), which takes the same stack: the formatter, the stream, the object.
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class Platform
{
    public static int Run(ModuleDefinition module, List<string> log, List<string> errors)
    {
        var changed = new HashSet<MethodDefinition>();
        int n = 0;
        if (module.Assembly.Name.Name == "MRB.Firstpass")
        {
            n += PlatformStubs.StubType(module, "Steamworks.DllCheck", "platform", changed, log, errors);
            n += SteamLayouts(module, log, errors);
        }
        if (module.Assembly.Name.Name == "MRB.Game")
            n += Saves(module, changed, log, errors);
        PlatformStubs.CheckStacks(changed, "platform", errors);
        return n;
    }

    const string Compat = "MrbRadical";

    static int Saves(ModuleDefinition module, HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition save = module.GetType("SaveData");
        if (save == null) { errors.Add("platform saves: NO MATCH (no SaveData)"); return 0; }
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new System.Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var saves = new TypeReference(Compat, "MrbSaves", module, scope);
        int n = 0;
        foreach (string name in new[] { "Save", "Load" })
        {
            MethodDefinition m = save.Methods.SingleOrDefault(x => x.Name == name && !x.HasParameters);
            if (m == null || !m.HasBody) { errors.Add("platform saves: NO MATCH (SaveData." + name + ")"); continue; }
            int hits = 0;
            foreach (Instruction ins in m.Body.Instructions)
            {
                var callee = ins.Operand as MethodReference;
                if ((ins.OpCode != OpCodes.Callvirt && ins.OpCode != OpCodes.Call) || callee == null) continue;
                if (callee.DeclaringType.FullName != "System.Runtime.Serialization.Formatters.Binary.BinaryFormatter") continue;
                if (callee.Name != "Serialize" && callee.Name != "Deserialize") continue;
                var redirect = new MethodReference(callee.Name, callee.ReturnType, saves) { HasThis = false };
                redirect.Parameters.Add(new ParameterDefinition(callee.DeclaringType));
                foreach (ParameterDefinition p in callee.Parameters) redirect.Parameters.Add(new ParameterDefinition(p.ParameterType));
                ins.OpCode = OpCodes.Call;
                ins.Operand = redirect;
                hits++;
                log.Add("platform saves: SaveData." + name + ": BinaryFormatter." + callee.Name + " -> " + Compat + ".MrbSaves." + callee.Name);
            }
            if (hits != 1) errors.Add("platform saves: SaveData." + name + ": " + hits + " BinaryFormatter calls, expected 1");
            changed.Add(m);
            n += hits;
        }
        return n;
    }

    static int SteamLayouts(ModuleDefinition module, List<string> log, List<string> errors)
    {
        int n = 0;
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            if (!t.IsValueType || t.Namespace != "Steamworks" && (t.DeclaringType == null || t.DeclaringType.Namespace != "Steamworks"))
                continue;
            if (!t.IsExplicitLayout && t.PackingSize <= 0 && t.ClassSize <= 0) continue;
            t.IsSequentialLayout = true;
            t.PackingSize = -1;
            t.ClassSize = -1;
            foreach (FieldDefinition f in t.Fields.Where(f => !f.IsStatic)) f.Offset = -1;
            log.Add("platform layout " + t.FullName + ": runtime layout");
            n++;
        }
        if (n == 0) errors.Add("platform layout: NO MATCH (no Steamworks struct with an explicit layout)");
        return n;
    }
}
