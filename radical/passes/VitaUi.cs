// Vita-only UI tailoring, single-player controller mode, and PlayStation icon pass (C# 5, Mono.Cecil 0.10.0-beta6).
//
// Runs on MRB.Game. Every hook is runtime-gated by MrbRadical.MrbVitaUi.Enabled (OFF on PC by default, ON on Vita
// by default, overridable via MRB_VITA_UI=0|1):
//   1. Remapping::GetKeyboardAssignement(int): returns 0 when Enabled (eliminates ghost Player 2 keyboard slot).
//   2. GameManager::Start(): calls MrbVitaUi.ApplyGameManager() (sets GameManager.nb_player_max = 1).
//   3. Menu::Start(): calls MrbVitaUi.ApplyMenu(this) (hides PC-only menu items, compacts layout, relinks nav).
//   4. PauseMenu::Start(): calls MrbVitaUi.ApplyPauseMenu(this) (hides PC-only pause/options items, compacts, relinks).
//   5. Menu::FillControlPanel(): redirects to MrbVitaUi.OpenMenuControls(this) (controller diagram directly).
//   6. Menu::CancelControlsPanel(): redirects to MrbVitaUi.CloseMenuControls(this) (closes panel cleanly).
//   7. PauseMenu::FillControlPanel(): redirects to MrbVitaUi.OpenPauseControls(this).
//   8. PauseMenu::CancelControlsPanel(): redirects to MrbVitaUi.ClosePauseControls(this).
//   9. Toolbox::ResizeScreen(): early-returns when Enabled.
//  10. Iconbank::CheckCategory(): calls MrbVitaUi.FixIconCategory(this) at every return (forces Category.SONY).
//  11. Iconbank::GetIcon(string, Iconbank.Category, int): calls MrbVitaUi.TranslateIconArgs(ref key, ref category).
using System;
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

static class VitaUi
{
    const string Compat = "MrbRadical";

    public static int Run(ModuleDefinition module, List<string> log, List<string> errors)
    {
        if (module.Assembly.Name.Name != "MRB.Game") return 0;

        var changed = new HashSet<MethodDefinition>();
        AssemblyNameReference scope = module.AssemblyReferences.FirstOrDefault(a => a.Name == Compat);
        if (scope == null)
        {
            scope = new AssemblyNameReference(Compat, new Version(0, 0, 0, 0));
            module.AssemblyReferences.Add(scope);
        }
        var vitaUi = new TypeReference(Compat, "MrbVitaUi", module, scope);
        var getEnabled = new MethodReference("get_Enabled", module.TypeSystem.Boolean, vitaUi) { HasThis = false };

        int n = 0;
        n += HookGetKeyboardAssignement(module, getEnabled, changed, log, errors);
        n += HookGameManagerStart(module, vitaUi, changed, log, errors);
        n += HookMenuStart(module, vitaUi, changed, log, errors);
        n += HookPauseMenuStart(module, vitaUi, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "Menu", "FillControlPanel", vitaUi, "OpenMenuControls", getEnabled, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "Menu", "CancelControlsPanel", vitaUi, "CloseMenuControls", getEnabled, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "PauseMenu", "FillControlPanel", vitaUi, "OpenPauseControls", getEnabled, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "PauseMenu", "CancelControlsPanel", vitaUi, "ClosePauseControls", getEnabled, changed, log, errors);
        n += HookToolboxResizeScreen(module, getEnabled, changed, log, errors);
        n += HookIconbankCheckCategory(module, vitaUi, changed, log, errors);
        n += HookIconbankGetIcon(module, vitaUi, changed, log, errors);

        if (n != 11)
            errors.Add("vita-ui: expected 11 hooks, applied " + n);

        PlatformStubs.CheckStacks(changed, "vita-ui", errors);
        return n;
    }

