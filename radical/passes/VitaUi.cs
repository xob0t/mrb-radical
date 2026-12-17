// Vita-only UI tailoring, single-player controller mode, and PlayStation icon pass (C# 5, Mono.Cecil 0.10.0-beta6).
//
// Runs on MRB.Game. Every hook is runtime-gated by MrbRadical.MrbVitaUi.Enabled (OFF on PC by default, ON on Vita
// by default, overridable via MRB_VITA_UI=0|1):
//   1. Remapping::GetKeyboardAssignement(int): returns 0 when Enabled (eliminates ghost Player 2 keyboard slot).
//   2. GameManager::Start(): calls MrbVitaUi.ApplyGameManager() (sets GameManager.nb_player_max = 1).
//   3. GameManager::CanPlayerJoin(): returns false when Enabled (disables in-game P2-P4 drop-in/bot takeover).
//   4. Menu::AddBot(): calls MrbVitaUi.AllowNextBotJoin() immediately before its AddPlayer(current_bot) call.
//   5. Menu::AddPlayer(int): rejects non-bot joins for player > 1 when Enabled (consumes AllowNextBotJoin).
//   6-9. Menu & GameManager OnControllerConnected/OnControllerPreDisconnect: ignore controllerId != 0 when Enabled.
//  10. GameManager::GetButtonName(string, int, bool): normalizes non-keyboard player > 1 to player 1 when Enabled.
//  11. Menu::Start(): calls MrbVitaUi.ApplyMenu(this) (hides PC-only menu items, centers options, relinks nav).
//  12. PauseMenu::Start(): calls MrbVitaUi.ApplyPauseMenu(this) (hides PC-only pause/options items, centers, relinks).
//  13. Menu::FillControlPanel(): redirects to MrbVitaUi.OpenMenuControls(this) (controller diagram directly).
//  14. Menu::CancelControlsPanel(): redirects to MrbVitaUi.CloseMenuControls(this) (closes panel cleanly).
//  15. PauseMenu::FillControlPanel(): redirects to MrbVitaUi.OpenPauseControls(this).
//  16. PauseMenu::CancelControlsPanel(): redirects to MrbVitaUi.ClosePauseControls(this).
//  17. Toolbox::ResizeScreen(): early-returns when Enabled.
//  18. Iconbank::CheckCategory(): calls MrbVitaUi.FixIconCategory(this) at every return (forces Category.SONY).
//  19. Iconbank::GetIcon(string, Iconbank.Category, int): returns a Vita sprite or continues with translated arguments.
//  20. Language::GetData(string): calls MrbVitaUi.TranslateLanguageKey(ref key) (remaps PRESS_OPTIONS -> PRESS_START).
//  21. Menu::Update(): calls MrbVitaUi.SyncMenuBackTouchOption(this) right after display_panel init (and language switch).
//  22. Menu::SwitchOptions(GameObject, int): delegates display row to MrbVitaUi.TrySwitchMenuOption(this, go, dir).
//  23. PauseMenu::InitTexts(): calls MrbVitaUi.SyncPauseBackTouchOption(this) before return.
//  24. PauseMenu::SwitchOptions(GameObject, int): delegates display row to MrbVitaUi.TrySwitchPauseOption(this, go, dir).
//  25. GameLoader::LoadNewScene(string): redirects to MrbVitaUi.LoadNewSceneAutoSkip(this, level) when
//      MrbVitaUi.AutoSkipLoadingStart is true (auto-skips Loading screen "PRESS START" on level load & death reload).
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
        n += HookCanPlayerJoin(module, getEnabled, changed, log, errors);
        n += HookMenuAddBot(module, vitaUi, changed, log, errors);
        n += HookMenuAddPlayer(module, vitaUi, changed, log, errors);
        n += HookControllerEvent(module, "Menu", "OnControllerConnected", vitaUi, changed, log, errors);
        n += HookControllerEvent(module, "Menu", "OnControllerPreDisconnect", vitaUi, changed, log, errors);
        n += HookControllerEvent(module, "GameManager", "OnControllerConnected", vitaUi, changed, log, errors);
        n += HookControllerEvent(module, "GameManager", "OnControllerPreDisconnect", vitaUi, changed, log, errors);
        n += HookGetButtonName(module, vitaUi, changed, log, errors);
        n += HookMenuStart(module, vitaUi, changed, log, errors);
        n += HookPauseMenuStart(module, vitaUi, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "Menu", "FillControlPanel", vitaUi, "OpenMenuControls", getEnabled, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "Menu", "CancelControlsPanel", vitaUi, "CloseMenuControls", getEnabled, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "PauseMenu", "FillControlPanel", vitaUi, "OpenPauseControls", getEnabled, changed, log, errors);
        n += HookRedirectInstanceVoid(module, "PauseMenu", "CancelControlsPanel", vitaUi, "ClosePauseControls", getEnabled, changed, log, errors);
        n += HookToolboxResizeScreen(module, getEnabled, changed, log, errors);
        n += HookIconbankCheckCategory(module, vitaUi, changed, log, errors);
        n += HookIconbankGetIcon(module, vitaUi, changed, log, errors);
        n += HookLanguageGetData(module, vitaUi, changed, log, errors);
        n += HookMenuUpdateBackTouchOption(module, vitaUi, changed, log, errors);
        n += HookSwitchOptions(module, "Menu", vitaUi, "TrySwitchMenuOption", changed, log, errors);
        n += HookPauseMenuInitTexts(module, vitaUi, changed, log, errors);
        n += HookSwitchOptions(module, "PauseMenu", vitaUi, "TrySwitchPauseOption", changed, log, errors);
        n += HookGameLoaderLoadNewScene(module, vitaUi, changed, log, errors);

        if (n != 25)
            errors.Add("vita-ui: expected 25 hooks, applied " + n);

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

    static int HookCanPlayerJoin(ModuleDefinition module, MethodReference getEnabled,
                                 HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("GameManager");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "CanPlayerJoin" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Boolean")
        {
            errors.Add("vita-ui: NO MATCH (GameManager::CanPlayerJoin())");
            return 0;
        }
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Call, getEnabled));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ldc_I4_0));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " returns false when MrbVitaUi.Enabled");
        return 1;
    }

    static int HookMenuAddBot(ModuleDefinition module, TypeReference vitaUi,
                              HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Menu");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "AddBot" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (Menu::AddBot())");
            return 0;
        }
        var addPlayerCalls = m.Body.Instructions.Where(ins =>
            (ins.OpCode == OpCodes.Call || ins.OpCode == OpCodes.Callvirt) &&
            ins.Operand is MethodReference &&
            ((MethodReference)ins.Operand).Name == "AddPlayer" &&
            ((MethodReference)ins.Operand).DeclaringType.FullName == "Menu").ToList();
        if (addPlayerCalls.Count != 1)
        {
            errors.Add("vita-ui: expected 1 AddPlayer call in Menu::AddBot(), found " + addPlayerCalls.Count);
            return 0;
        }
        var allowBot = new MethodReference("AllowNextBotJoin", module.TypeSystem.Void, vitaUi) { HasThis = false };
        ILProcessor il = m.Body.GetILProcessor();
        il.InsertBefore(addPlayerCalls[0], il.Create(OpCodes.Call, allowBot));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " arms MrbVitaUi.AllowNextBotJoin() before AddPlayer");
        return 1;
    }

    static int HookMenuAddPlayer(ModuleDefinition module, TypeReference vitaUi,
                                 HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Menu");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "AddPlayer" && x.Parameters.Count == 1 &&
            x.Parameters[0].ParameterType.FullName == "System.Int32" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (Menu::AddPlayer(int))");
            return 0;
        }
        var shouldReject = new MethodReference("ShouldRejectHumanJoin", module.TypeSystem.Boolean, vitaUi) { HasThis = false };
        shouldReject.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Ldarg, m.Parameters[0]));
        il.InsertBefore(first, il.Create(OpCodes.Call, shouldReject));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " rejects non-bot joins for player > 1 when Enabled");
        return 1;
    }

    static int HookControllerEvent(ModuleDefinition module, string typeName, string methodName, TypeReference vitaUi,
                                   HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType(typeName);
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == methodName && x.Parameters.Count == 1 &&
            x.Parameters[0].ParameterType.FullName == "Rewired.ControllerStatusChangedEventArgs" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (" + typeName + "::" + methodName + "(ControllerStatusChangedEventArgs))");
            return 0;
        }
        var shouldIgnore = new MethodReference("ShouldIgnoreControllerEvent", module.TypeSystem.Boolean, vitaUi) { HasThis = false };
        shouldIgnore.Parameters.Add(new ParameterDefinition(m.Parameters[0].ParameterType));
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Ldarg, m.Parameters[0]));
        il.InsertBefore(first, il.Create(OpCodes.Call, shouldIgnore));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " ignores controllerId != 0 when Enabled");
        return 1;
    }

    static int HookGetButtonName(ModuleDefinition module, TypeReference vitaUi,
                                 HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("GameManager");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "GetButtonName" && x.Parameters.Count == 3 &&
            x.Parameters[0].ParameterType.FullName == "System.String" &&
            x.Parameters[1].ParameterType.FullName == "System.Int32" &&
            x.Parameters[2].ParameterType.FullName == "System.Boolean" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.String")
        {
            errors.Add("vita-ui: NO MATCH (GameManager::GetButtonName(string, int, bool))");
            return 0;
        }
        var norm = new MethodReference("NormalizeButtonPlayer", module.TypeSystem.Void, vitaUi) { HasThis = false };
        norm.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.Int32)));
        norm.Parameters.Add(new ParameterDefinition(module.TypeSystem.Boolean));
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Ldarga, m.Parameters[1]));
        il.InsertBefore(first, il.Create(OpCodes.Ldarg, m.Parameters[2]));
        il.InsertBefore(first, il.Create(OpCodes.Call, norm));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " normalizes non-keyboard player > 1 to player 1 when Enabled");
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
            x.Parameters[2].ParameterType.FullName == "System.Int32" &&
            x.ReturnType.FullName == "UnityEngine.Sprite" && x.HasBody);
        if (m == null || cat == null)
        {
            errors.Add("vita-ui: NO MATCH (Iconbank::GetIcon(string, Category, int))");
            return 0;
        }
        var translate = new MethodReference("TranslateIconArgs", m.ReturnType, vitaUi) { HasThis = false };
        translate.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.String)));
        translate.Parameters.Add(new ParameterDefinition(new ByReferenceType(cat)));

        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Ldarga, m.Parameters[0]));
        il.InsertBefore(first, il.Create(OpCodes.Ldarga, m.Parameters[1]));
        il.InsertBefore(first, il.Create(OpCodes.Call, translate));
        Instruction fallback = il.Create(OpCodes.Pop);
        il.InsertBefore(first, il.Create(OpCodes.Dup));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, fallback));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        il.InsertBefore(first, fallback);
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " returns MrbVitaUi.TranslateIconArgs when non-null");
        return 1;
    }

    static int HookLanguageGetData(ModuleDefinition module, TypeReference vitaUi,
                                   HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Language");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "GetData" && x.Parameters.Count == 1 &&
            x.Parameters[0].ParameterType.FullName == "System.String" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.String")
        {
            errors.Add("vita-ui: NO MATCH (Language::GetData(string))");
            return 0;
        }
        var translate = new MethodReference("TranslateLanguageKey", module.TypeSystem.Void, vitaUi) { HasThis = false };
        translate.Parameters.Add(new ParameterDefinition(new ByReferenceType(module.TypeSystem.String)));

        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Ldarga, m.Parameters[0]));
        il.InsertBefore(first, il.Create(OpCodes.Call, translate));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.TranslateLanguageKey(ref key)");
        return 1;
    }

    static int HookMenuUpdateBackTouchOption(ModuleDefinition module, TypeReference vitaUi,
                                             HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("Menu");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "Update" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (Menu::Update())");
            return 0;
        }
        var loads = m.Body.Instructions.Where(ins =>
            ins.OpCode == OpCodes.Ldfld &&
            ins.Operand is FieldReference &&
            ((FieldReference)ins.Operand).Name == "display_panel" &&
            ((FieldReference)ins.Operand).DeclaringType.FullName == "Menu").ToList();
        if (loads.Count != 1)
        {
            errors.Add("vita-ui: expected 1 Menu::display_panel load in Menu::Update(), found " + loads.Count);
            return 0;
        }
        Instruction setText = null;
        int idx = m.Body.Instructions.IndexOf(loads[0]);
        for (int i = idx + 1; i < m.Body.Instructions.Count && i <= idx + 32; i++)
        {
            Instruction ins = m.Body.Instructions[i];
            if ((ins.OpCode == OpCodes.Callvirt || ins.OpCode == OpCodes.Call) && ins.Operand is MethodReference)
            {
                var mr = (MethodReference)ins.Operand;
                if (mr.Name == "set_text" && mr.DeclaringType.FullName == "UnityEngine.UI.Text")
                {
                    setText = ins;
                    break;
                }
            }
        }
        if (setText == null)
        {
            errors.Add("vita-ui: NO MATCH (Text::set_text after Menu::display_panel in Menu::Update())");
            return 0;
        }
        Repairs.Cleanup.LongBranches(m.Body);
        var sync = new MethodReference("SyncMenuBackTouchOption", module.TypeSystem.Void, vitaUi) { HasThis = false };
        sync.Parameters.Add(new ParameterDefinition(t));
        ILProcessor il = m.Body.GetILProcessor();
        Instruction ldarg0 = il.Create(OpCodes.Ldarg_0);
        Instruction callSync = il.Create(OpCodes.Call, sync);
        il.InsertAfter(setText, ldarg0);
        il.InsertAfter(ldarg0, callSync);
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.SyncMenuBackTouchOption(this) after display_panel init");
        return 1;
    }

    static int HookPauseMenuInitTexts(ModuleDefinition module, TypeReference vitaUi,
                                      HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("PauseMenu");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "InitTexts" && !x.HasParameters && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (PauseMenu::InitTexts())");
            return 0;
        }
        Repairs.Cleanup.LongBranches(m.Body);
        var sync = new MethodReference("SyncPauseBackTouchOption", module.TypeSystem.Void, vitaUi) { HasThis = false };
        sync.Parameters.Add(new ParameterDefinition(t));
        InsertBeforeAllReturns(m, il =>
        {
            var list = new List<Instruction>(2);
            list.Add(il.Create(OpCodes.Ldarg_0));
            list.Add(il.Create(OpCodes.Call, sync));
            return list;
        });
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " calls MrbVitaUi.SyncPauseBackTouchOption(this)");
        return 1;
    }

    static int HookSwitchOptions(ModuleDefinition module, string typeName, TypeReference vitaUi, string helperName,
                                 HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType(typeName);
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "SwitchOptions" && x.Parameters.Count == 2 &&
            x.Parameters[0].ParameterType.FullName == "UnityEngine.GameObject" &&
            x.Parameters[1].ParameterType.FullName == "System.Int32" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Void")
        {
            errors.Add("vita-ui: NO MATCH (" + typeName + "::SwitchOptions(GameObject, int))");
            return 0;
        }
        Instruction stTransition = null;
        for (int i = 0; i < m.Body.Instructions.Count && i < 12; i++)
        {
            Instruction ins = m.Body.Instructions[i];
            if (ins.OpCode == OpCodes.Stfld && ins.Operand is FieldReference &&
                ((FieldReference)ins.Operand).Name == "transition_time")
            {
                stTransition = ins;
                break;
            }
        }
        if (stTransition == null || stTransition.Next == null)
        {
            errors.Add("vita-ui: NO MATCH (transition_time store in " + typeName + "::SwitchOptions)");
            return 0;
        }
        Repairs.Cleanup.LongBranches(m.Body);
        var helper = new MethodReference(helperName, module.TypeSystem.Boolean, vitaUi) { HasThis = false };
        helper.Parameters.Add(new ParameterDefinition(t));
        helper.Parameters.Add(new ParameterDefinition(m.Parameters[0].ParameterType));
        helper.Parameters.Add(new ParameterDefinition(module.TypeSystem.Int32));
        ILProcessor il = m.Body.GetILProcessor();
        Instruction next = stTransition.Next;
        il.InsertBefore(next, il.Create(OpCodes.Ldarg_0));
        il.InsertBefore(next, il.Create(OpCodes.Ldarg_1));
        il.InsertBefore(next, il.Create(OpCodes.Ldarg_2));
        il.InsertBefore(next, il.Create(OpCodes.Call, helper));
        il.InsertBefore(next, il.Create(OpCodes.Brfalse, next));
        il.InsertBefore(next, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " delegates display row to MrbVitaUi." + helperName);
        return 1;
    }

    static int HookGameLoaderLoadNewScene(ModuleDefinition module, TypeReference vitaUi,
                                          HashSet<MethodDefinition> changed, List<string> log, List<string> errors)
    {
        TypeDefinition t = module.GetType("GameLoader");
        MethodDefinition m = t == null ? null : t.Methods.SingleOrDefault(x =>
            x.Name == "LoadNewScene" && x.Parameters.Count == 1 &&
            x.Parameters[0].ParameterType.FullName == "System.String" && x.HasBody);
        if (m == null || m.ReturnType.FullName != "System.Collections.IEnumerator")
        {
            errors.Add("vita-ui: NO MATCH (GameLoader::LoadNewScene(string))");
            return 0;
        }
        var getAutoSkip = new MethodReference("get_AutoSkipLoadingStart", module.TypeSystem.Boolean, vitaUi) { HasThis = false };
        var helper = new MethodReference("LoadNewSceneAutoSkip", m.ReturnType, vitaUi) { HasThis = false };
        helper.Parameters.Add(new ParameterDefinition(t));
        helper.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
        ILProcessor il = m.Body.GetILProcessor();
        Instruction first = m.Body.Instructions[0];
        il.InsertBefore(first, il.Create(OpCodes.Call, getAutoSkip));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ldarg_0));
        il.InsertBefore(first, il.Create(OpCodes.Ldarg_1));
        il.InsertBefore(first, il.Create(OpCodes.Call, helper));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
        changed.Add(m);
        log.Add("vita-ui: " + m.FullName + " redirects to MrbVitaUi.LoadNewSceneAutoSkip when AutoSkipLoadingStart");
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
