// MRB's play-test hooks for Radical (C# 5, Mono.Cecil 0.10.0-beta6; run by Radical's repair driver).
//
// MrbRadical.MrbPlay (radical/compat/MrbPlay.cs) plays the game unattended to check that every level can be played to
// its end. Each hook is one static call at the start of a game method, and without -mrb-play on the command line it
// returns at once, so the game runs as shipped:
//   - Toolbox.Awake:            MrbPlay.Boot();
//   - GameManager.IsStartPressed: if (MrbPlay.StartPressed()) return true;
//   - GameManager.IsNextPressed:  if (MrbPlay.NextPressed()) return true;
//   - Player.FollowPlayer:        if (MrbPlay.Lead(this)) return;
// and every Rewired.Player query by action name in the game's code (GetButton, GetButtonDown, GetButtonUp, GetAxis,
// GetAxisRaw, GetNegativeButtonDown) goes through MrbRoute's method of the same name (radical/compat/MrbRoute.cs),
// which forwards it to Rewired unless -mrb-keys or -mrb-pilot plays player 1.
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class Play
{
    const string Compat = "MrbRadical";

    public static int Run(ModuleDefinition module, List<string> log, List<string> errors)
    {
        if (module.Assembly.Name.Name != "MRB.Game") return 0;
        var changed = new HashSet<MethodDefinition>();
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new System.Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var play = new TypeReference(Compat, "MrbPlay", module, scope);
        int n = 0;
        n += Hook(module, "Toolbox", "Awake", Call(module, play, "Boot", module.TypeSystem.Void), HookKind.Call, changed, log, errors);
        n += Hook(module, "GameManager", "IsStartPressed", Call(module, play, "StartPressed", module.TypeSystem.Boolean), HookKind.ReturnTrue, changed, log, errors);
        n += Hook(module, "GameManager", "IsNextPressed", Call(module, play, "NextPressed", module.TypeSystem.Boolean), HookKind.ReturnTrue, changed, log, errors);
        TypeDefinition player = module.GetType("Player");
        MethodReference lead = Call(module, play, "Lead", module.TypeSystem.Boolean);
        if (player != null) lead.Parameters.Add(new ParameterDefinition(player));
        n += Hook(module, "Player", "FollowPlayer", lead, HookKind.ReturnIfThis, changed, log, errors);
        n += RouteQueries(module, new TypeReference(Compat, "MrbRoute", module, scope), changed, log, errors);
        PlatformStubs.CheckStacks(changed, "play", errors);
        return n;
    }

    enum HookKind { Call, ReturnTrue, ReturnIfThis }

    static readonly string[] RouteQueryNames = { "GetButton", "GetButtonDown", "GetButtonUp", "GetAxis", "GetAxisRaw", "GetNegativeButtonDown" };

    // callvirt Rewired.Player::GetButton(string) -> call MrbRoute::GetButton(Rewired.Player, string), and so on: the
    // same stack in, the same value out.
    static int RouteQueries(ModuleDefinition module, TypeReference route, HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        var targets = new Dictionary<string, MethodReference>();
        int sites = 0;
        foreach (TypeDefinition t in module.GetTypes())
            foreach (MethodDefinition m in t.Methods)
            {
                if (!m.HasBody) continue;
                foreach (Instruction ins in m.Body.Instructions)
                {
                    if (ins.OpCode != OpCodes.Callvirt && ins.OpCode != OpCodes.Call) continue;
                    var mr = ins.Operand as MethodReference;
                    if (mr == null || mr.DeclaringType.FullName != "Rewired.Player" || !mr.HasThis || mr.Parameters.Count != 1 ||
                        mr.Parameters[0].ParameterType.FullName != "System.String" || System.Array.IndexOf(RouteQueryNames, mr.Name) < 0) continue;
                    MethodReference to;
                    if (!targets.TryGetValue(mr.Name, out to))
                    {
                        to = new MethodReference(mr.Name, mr.ReturnType, route) { HasThis = false };
                        to.Parameters.Add(new ParameterDefinition(mr.DeclaringType));
                        to.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
                        targets[mr.Name] = to;
                    }
                    ins.OpCode = OpCodes.Call;
                    ins.Operand = to;
                    changed.Add(m);
                    sites++;
                }
            }
        if (sites == 0) errors.Add("play: NO MATCH (Rewired.Player queries by action name)");
        log.Add("play: " + sites + " Rewired.Player queries go through MrbRoute");
        return sites > 0 ? 1 : 0;
    }

    static MethodReference Call(ModuleDefinition module, TypeReference type, string name, TypeReference ret)
    {
        return new MethodReference(name, ret, type) { HasThis = false };
    }

    static int Hook(ModuleDefinition module, string typeName, string methodName, MethodReference callee, HookKind kind,
                    HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType(typeName);
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x => x.Name == methodName && !x.HasParameters);
        if (m == null || !m.HasBody)
        {
            errors.Add("play: NO MATCH (" + typeName + "." + methodName + ")");
            return 0;
        }
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        var added = new List<Instruction>();
        switch (kind)
        {
            case HookKind.Call:
                added.Add(il.Create(OpCodes.Call, callee));
                break;
            case HookKind.ReturnTrue:
                if (m.ReturnType.FullName != "System.Boolean") { errors.Add("play: " + typeName + "." + methodName + " doesn't return bool"); return 0; }
                added.Add(il.Create(OpCodes.Call, callee));
                added.Add(il.Create(OpCodes.Brfalse, first));
                added.Add(il.Create(OpCodes.Ldc_I4_1));
                added.Add(il.Create(OpCodes.Ret));
                break;
            case HookKind.ReturnIfThis:
                if (m.ReturnType.FullName != "System.Void" || m.IsStatic) { errors.Add("play: " + typeName + "." + methodName + " isn't an instance void method"); return 0; }
                added.Add(il.Create(OpCodes.Ldarg_0));
                added.Add(il.Create(OpCodes.Call, callee));
                added.Add(il.Create(OpCodes.Brfalse, first));
                added.Add(il.Create(OpCodes.Ret));
                break;
        }
        foreach (Instruction ins in added) il.InsertBefore(first, ins);
        changed.Add(m);
        log.Add("play: " + typeName + "." + methodName + " starts with " + callee.DeclaringType.Name + "." + callee.Name);
        return 1;
    }
}