    static int HookGetKeyboardAssignement(ModuleDefinition module, MethodReference getEnabled,
                                          HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Remapping");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "GetKeyboardAssignement" && x.Parameters.Count == 1 &&
            x.Parameters[0].ParameterType.FullName == "System.Int32" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Int32")
        {
            errors.Add("vita-ui: NO MATCH (Remapping::GetKeyboardAssignement(int))");
            return 0;
        }
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Call, getEnabled));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ldc_I4_0));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " returns 0 when MrbVitaUi.Enabled");
        return 1;
    }

    static int HookGameManagerStart(ModuleDefinition module, TypeReference vitaUi,
                                    HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("GameManager");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "Start" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (GameManager::Start())");
            return 0;
        }
        var apply = new MethodReference("ApplyGameManager", module.TypeSystem.Void, vitaUi) { HasThis = false };
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Call, apply));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.ApplyGameManager()");
        return 1;
    }

    static int HookMenuStart(ModuleDefinition module, TypeReference vitaUi,
                             HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Menu");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "Start" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (Menu::Start())");
            return 0;
        }
        var apply = new MethodReference("ApplyMenu", module.TypeSystem.Void, vitaUi) { HasThis = false };
        apply.Parameters.Add(new ParameterDefinition(t));
        InsertBeforeAllReturns(m, il =>
        {
            var list = new List<Instruction>(2);
            list.Add(il.Create(OpCodes.Ldarg_0));
            list.Add(il.Create(OpCodes.Call, apply));
            return list;
        });
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.ApplyMenu(this)");
        return 1;
    }

    static int HookPauseMenuStart(ModuleDefinition module, TypeReference vitaUi,
                                  HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("PauseMenu");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "Start" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (PauseMenu::Start())");
            return 0;
        }
        var apply = new MethodReference("ApplyPauseMenu", module.TypeSystem.Void, vitaUi) { HasThis = false };
        apply.Parameters.Add(new ParameterDefinition(t));
        InsertBeforeAllReturns(m, il =>
        {
            var list = new List<Instruction>(2);
            list.Add(il.Create(OpCodes.Ldarg_0));
            list.Add(il.Create(OpCodes.Call, apply));
            return list;
        });
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.ApplyPauseMenu(this)");
        return 1;
    }

    static int HookRedirectInstanceVoid(ModuleDefinition module, string typeName, string methodName,
                                        TypeReference vitaUi, string helperName, MethodReference getEnabled,
                                        HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType(typeName);
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == methodName && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (" + typeName + "::" + methodName + "())");
            return 0;
        }
        var helper = new MethodReference(helperName, module.TypeSystem.Void, vitaUi) { HasThis = false };
        helper.Parameters.Add(new ParameterDefinition(t));
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Call, getEnabled));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ldarg_0));
        il.InsertBefore(first, il.Create(OpCodes.Call, helper));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " redirects to MrbVitaUi." + helperName + " when Enabled");
        return 1;
    }

    static int HookToolboxResizeScreen(ModuleDefinition module, MethodReference getEnabled,
                                       HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Toolbox");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "ResizeScreen" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (Toolbox::ResizeScreen())");
            return 0;
        }
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Call, getEnabled));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " early-returns when MrbVitaUi.Enabled");
        return 1;
    }

    static int HookIconbankCheckCategory(ModuleDefinition module, TypeReference vitaUi,
                                         HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Iconbank");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "CheckCategory" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (Iconbank::CheckCategory())");
            return 0;
        }
        var fix = new MethodReference("FixIconCategory", module.TypeSystem.Void, vitaUi) { HasThis = false };
        fix.Parameters.Add(new ParameterDefinition(t));
        InsertBeforeAllReturns(m, il =>
        {
            var list = new List<Instruction>(2);
            list.Add(il.Create(OpCodes.Ldarg_0));
            list.Add(il.Create(OpCodes.Call, fix));
            return list;
        });
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.FixIconCategory(this)");
        return 1;
    }

    static int HookIconbankGetIcon(ModuleDefinition module, TypeReference vitaUi,
                                   HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Iconbank");
        TypeDefinition cat = t == null ? null : t.NestedTypes.SingleOrDefault(nt => nt.Name == "Category");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "GetIcon" && x.Parameters.Count == 3 &&
            x.Parameters[0].ParameterType.FullName == "System.String" &&
            x.Parameters[1].ParameterType.Name == "Category" &&
            x.Parameters[2].ParameterType.FullName == "System.Int32" && x.HasBody);
        if (m == null || cat == null)
        {
            errors.Add("vita-ui: NO MATCH (Iconbank::GetIcon(string, Category, int))");
            return 0;
        }
        var translate = new MethodReference("TranslateIconArgs", module.TypeSystem.Void, vitaUi) { HasThis = false };
        translate.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.String)));
        translate.Parameters.Add(new ParameterDefinition(new ByReferenceType(cat)));

        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Ldarga, m.Parameters[0]));
        il.InsertBefore(first, il.Create(OpCodes.Ldarga, m.Parameters[1]));
        il.InsertBefore(first, il.Create(OpCodes.Call, translate));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.TranslateIconArgs(ref key, ref category)");
        return 1;
    }

    // Safely injects `build(il)` before every `ret` instruction, retargeting any branches/EH handlers that
    // previously jumped to that `ret` so they execute the injected epilogue first.
    static void InsertBeforeAllReturns(MethodDefinition m, Func<ILProcessor, List<Instruction>> build)
    {
        ILProcessor il = m.Body.GetILProcessor();
        var rets = m.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToList();
        foreach (Instruction ret in rets)
        {
            List<Instruction> seq = build(il);
            if (seq.Count == 0) continue;
            Instruction head = seq[0];
            foreach (Instruction ins in seq)
                il.InsertBefore(ret, ins);
            // Redirect any branch or switch targeting `ret` to `head`.
            foreach (Instruction ins in m.Body.Instructions)
            {
                if (ins.Operand == ret)
                    ins.Operand = head;
                else if (ins.Operand is Instruction[])
                {
                    var arr = (Instruction[])ins.Operand;
                    for (int i = 0; i < arr.Length; i++)
                        if (arr[i] == ret) arr[i] = head;
                }
            }
            if (m.Body.HasExceptionHandlers)
            {
                foreach (ExceptionHandler eh in m.Body.ExceptionHandlers)
                {
                    if (eh.TryStart == ret) eh.TryStart = head;
                    if (eh.TryEnd == ret) eh.TryEnd = head;
                    if (eh.HandlerStart == ret) eh.HandlerStart = head;
                    if (eh.HandlerEnd == ret) eh.HandlerEnd = head;
                    if (eh.FilterStart == ret) eh.FilterStart = head;
                }
            }
        }
    }
}
