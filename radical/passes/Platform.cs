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
//   - Both open "Savegame.nekro" with File.Open, a path relative to the working directory. A player started from the
//     game's own folder would then read and overwrite the real game's save there. The File.Open calls go to
//     MrbSaves.Open, which puts a relative path under Application.persistentDataPath (Radical's sandbox on PC, the
//     app's data folder on the Vita), whatever the working directory.
//   - Toolbox.SetAchievement and Toolbox.CheckAchievements forward unlocks and save-load syncs to
//     MrbRadical.MrbTrophies (radical/compat/MrbTrophies.cs) -> Radical.Trophy.Unlock before any Steam guard.
// In UnityEngine.UI:
//   - Graphic.PixelAdjustPoint and Graphic.GetPixelAdjustedRect forward RectTransformUtility.PixelAdjustPoint /
//     PixelAdjustRect to MrbRadical.MrbUiCompat so zero-scale activation frames (e.g. *Ready.anim starting at
//     localScale.x = 0) never collapse the snapped anchor/rect onto 0 and bake a permanent offset into UI meshes.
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
        {
            n += Saves(module, changed, log, errors);
            n += Trophies(module, changed, log, errors);
        }
        if (module.Assembly.Name.Name == "Rewired_Core")
            n += VitaJoystickNames(module, changed, log, errors);
        if (module.Assembly.Name.Name == "UnityEngine.UI")
            n += PixelAdjustGuards(module, changed, log, errors);
        PlatformStubs.CheckStacks(changed, "platform", errors);
        return n;
    }

    static int PixelAdjustGuards(ModuleDefinition module, HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition graphic = module.GetType("UnityEngine.UI.Graphic");
        if (graphic == null)
        {
            errors.Add("platform ugui: NO MATCH (no UnityEngine.UI.Graphic)");
            return 0;
        }
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new System.Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var uiCompat = new TypeReference(Compat, "MrbUiCompat", module, scope);
        int n = 0;
        n += RedirectGraphicPixelAdjust(
            graphic,
            "PixelAdjustPoint",
            1,
            "UnityEngine.RectTransformUtility",
            "PixelAdjustPoint",
            "MrbCompat.Ugui53",
            "PixelAdjustPoint",
            uiCompat,
            changed,
            log,
            errors);
        n += RedirectGraphicPixelAdjust(
            graphic,
            "GetPixelAdjustedRect",
            0,
            "UnityEngine.RectTransformUtility",
            "PixelAdjustRect",
            "MrbCompat.Ugui53",
            "PixelAdjustRect",
            uiCompat,
            changed,
            log,
            errors);
        return n;
    }

    static int RedirectGraphicPixelAdjust(
        TypeDefinition graphic,
        string methodName,
        int paramCount,
        string targetType,
        string targetMethod,
        string alreadyGuardedType,
        string compatMethod,
        TypeReference uiCompat,
        HashSet<MethodDefinition> changed,
        List<string> log,
        List<string> errors)
    {
        MethodDefinition m = graphic.Methods.SingleOrDefault(x => x.Name == methodName && x.Parameters.Count == paramCount);
        if (m == null || !m.HasBody)
        {
            errors.Add("platform ugui: NO MATCH (UnityEngine.UI.Graphic." + methodName + ")");
            return 0;
        }
        int hits = 0;
        int alreadyGuarded = 0;
        foreach (Instruction ins in m.Body.Instructions)
        {
            var callee = ins.Operand as MethodReference;
            if ((ins.OpCode != OpCodes.Call && ins.OpCode != OpCodes.Callvirt) || callee == null) continue;
            if (callee.DeclaringType.FullName == alreadyGuardedType && callee.Name == targetMethod)
            {
                alreadyGuarded++;
                continue;
            }
            if (callee.DeclaringType.FullName != targetType || callee.Name != targetMethod) continue;
            var redirect = new MethodReference(compatMethod, callee.ReturnType, uiCompat) { HasThis = false };
            foreach (ParameterDefinition p in callee.Parameters)
                redirect.Parameters.Add(new ParameterDefinition(p.ParameterType));
            ins.OpCode = OpCodes.Call;
            ins.Operand = redirect;
            hits++;
        }
        if (hits == 1)
        {
            changed.Add(m);
            log.Add("platform ugui: " + m.FullName + ": " + targetType + "." + targetMethod + " -> " + Compat + ".MrbUiCompat." + compatMethod);
            return 1;
        }
        if (hits == 0 && alreadyGuarded == 1)
        {
            log.Add("platform ugui: " + m.FullName + ": already guarded by " + alreadyGuardedType + "." + targetMethod);
            return 0;
        }
        errors.Add("platform ugui: " + m.FullName + ": expected 1 " + targetType + "." + targetMethod + " call, found " + hits + " (alreadyGuarded=" + alreadyGuarded + ")");
        return 0;
    }

    static int VitaJoystickNames(ModuleDefinition module, HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new System.Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var vitaInput = new TypeReference(Compat, "MrbVitaInput", module, scope);
        int n = 0;
        foreach (TypeDefinition t in AssemblyRefs.AllTypes(module.Types))
        {
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody) continue;
                int hits = 0;
                foreach (Instruction ins in m.Body.Instructions)
                {
                    var callee = ins.Operand as MethodReference;
                    if ((ins.OpCode != OpCodes.Call && ins.OpCode != OpCodes.Callvirt) || callee == null) continue;
                    if (callee.DeclaringType.FullName != "UnityEngine.Input" || callee.Name != "GetJoystickNames" || callee.HasParameters)
                        continue;
                    var redirect = new MethodReference("GetJoystickNames", callee.ReturnType, vitaInput) { HasThis = false };
                    ins.OpCode = OpCodes.Call;
                    ins.Operand = redirect;
                    hits++;
                }
                if (hits > 0)
                {
                    changed.Add(m);
                    log.Add("platform vita-input: " + m.FullName + ": " + hits + " Input.GetJoystickNames -> " + Compat + ".MrbVitaInput.GetJoystickNames");
                    n += hits;
                }
            }
        }
        if (n == 0) errors.Add("platform vita-input: NO MATCH (no Input.GetJoystickNames call in Rewired_Core)");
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
            int hits = 0, opens = 0;
            foreach (Instruction ins in m.Body.Instructions)
            {
                var callee = ins.Operand as MethodReference;
                if ((ins.OpCode != OpCodes.Callvirt && ins.OpCode != OpCodes.Call) || callee == null) continue;
                if (callee.DeclaringType.FullName == "System.IO.File" && callee.Name == "Open" && callee.Parameters.Count == 4)
                {
                    var open = new MethodReference("Open", callee.ReturnType, saves) { HasThis = false };
                    foreach (ParameterDefinition p in callee.Parameters) open.Parameters.Add(new ParameterDefinition(p.ParameterType));
                    ins.Operand = open;
                    opens++;
                    log.Add("platform saves: SaveData." + name + ": File.Open -> " + Compat + ".MrbSaves.Open (persistentDataPath)");
                    continue;
                }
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
            if (opens != 1) errors.Add("platform saves: SaveData." + name + ": " + opens + " File.Open calls, expected 1");
            changed.Add(m);
            n += hits;
        }
        return n;
    }

    static int Trophies(ModuleDefinition module, HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition toolbox = module.GetType("Toolbox");
        if (toolbox == null) { errors.Add("platform trophies: NO MATCH (no Toolbox)"); return 0; }
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new System.Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var trophies = new TypeReference(Compat, "MrbTrophies", module, scope);
        int n = 0;

        MethodDefinition setAch = toolbox.Methods.SingleOrDefault(
            x => x.Name == "SetAchievement" && x.IsStatic && x.Parameters.Count == 2
                && x.Parameters[0].ParameterType.FullName == "GameAchievements/AchievementType"
                && x.Parameters[1].ParameterType.FullName == "System.Boolean");
        if (setAch == null || !setAch.HasBody)
        {
            errors.Add("platform trophies: NO MATCH (Toolbox.SetAchievement(GameAchievements.AchievementType, bool))");
        }
        else
        {
            var unlock = new MethodReference("Unlock", module.TypeSystem.Void, trophies) { HasThis = false };
            unlock.Parameters.Add(new ParameterDefinition(setAch.Parameters[0].ParameterType));
            ILProcessor il = setAch.Body.GetILProcessor();
            Instruction first = setAch.Body.Instructions[0];
            il.InsertBefore(first, il.Create(OpCodes.Ldarg_0));
            il.InsertBefore(first, il.Create(OpCodes.Call, unlock));
            changed.Add(setAch);
            log.Add("platform trophies: Toolbox.SetAchievement -> " + Compat + ".MrbTrophies.Unlock");
            n++;
        }

        MethodDefinition checkAch = toolbox.Methods.SingleOrDefault(
            x => x.Name == "CheckAchievements" && !x.IsStatic && x.Parameters.Count == 1
                && x.Parameters[0].ParameterType.FullName == "System.Collections.Generic.Dictionary`2<GameAchievements/AchievementType,System.Boolean>");
        if (checkAch == null || !checkAch.HasBody)
        {
            errors.Add("platform trophies: NO MATCH (Toolbox.CheckAchievements(Dictionary<GameAchievements.AchievementType, bool>))");
        }
        else
        {
            var sync = new MethodReference("Sync", module.TypeSystem.Void, trophies) { HasThis = false };
            sync.Parameters.Add(new ParameterDefinition(checkAch.Parameters[0].ParameterType));
            ILProcessor il = checkAch.Body.GetILProcessor();
            Instruction first = checkAch.Body.Instructions[0];
            il.InsertBefore(first, il.Create(OpCodes.Ldarg_1));
            il.InsertBefore(first, il.Create(OpCodes.Call, sync));
            changed.Add(checkAch);
            log.Add("platform trophies: Toolbox.CheckAchievements -> " + Compat + ".MrbTrophies.Sync");
            n++;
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
